"""Native ACP process/terminal lifetimes, using local protocol fixtures."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from autoresearch.external_runners import KimiRunner, QwenRunner
from autoresearch.workbuddy_runner import WorkBuddyRunner
from autoresearch.native_sessions import NativeSessionPool


CLI = r'''#!__PYTHON__
import json,os,subprocess,sys,threading,time
from pathlib import Path
root=Path.cwd();sessions=0
def send(value):print(json.dumps({'jsonrpc':'2.0',**value}),flush=True)
def finish():
 send({'method':'session/update','params':{'sessionId':session,'update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'done'}}}})
 send({'id':prompt_id,'result':{'stopReason':'end_turn'}})
def late_activity(sid):
 time.sleep(.1)
 send({'method':'session/update','params':{'sessionId':sid,'update':{'sessionUpdate':'tool_call_update','toolCallId':'background','status':'completed','title':'Background result'}}})
for line in sys.stdin:
 m=json.loads(line);method=m.get('method');params=m.get('params',{})
 with (root/'protocol.jsonl').open('a') as f:f.write(json.dumps(m)+'\n')
 if method is None:
  if m.get('id')==900:finish()
  continue
 if 'id' not in m:continue
 rid=m['id'];result={}
 if method=='initialize':result={'protocolVersion':1,'agentCapabilities':{'loadSession':False}}
 elif method=='session/new':
  sessions+=1;session='session-'+str(sessions)
  result={'sessionId':session,'configOptions':[]}
 elif method=='session/prompt':
  prompt_id=rid;session=params['sessionId'];text=params['prompt'][0]['text']
  if text.endswith('hang'):continue
  if text.endswith('native_job') or text.endswith('terminal_job'):
   source="import time;from pathlib import Path;time.sleep(.2);Path('job-result.txt').write_text('complete')"
   threading.Thread(target=late_activity,args=(session,),daemon=True).start()
   if text.endswith('terminal_job'):
    send({'id':900,'method':'terminal/create','params':{'sessionId':session,'command':sys.executable,'args':['-c',source]}})
   else:
    subprocess.Popen([sys.executable,'-c',source]);finish()
  else:finish()
  continue
 send({'id':rid,'result':result})
'''


class AcpSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="acp-session-test-")
        self.root = Path(self.temp.name).resolve()
        self.binary = self.root / "acp-fixture"
        self.binary.write_text(CLI.replace("__PYTHON__", sys.executable))
        self.binary.chmod(0o700)
        self.pool = NativeSessionPool()
        self.events = []

    async def asyncTearDown(self):
        await self.pool.close_all()
        self.temp.cleanup()

    async def record(self, event):
        self.events.append(event)

    async def test_all_vendors_keep_native_session_and_background_work_between_turns(self):
        for cls in (KimiRunner, WorkBuddyRunner, QwenRunner):
            with self.subTest(agent=cls.agent_id):
                root = self.root / cls.agent_id
                root.mkdir()
                runner = cls(binary=str(self.binary), request_timeout=2, session_pool=self.pool)
                cancel = asyncio.Event()
                prompt = "native_job" if cls is QwenRunner else "terminal_job"
                first = await runner.run(root, prompt, self.record, cancel)
                self.assertIsNone(first.error, first.error)
                entry = next(e for e in self.pool.acp.entries.values() if e.cwd == root)
                pid = entry.client.process.pid
                if cls is not QwenRunner:
                    self.assertTrue(entry.client.terminals)
                for _ in range(150):
                    if (root / "job-result.txt").exists():
                        break
                    await asyncio.sleep(.01)
                self.assertEqual((root / "job-result.txt").read_text(), "complete")
                self.assertTrue(any(e["payload"].get("background") for e in self.events if e.get("type") == "activity"))
                second = await runner.run(root, "continue", self.record, cancel, thread_id=first.thread_id)
                self.assertIsNone(second.error)
                self.assertEqual(second.session_continuity, "resumed")
                self.assertEqual(entry.client.process.pid, pid)
                calls = [json.loads(line) for line in (root / "protocol.jsonl").read_text().splitlines()]
                self.assertEqual(sum(c.get("method") == "initialize" for c in calls), 1)
                self.assertEqual(sum(c.get("method") == "session/new" for c in calls), 1)
                await self.pool.close_project(root)
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)

    async def test_cancel_closes_waiting_native_session(self):
        runner = WorkBuddyRunner(binary=str(self.binary), request_timeout=2, session_pool=self.pool)
        cancel, started = asyncio.Event(), asyncio.Event()
        async def record(event):
            if event["type"] == "started":started.set()
        task = asyncio.create_task(runner.run(self.root, "hang", record, cancel))
        await asyncio.wait_for(started.wait(), 3)
        process = next(iter(self.pool.acp.entries.values())).client.process
        cancel.set()
        result = await asyncio.wait_for(task, 3)
        self.assertEqual(result.error, "cancelled")
        self.assertFalse(self.pool.acp.entries)
        self.assertIsNotNone(process.returncode)

    async def test_session_observers_do_not_mix_background_output_into_new_answer(self):
        runner = WorkBuddyRunner(binary=str(self.binary), request_timeout=2, session_pool=self.pool)
        first = await runner.run(self.root, "terminal_job", self.record, asyncio.Event())
        second = await runner.run(self.root, "next session", self.record, asyncio.Event())
        self.assertNotEqual(first.thread_id, second.thread_id)
        self.assertEqual(second.text, "done")
        await asyncio.sleep(.2)
        background = [e for e in self.events if e.get("payload", {}).get("background")]
        self.assertTrue(any(e["thread_id"] == first.thread_id for e in background))
