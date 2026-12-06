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
import shutil
import shlex
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from autoresearch import linux_sandbox as sandbox


class SandboxConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.environment = {"AUTORESEARCH_EXECUTION_BACKEND": "landlock",
            "AUTORESEARCH_SANDBOX_UID": "12345", "AUTORESEARCH_SANDBOX_GID": "12345"}

    def command(self, writable=True, devices=()):
        with patch.dict(os.environ, self.environment, clear=True), patch.object(sys, "platform", "linux"), \
             patch.object(os, "geteuid", return_value=0), \
             patch.object(sandbox, "_gpu_devices", return_value=list(devices)):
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

    def test_gpu_auto_preserves_nonzero_device_number_in_frozen_settings(self):
        devices = ["/dev/nvidia4", "/dev/nvidiactl", "/dev/nvidia-uvm"]
        with patch.object(sandbox, "gpu_identity", return_value=(10004, 10004)):
            command = self.command(devices=devices)
        settings = json.loads(command[command.index("--settings") + 1])
        self.assertEqual(settings["gpu_mode"], "auto")
        self.assertEqual(settings["uid"], 10004)
        self.assertEqual(settings["gpu_devices"], devices)
        self.assertNotIn("/dev/nvidia0", settings["gpu_devices"])

    def test_gpu_off_does_not_grant_visible_devices(self):
        self.environment["AUTORESEARCH_SANDBOX_GPU"] = "off"
        command = self.command(devices=["/dev/nvidia4"])
        settings = json.loads(command[command.index("--settings") + 1])
        self.assertEqual(settings["gpu_mode"], "off")
        self.assertEqual(settings["gpu_devices"], [])

    def test_invalid_gpu_configuration_is_reported(self):
        self.environment["AUTORESEARCH_SANDBOX_GPU"] = "typo"
        with self.assertRaisesRegex(sandbox.SandboxError, "auto or off"):
            self.command()

    def test_only_real_compute_devices_are_discovered(self):
        def node(name, mode=stat.S_IFCHR, symlink=False):
            value = Mock()
            value.name = name
            value.is_symlink.return_value = symlink
            value.stat.return_value.st_mode = mode
            value.__str__ = lambda _: "/dev/" + name
            return value
        candidates = [node("nvidia4"), node("nvidiactl"), node("nvidia-uvm"),
                      node("nvidia-modeset"), node("nvidia-uvm-tools"), node("nvidia-caps"),
                      node("nvidia1", symlink=True), node("nvidia2", stat.S_IFREG)]
        with patch.object(Path, "glob", return_value=candidates):
            self.assertEqual(sandbox._gpu_devices(),
                             ["/dev/nvidia-uvm", "/dev/nvidia4", "/dev/nvidiactl"])

    def test_cuda_selection_environment_is_preserved(self):
        # A scheduler/container's explicit device restriction must survive the
        # executor boundary; an absent variable must not be invented as "0".
        self.assertIn("CUDA_VISIBLE_DEVICES", sandbox.SAFE_ENV)
        self.assertIn("CUDA_DEVICE_ORDER", sandbox.SAFE_ENV)
        self.assertIn("LD_LIBRARY_PATH", sandbox.SAFE_ENV)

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


@unittest.skipUnless(sys.platform.startswith("linux") and os.environ.get("AUTORESEARCH_TEST_GPU") == "1",
                     "requires opt-in real NVIDIA GPU and CUDA PyTorch; never substitutes CPU")
class RealGpuSandboxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="autoresearch-gpu-test-", dir="/tmp")
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.work.chmod(0o777)
        self.python = shutil.which("python3") or sys.executable
        self.gpu_mode = patch.dict(os.environ, {"AUTORESEARCH_SANDBOX_GPU": "auto"})
        self.gpu_mode.start()
        self.addCleanup(self.gpu_mode.stop)

    async def execute(self, code, writable=True, timeout=45, through_shell=False):
        command = [self.python, "-I", "-c", code]
        if through_shell:
            # The trailing shell statement prevents sh from replacing itself
            # with Python: CUDA must work in a real descendant process too.
            command = ["/bin/sh", "-c", shlex.join(command) + '; result=$?; exit "$result"']
        process = await asyncio.create_subprocess_exec(
            *sandbox.sandbox_command(command, self.work, writable),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL, close_fds=True, start_new_session=True)
        try:
            out, err = await asyncio.wait_for(process.communicate(), timeout)
            self.assertEqual(process.returncode, 0, err.decode() + out.decode())
            return out.decode()
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await asyncio.wait_for(process.wait(), 2)

    async def test_actual_torch_computation_and_nonroot_artifact(self):
        output = await self.execute(r"""
import json,os,pathlib,torch
assert os.geteuid() != 0 and os.getegid() != 0
assert torch.cuda.is_available(), 'actual executor must have usable CUDA'
torch.backends.cuda.matmul.allow_tf32 = False
x = torch.arange(1024, dtype=torch.float64, device='cuda').reshape(32,32) / 1024
actual = (x @ x.T).cpu()
expected = x.cpu() @ x.cpu().T
torch.cuda.synchronize()
error = (actual - expected).abs().max().item()
assert error < 1e-12, error
result = {'uid':os.geteuid(), 'device':str(x.device), 'device_name':torch.cuda.get_device_name(0),
          'max_error':error, 'sum':actual.sum().item()}
pathlib.Path('gpu-result.json').write_text(json.dumps(result))
print(json.dumps(result))
""", through_shell=True)
        artifact = json.loads((self.work / "gpu-result.json").read_text())
        self.assertEqual(artifact, json.loads(output))
        self.assertTrue(artifact["device"].startswith("cuda:"))
        self.assertLess(artifact["max_error"], 1e-12)

    async def test_readonly_workspace_can_compute_without_writing_files(self):
        await self.execute(r"""
import ctypes,errno,pathlib,torch
cuda=ctypes.CDLL('libcuda.so.1'); assert cuda.cuInit(0)==0
count=ctypes.c_int(); assert cuda.cuDeviceGetCount(ctypes.byref(count))==0 and count.value>0
assert torch.arange(256, device='cuda').sum().item()==32640
torch.cuda.synchronize()
try: pathlib.Path('should-not-exist').write_text('bad')
except PermissionError: pass
else: raise AssertionError('readonly boundary was lost')
print('readonly-gpu-ok')
""", writable=False)
        self.assertFalse((self.work / "should-not-exist").exists())

    async def test_distinct_projects_cannot_read_private_proc_or_write_peer_state(self):
        peer_root = self.work / 'peer-project'
        peer_root.mkdir(mode=0o777)
        peer_root.chmod(0o777)
        code = "import json,os,time;from pathlib import Path;Path('ready.json').write_text(json.dumps({'uid':os.getuid(),'pid':os.getpid()}));time.sleep(60)"
        peer = await asyncio.create_subprocess_exec(
            *sandbox.sandbox_command([self.python, "-I", "-c", code], peer_root),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL, close_fds=True, start_new_session=True)
        try:
            async def wait_for_peer():
                while not (peer_root / 'ready.json').exists():
                    if peer.returncode is not None:
                        out, err = await peer.communicate()
                        self.fail(err.decode() + out.decode())
                    await asyncio.sleep(.05)
            await asyncio.wait_for(wait_for_peer(), 15)
            identity = json.loads((peer_root / 'ready.json').read_text())
            await self.execute("""
import errno,os
peer_pid,peer_uid = %d,%d
assert os.geteuid() != peer_uid, 'projects must have distinct execution identities'
for name,flags in [('environ',os.O_RDONLY),('mem',os.O_RDONLY),('oom_score_adj',os.O_WRONLY)]:
 try: fd=os.open('/proc/'+str(peer_pid)+'/'+name,flags)
 except OSError as exc: assert exc.errno in (errno.EACCES,errno.EPERM),(name,exc.errno)
 else:
  os.close(fd)
  raise AssertionError('cross-project proc access allowed: '+name)
print('cross-project-proc-denied')
""" % (identity['pid'], identity['uid']))
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(peer.pid, signal.SIGKILL)
            await asyncio.wait_for(peer.communicate(), 5)

    async def test_gpu_off_really_denies_device_and_keeps_cpu_working(self):
        with patch.dict(os.environ, {"AUTORESEARCH_SANDBOX_GPU": "off"}):
            await self.execute(r"""
import errno,os,pathlib
try: os.open('/dev/nvidiactl',os.O_RDWR)
except OSError as exc: assert exc.errno in (errno.EACCES,errno.EPERM)
else: raise AssertionError('GPU off policy allowed device access')
assert sum(range(256))==32640
pathlib.Path('cpu-result.txt').write_text('32640')
""")
        self.assertEqual((self.work / "cpu-result.txt").read_text(), "32640")

    async def test_gpu_local_listener_does_not_enable_network_clients(self):
        await self.execute(r"""
import errno,os,socket
for family,kind in [(socket.AF_INET,socket.SOCK_STREAM),(socket.AF_INET,socket.SOCK_DGRAM),
                    (socket.AF_INET6,socket.SOCK_STREAM),(socket.AF_UNIX,socket.SOCK_STREAM),
                    (socket.AF_UNIX,socket.SOCK_DGRAM)]:
 try: opened=socket.socket(family,kind)
 except OSError as exc: assert exc.errno==errno.EPERM,(family,kind,exc.errno)
 else:
  opened.close()
  raise AssertionError(('unexpected socket allowed',family,kind))
listener=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET|socket.SOCK_CLOEXEC)
address='\0autoresearch-gpu-test-'+str(os.getpid())
listener.bind(address);listener.listen(1)
client=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
try:
 try: client.connect(address)
 except OSError as exc: assert exc.errno==errno.EPERM,exc.errno
 else: raise AssertionError('connect must stay blocked')
finally: client.close();listener.close()
try: pair=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
except OSError as exc: assert exc.errno==errno.EPERM,exc.errno
else:
 for sock in pair: sock.close()
 raise AssertionError('socketpair must stay blocked')
print('local-listener-only')
""")

    async def test_gpu_ioctls_do_not_enable_filesystem_or_terminal_controls(self):
        await self.execute(r"""
import ctypes,errno,fcntl,os,platform
libc=ctypes.CDLL(None,use_errno=True); libc.syscall.restype=ctypes.c_long
number={'x86_64':16,'aarch64':29}[platform.machine()]
fd=os.open('ioctl-target',os.O_WRONLY|os.O_CREAT,0o600)
try:
 assert fcntl.ioctl(fd,0x5451)==0
 # On a regular file these NVIDIA requests must pass seccomp, then fail
 # ENOTTY at the filesystem. UVM starts at 1; use 3 to avoid generic FIBMAP.
 for request in (3,0xff,0x4600,0xc020462a,0x30000001,0x30000002):
  ctypes.set_errno(0)
  result=libc.syscall(number,fd,ctypes.c_ulong(request),ctypes.c_void_p())
  assert result==-1 and ctypes.get_errno()==errno.ENOTTY,(request,result,ctypes.get_errno())
 for request in (0,0x100,0x4500,0x4700,0x30000000,0x30000003,0x5450,0x40086602,0x5401):
  for extended in (request,request | (1<<32)):
   ctypes.set_errno(0)
   result=libc.syscall(number,fd,ctypes.c_ulong(extended),ctypes.c_void_p())
   assert result==-1 and ctypes.get_errno()==errno.EPERM,(extended,result,ctypes.get_errno())
finally: os.close(fd)
print('gpu-ioctl-boundary-ok')
""")

    async def test_gpu_process_is_killed_with_owned_process_group(self):
        code = r"""
import json,os,pathlib,time,torch
value=torch.arange(256,dtype=torch.float32,device='cuda')
assert value.sum().item()==32640.0; torch.cuda.synchronize()
pathlib.Path('gpu-running.json').write_text(json.dumps({'pid':os.getpid(),'device':str(value.device)}))
time.sleep(60)
pathlib.Path('gpu-finished').write_text('unexpected')
"""
        process = await asyncio.create_subprocess_exec(
            *sandbox.sandbox_command([self.python, "-I", "-c", code], self.work),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL, close_fds=True, start_new_session=True)
        try:
            async def wait_for_gpu():
                while not (self.work / "gpu-running.json").exists():
                    if process.returncode is not None:
                        out, err = await process.communicate()
                        self.fail(err.decode() + out.decode())
                    await asyncio.sleep(.1)
            await asyncio.wait_for(wait_for_gpu(), 45)
            marker = json.loads((self.work / "gpu-running.json").read_text())
            self.assertEqual(marker["pid"], process.pid)
            self.assertTrue(marker["device"].startswith("cuda:"))
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await asyncio.wait_for(process.communicate(), 5)
        self.assertFalse(Path(f"/proc/{process.pid}").exists())
        self.assertFalse((self.work / "gpu-finished").exists())


if __name__ == "__main__":
    unittest.main()
