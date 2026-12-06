"""Real local subprocess checks for native process lifetime, without model calls."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from autoresearch.native_sessions import NativeSessionPool
from autoresearch.runner import CodexRunner


CLI = r'''#!__PYTHON__
import json,os,subprocess,sys,threading,time
from pathlib import Path
root=Path.cwd(); log=root/'protocol.jsonl'; turns=0
def send(value): print(json.dumps(value),flush=True)
def event(method,params): send({'method':method,'params':params})
def late_activity(thread,turn):
 time.sleep(.12)
 event('item/completed',{'threadId':thread,'turnId':turn,'item':{'type':'commandExecution','id':'background','status':'completed','aggregatedOutput':'background done'}})
 event('turn/completed',{'threadId':thread,'turn':{'id':turn,'status':'completed'}})
for line in sys.stdin:
 m=json.loads(line); method=m.get('method'); rid=m.get('id'); params=m.get('params',{})
 with log.open('a') as f:f.write(json.dumps(m)+'\n')
 if rid is None:continue
 if method=='initialize':result={}
 elif method=='thread/start':
  thread='thread-'+str(os.getpid());result={'thread':{'id':thread}}
 elif method=='thread/resume':
  thread=params['threadId'];result={'thread':{'id':thread}}
 elif method=='turn/start':
  turns+=1;turn='turn-'+str(turns)
  prompt=params['input'][0]['text']
  send({'id':rid,'result':{'turn':{'id':turn}}})
  if prompt=='background':
   child=subprocess.Popen([sys.executable,'-c',"import time;from pathlib import Path;time.sleep(.2);Path('background.txt').write_text('complete')"])
   (root/'child-pid').write_text(str(child.pid))
   threading.Thread(target=late_activity,args=(thread,turn),daemon=True).start()
  if prompt=='hang':continue
  event('item/completed',{'threadId':thread,'turnId':turn,'item':{'id':'answer','type':'agentMessage','phase':'final_answer','text':'done'}})
  event('turn/completed',{'threadId':thread,'turn':{'id':turn,'status':'completed'}})
  continue
 elif method=='turn/interrupt':
  send({'id':rid,'result':{}})
  event('turn/completed',{'threadId':thread,'turn':{'id':params['turnId'],'status':'interrupted'}})
  continue
 else:result={}
 send({'id':rid,'result':result})
'''


class NativeSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="native-session-test-")
        self.root = Path(self.temp.name)
        self.binary = self.root / "fake-codex"
        self.binary.write_text(CLI.replace("__PYTHON__", sys.executable))
        self.binary.chmod(0o700)
        self.pool = NativeSessionPool()
        self.events = []
        self.cancel = asyncio.Event()
        self.runner = CodexRunner(binary=str(self.binary), session_pool=self.pool,
                                  request_timeout=2, interrupt_grace_seconds=.2)

    async def asyncTearDown(self):
        await self.pool.close_all()
        self.temp.cleanup()

    async def record(self, event):
        self.events.append(event)

    async def run_turn(self, prompt="ok", **kwargs):
        return await self.runner.run(self.root, prompt, self.record, self.cancel, **kwargs)

    async def test_normal_turn_preserves_native_process_child_and_idle_activity(self):
        first = await self.run_turn("background")
        self.assertIsNone(first.error)
        entry = next(iter(self.pool.entries.values()))
        pid = entry.server.process.pid
        self.assertIsNone(entry.server.process.returncode)
        for _ in range(100):
            if (self.root / "background.txt").exists() and any(e.get("payload", {}).get("background") for e in self.events):
                break
            await asyncio.sleep(.01)
        self.assertEqual((self.root / "background.txt").read_text(), "complete")
        self.assertTrue(any(e.get("payload", {}).get("background") and e["payload"].get("item", {}).get("id") == "background" for e in self.events))
        second = await self.run_turn(thread_id=first.thread_id)
        self.assertIsNone(second.error)
        self.assertEqual(second.session_continuity, "resumed")
        self.assertEqual(next(iter(self.pool.entries.values())).server.process.pid, pid)
        calls = [json.loads(line) for line in (self.root / "protocol.jsonl").read_text().splitlines()]
        self.assertEqual(sum(c.get("method") == "initialize" for c in calls), 1)
        await self.pool.close_project(self.root)
        self.assertFalse(self.pool.entries)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    async def test_user_cancel_closes_native_session(self):
        started = asyncio.Event()
        async def record(event):
            await self.record(event)
            if event["type"] == "started":
                started.set()
        task = asyncio.create_task(self.runner.run(self.root, "hang", record, self.cancel))
        await asyncio.wait_for(started.wait(), 3)
        pid = next(iter(self.pool.entries.values())).server.process.pid
        self.cancel.set()
        result = await asyncio.wait_for(task, 4)
        self.assertEqual(result.error, "cancelled")
        self.assertFalse(self.pool.entries)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    async def test_late_previous_turn_events_cannot_complete_the_next_turn(self):
        first = await self.run_turn("background")
        task = asyncio.create_task(self.run_turn("hang", thread_id=first.thread_id))
        await asyncio.sleep(.3)
        self.assertFalse(task.done())
        self.assertTrue(any(e.get("payload", {}).get("background") for e in self.events))
        self.cancel.set()
        result = await asyncio.wait_for(task, 4)
        self.assertEqual(result.error, "cancelled")

    async def test_same_project_is_serialized_and_other_projects_are_independent(self):
        first = await self.pool.acquire(str(self.binary), self.root, 2, self.record)
        waiting = asyncio.create_task(self.pool.acquire(str(self.binary), self.root, 2, self.record))
        await asyncio.sleep(.03)
        self.assertFalse(waiting.done())
        other = self.root / "other"
        other.mkdir()
        second_project = await self.pool.acquire(str(self.binary), other, 2, self.record)
        self.assertNotEqual(first.server.process.pid, second_project.server.process.pid)
        await self.pool.release(first, keep_alive=True)
        reused = await asyncio.wait_for(waiting, 2)
        self.assertIs(reused.server, first.server)
        await self.pool.release(reused, keep_alive=True)
        await self.pool.release(second_project, keep_alive=True)

    async def test_shutdown_does_not_claim_native_process_reattachment(self):
        result = await self.run_turn()
        self.assertIsNone(result.error)
        process = next(iter(self.pool.entries.values())).server.process
        await self.pool.close_all()
        self.assertIsNotNone(process.returncode)
        with self.assertRaisesRegex(RuntimeError, "shut down"):
            await self.pool.acquire(str(self.binary), self.root, 2, self.record)
