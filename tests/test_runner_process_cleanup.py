"""Owned app-server/MCP process cleanup, without CLI accounts or models."""
import asyncio
import contextlib
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from autoresearch.runner import _AppServer


@unittest.skipUnless(os.name == "posix", "tests POSIX owned process groups")
class AppServerCleanupTests(unittest.IsolatedAsyncioTestCase):
    async def test_darwin_zombie_group_denial_is_retried_until_reaped(self):
        server = _AppServer("unused", Path("."), 2)
        server.process = SimpleNamespace(pid=12345)
        with patch("autoresearch.runner.sys.platform", "darwin"), patch("autoresearch.runner.os.killpg", side_effect=[PermissionError(1, "zombie-only group"), ProcessLookupError(3, "reaped")]) as send:
            self.assertFalse(await server.signal_owned_group(signal.SIGTERM))
            self.assertEqual(send.call_count, 2)
            self.assertTrue(all(call.args == (12345, signal.SIGTERM) for call in send.call_args_list))

    async def test_persistent_or_non_darwin_group_denials_remain_errors(self):
        server = _AppServer("unused", Path("."), 2)
        server.process = SimpleNamespace(pid=12345)
        for platform, attempts in (("darwin", 11), ("linux", 1)):
            with self.subTest(platform=platform), patch("autoresearch.runner.sys.platform", platform), patch("autoresearch.runner.os.killpg", side_effect=PermissionError(1, "denied")) as send:
                with self.assertRaises(PermissionError):
                    await server.signal_owned_group(signal.SIGKILL)
                self.assertEqual(send.call_count, attempts)

    async def test_exited_leader_still_stops_mcp_and_its_separate_worker_group(self):
        with tempfile.TemporaryDirectory(prefix="autoresearch-group-cleanup-") as directory:
            root = Path(directory)
            helper = root / "fake-mcp.py"
            helper.write_text('''import os,signal,subprocess,sys,time
from pathlib import Path
worker=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],start_new_session=True,
    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def stop(*args): raise SystemExit(0)
signal.signal(signal.SIGTERM,stop)
Path('worker.pid').write_text(str(worker.pid))
Path('mcp.pid').write_text(str(os.getpid()))
try:
 while True: time.sleep(.1)
finally:
 os.killpg(worker.pid,signal.SIGKILL)
 worker.wait(timeout=2)
 Path('mcp-cleaned').write_text('yes')
''')
            fake = root / "fake-cli"
            fake.write_text("#!" + sys.executable + "\n" + '''import json,subprocess,sys,time
from pathlib import Path
request=json.loads(sys.stdin.readline())
print(json.dumps({'id':request['id'],'result':{}}),flush=True)
sys.stdin.readline()
subprocess.Popen([sys.executable,'fake-mcp.py'],stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
while not Path('mcp.pid').exists(): time.sleep(.01)
''')
            fake.chmod(0o700)
            server = _AppServer(str(fake), root, 2)
            worker_pid = None
            try:
                await server.start()
                await asyncio.wait_for(server.process.wait(), 3)
                self.assertEqual(server.process.returncode, 0)
                worker_pid = int((root / "worker.pid").read_text())
                await asyncio.wait_for(server.close(), 5)
                self.assertTrue((root / "mcp-cleaned").exists(), "MCP must receive TERM and finish its cleanup")
                with self.assertRaises(ProcessLookupError):
                    os.kill(worker_pid, 0)
            finally:
                if server.process:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(server.process.pid, signal.SIGKILL)
                if worker_pid:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(worker_pid, signal.SIGKILL)
                await server.close()


if __name__ == "__main__":
    unittest.main()
