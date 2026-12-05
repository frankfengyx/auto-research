"""Owned app-server/MCP process cleanup, without CLI accounts or models."""
import asyncio
import contextlib
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest

from autoresearch.runner import _AppServer


@unittest.skipUnless(os.name == "posix", "tests POSIX owned process groups")
class AppServerCleanupTests(unittest.IsolatedAsyncioTestCase):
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
