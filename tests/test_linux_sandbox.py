"""Local policy tests and opt-in actual Linux boundary tests; no models.

On a configured Linux executor:
  AUTORESEARCH_TEST_LANDLOCK=1 AUTORESEARCH_EXECUTION_BACKEND=landlock \
  AUTORESEARCH_SANDBOX_UID=... AUTORESEARCH_SANDBOX_GID=... \
  PYTHONPATH=backend python3 -m unittest discover -s tests -p test_linux_sandbox.py
"""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest
from unittest.mock import patch

from autoresearch import linux_sandbox as sandbox


class SandboxConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.environment = {"AUTORESEARCH_EXECUTION_BACKEND": "landlock",
            "AUTORESEARCH_SANDBOX_UID": "12345", "AUTORESEARCH_SANDBOX_GID": "12345"}

    def command(self, writable=True):
        with patch.dict(os.environ, self.environment, clear=True), patch.object(sys, "platform", "linux"), \
             patch.object(os, "geteuid", return_value=0):
            return sandbox.sandbox_command(["/bin/echo", "a; echo not-a-shell"], self.root, writable)

    def test_opt_in_required_and_no_fallback(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(sandbox.SandboxError, "explicit"):
                sandbox.sandbox_command(["/bin/true"], self.root)

    def test_argv_preserves_literals_and_freezes_configuration(self):
        command = self.command()
        self.assertEqual(command[-3:], ["--", "/bin/echo", "a; echo not-a-shell"])
        self.assertEqual(command[1], "-I")
        settings = json.loads(command[command.index("--settings") + 1])
        self.assertEqual(settings["uid"], 12345)
        self.assertEqual(settings["gid"], 12345)
        self.assertEqual(settings["root"], str(self.root.resolve()))
        self.assertTrue(settings["writable"])
        self.assertNotIn("/", settings["read_roots"])
        self.assertNotIn("/tmp", settings["read_roots"])

    def test_readonly_is_explicit_in_frozen_settings(self):
        command = self.command(False)
        self.assertFalse(json.loads(command[command.index("--settings") + 1])["writable"])

    def test_root_identity_and_global_read_root_are_rejected(self):
        for setting in ({"AUTORESEARCH_SANDBOX_UID": "0"},
                        {"AUTORESEARCH_SANDBOX_GID": "0"},
                        {"AUTORESEARCH_SANDBOX_READ_ROOTS": "/"}):
            with self.subTest(setting=setting):
                self.environment.update(setting)
                with self.assertRaises(sandbox.SandboxError):
                    self.command()
                self.environment = {"AUTORESEARCH_EXECUTION_BACKEND": "landlock",
                    "AUTORESEARCH_SANDBOX_UID": "12345", "AUTORESEARCH_SANDBOX_GID": "12345"}

    def test_non_linux_is_blocked(self):
        with patch.dict(os.environ, self.environment), patch.object(sys, "platform", "darwin"):
            with self.assertRaisesRegex(sandbox.SandboxError, "only available on Linux"):
                sandbox.sandbox_command(["/bin/true"], self.root)

    def test_sensitive_environment_is_not_forwarded(self):
        for variable in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "LD_PRELOAD", "PYTHONPATH", "HOME"):
            self.assertNotIn(variable, sandbox.SAFE_ENV)


@unittest.skipUnless(sys.platform.startswith("linux") and os.environ.get("AUTORESEARCH_TEST_LANDLOCK") == "1",
                     "requires opt-in configured Linux host; not a simulated sandbox test")
class RealLinuxSandboxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="autoresearch-kernel-test-", dir="/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o755)
        self.work = self.root / "project"
        self.work.mkdir()
        self.work.chmod(0o777)
        self.python = "/usr/bin/python3"

    async def execute(self, code, writable=True, extra_args=()):
        command = sandbox.sandbox_command([self.python, "-I", "-c", code, *extra_args], self.work, writable)
        process = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.DEVNULL, close_fds=True, start_new_session=True)
        try:
            out, err = await asyncio.wait_for(process.communicate(), 10)
            return process.returncode, out.decode(), err.decode()
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await asyncio.wait_for(process.wait(), 2)

    async def test_actual_filesystem_network_readonly_and_process_boundaries(self):
        result = await sandbox.preflight()
        self.assertTrue(result["ready"])
        self.assertGreaterEqual(result["landlock_abi"], 3)
        for group in result["checks"].values():
            self.assertTrue(all(group.values()), group)

    async def test_inherited_fds_and_credentials_are_closed(self):
        secret = self.root / "outside-secret.txt"
        secret.write_text("outside")
        fd = os.open(secret, os.O_RDONLY)
        try:
            os.set_inheritable(fd, True)
            code = "import os,sys; fd=int(sys.argv[1]);\ntry: os.read(fd,1)\nexcept OSError: print('closed')\nelse: raise SystemExit(4)\nassert 'OPENAI_API_KEY' not in os.environ"
            command = sandbox.sandbox_command([self.python, "-I", "-c", code, str(fd)], self.work)
            with patch.dict(os.environ, {"OPENAI_API_KEY": "TEST_NOT_A_REAL_CREDENTIAL"}):
                process = await asyncio.create_subprocess_exec(*command, pass_fds=(fd,),
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True)
                out, err = await asyncio.wait_for(process.communicate(), 10)
            self.assertEqual(process.returncode, 0, err.decode())
            self.assertEqual(out.strip(), b"closed")
        finally:
            os.close(fd)

    async def test_normal_child_process_works_and_detaching_is_denied(self):
        code = r'''
import subprocess,sys
subprocess.run(['/bin/echo','child-works'],check=True)
try:
 subprocess.Popen(['/bin/sleep','20'],start_new_session=True)
except PermissionError:
 print('detach-denied')
else:
 raise SystemExit(4)
'''
        result, out, err = await self.execute(code)
        self.assertEqual(result, 0, err)
        self.assertIn("child-works", out)
        self.assertIn("detach-denied", out)

    async def test_python_script_file_runs_but_other_ioctls_stay_denied(self):
        script = self.work / "experiment.py"
        script.write_text("from pathlib import Path\nPath('result.txt').write_text('executed')\nprint('script-ok')\n")
        script.chmod(0o644)
        code = r'''
import errno,fcntl,os,subprocess,sys
result=subprocess.run([sys.executable,'-B','experiment.py'],check=True,capture_output=True,text=True)
assert result.stdout.strip() == 'script-ok'
with open('experiment.py','rb') as source:
 fcntl.ioctl(source, 0x5451) # FIOCLEX: safe close-on-exec
 for request in (0x5450, 0x40086602, 0x5401): # FIONCLEX, FS_IOC_SETFLAGS, TCGETS
  try: fcntl.ioctl(source,request,bytes(64))
  except OSError as exc: assert exc.errno == errno.EPERM, (request,exc.errno)
  else: raise AssertionError(('unexpected ioctl allowed',request))
print('script-and-ioctl-ok')
'''
        result, out, err = await self.execute(code)
        self.assertEqual(result, 0, err)
        self.assertIn("script-and-ioctl-ok", out)
        self.assertEqual((self.work / "result.txt").read_text(), "executed")

    async def test_seccomp_denies_native_syscalls_and_namespace_clone(self):
        code = r'''
import ctypes,errno,platform
c=ctypes.CDLL(None,use_errno=True); c.syscall.restype=ctypes.c_long
numbers={'x86_64': {'io_uring_setup':425,'ptrace':101,'unshare':272,'clone':56,'mount':165,
                    'shmget':29,'msgget':68,'semget':64,'prlimit64':302,'sched_setaffinity':203},
         'aarch64': {'io_uring_setup':425,'ptrace':117,'unshare':97,'clone':220,'mount':40,
                    'shmget':194,'msgget':186,'semget':190,'prlimit64':261,'sched_setaffinity':122}}[platform.machine()]
for name,number in numbers.items():
 args=(0x10000000 | 17,0,0,0,0) if name=='clone' else ((1,0,0,0,0) if name=='prlimit64' else (0,0,0,0,0))
 ctypes.set_errno(0)
 result=c.syscall(number,*args)
 assert result == -1 and ctypes.get_errno() == errno.EPERM,(name,result,ctypes.get_errno())
assert c.syscall(numbers['prlimit64'],0,0,0,0) == 0, 'self limits must remain readable'
print('native-denials-ok')
'''
        result, out, err = await self.execute(code)
        self.assertEqual(result, 0, err)
        self.assertIn("native-denials-ok", out)

    async def test_cancellation_kills_inherited_process_group(self):
        code = "import subprocess,time;from pathlib import Path;p=subprocess.Popen(['/bin/sleep','60']);Path('child-pid').write_text(str(p.pid));time.sleep(60)"
        process = await asyncio.create_subprocess_exec(*sandbox.sandbox_command([self.python, "-I", "-c", code], self.work),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True)
        child_pid = None
        try:
            for _ in range(100):
                if (self.work / "child-pid").exists():
                    child_pid = int((self.work / "child-pid").read_text())
                    break
                await asyncio.sleep(.03)
            self.assertIsNotNone(child_pid)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await asyncio.wait_for(process.communicate(), 3)
        if child_pid:
            # A container init may not reap an orphan immediately; a zombie is
            # stopped. Verify no descendant is still executing after cleanup.
            status = Path(f"/proc/{child_pid}/stat")
            if status.exists():
                self.assertEqual(status.read_text().rsplit(")", 1)[1].split()[0], "Z")


if __name__ == "__main__":
    unittest.main()
