"""Opt-in Linux foreground executor without user namespaces.

This helper is deliberately standalone: it can be copied to a host and run with
``python3 linux_sandbox.py --preflight``. It never runs a model. Landlock confines
file opens; seccomp blocks networking, metadata mutations outside Landlock's
coverage, privilege changes and process-group escape. The caller must start a
new session and kill its process group on completion/cancellation.

Only system runtime roots and the project are readable. Extra runtime/dataset
roots are an administrator decision, via AUTORESEARCH_SANDBOX_READ_ROOTS (colon
separated). Visible NVIDIA compute devices are available in GPU auto mode;
AUTORESEARCH_SANDBOX_GPU=off disables them. This is not a resource quota manager.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import ctypes
import ctypes.util
import errno
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import stat
import sys
import tempfile

if __package__:
    from .gpu_identity import gpu_identity, IdentityError
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gpu_identity import gpu_identity, IdentityError


class SandboxError(RuntimeError):
    pass


READ = (1 << 0) | (1 << 2) | (1 << 3)
WRITE = sum(1 << bit for bit in (1, 4, 5, 7, 8, 12, 13, 14))
DEFAULT_READ_ROOTS = ("/usr", "/bin", "/lib", "/lib64")
READ_FILES = ("/etc/ld.so.cache", "/etc/localtime", "/etc/nsswitch.conf", "/etc/passwd",
              "/dev/urandom", "/dev/random")
SAFE_ENV = {"PATH", "LANG", "LC_ALL", "TERM", "PYTHONUNBUFFERED", "OMP_NUM_THREADS",
            "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE",
            "CUDA_VISIBLE_DEVICES", "CUDA_DEVICE_ORDER", "NVIDIA_VISIBLE_DEVICES", "LD_LIBRARY_PATH"}


def _gpu_devices() -> list[str]:
    """Only compute nodes already exposed by the host/container device policy."""
    result = []
    for path in Path('/dev').glob('nvidia*'):
        if re.fullmatch(r'nvidia(?:\d+|ctl|-uvm)', path.name):
            if not path.is_symlink() and stat.S_ISCHR(path.stat().st_mode):
                result.append(str(path))
    return sorted(result)
# Landlock ABI 3 does not cover chmod/chown/utime/xattr. Deny these globally,
# including inside the workspace, instead of relying on mode bits outside it.
DENIED_SYSCALLS = (
    "socket socketpair socketcall connect bind listen accept accept4 sendto sendmsg sendmmsg "
    "recvfrom recvmsg recvmmsg shutdown getsockopt setsockopt io_uring_setup io_uring_enter io_uring_register "
    "ptrace process_vm_readv process_vm_writev pidfd_getfd pidfd_open pidfd_send_signal "
    "mount umount umount2 pivot_root chroot fsopen fsconfig fsmount move_mount open_tree mount_setattr "
    "unshare setns setsid setpgid mknod mknodat bpf perf_event_open userfaultfd "
    "reboot kexec_load kexec_file_load init_module finit_module delete_module swapon swapoff "
    "keyctl add_key request_key open_by_handle_at name_to_handle_at "
    "setuid setgid setreuid setregid setresuid setresgid setfsuid setfsgid setgroups capset "
    "chmod fchmod fchmodat fchmodat2 chown fchown lchown fchownat "
    "utime utimes futimesat utimensat setxattr lsetxattr fsetxattr removexattr lremovexattr fremovexattr "
    "kill tkill tgkill rt_sigqueueinfo rt_tgsigqueueinfo prctl personality "
    "inotify_init inotify_init1 inotify_add_watch "
    "ipc shmget shmat shmdt shmctl msgget msgsnd msgrcv msgctl semget semop semtimedop semctl "
    "setpriority sched_setaffinity sched_setparam sched_setscheduler sched_setattr ioprio_set "
    "migrate_pages move_pages "
    "acct quotactl iopl ioperm syslog fanotify_init lookup_dcookie nfsservctl "
    "settimeofday clock_settime clock_adjtime adjtimex sethostname setdomainname "
    "process_madvise process_mrelease memfd_secret"
).split()
CLONE_NAMESPACE_FLAGS = (0x00000080, 0x00020000, 0x02000000, 0x04000000,
                         0x08000000, 0x10000000, 0x20000000, 0x40000000)


def _libc():
    lib = ctypes.CDLL(None, use_errno=True)
    lib.syscall.restype = ctypes.c_long
    lib.prctl.restype = ctypes.c_int
    return lib


def _check(value: int, operation: str) -> int:
    if value < 0:
        code = ctypes.get_errno()
        raise SandboxError(f"{operation}: {os.strerror(code)} (errno {code})")
    return value


def kernel_info() -> dict:
    if not sys.platform.startswith("linux") or platform.machine() not in {"x86_64", "aarch64"}:
        raise SandboxError("Landlock executor requires Linux x86_64 or aarch64")
    libc = _libc()
    abi = _check(libc.syscall(444, ctypes.c_void_p(), ctypes.c_size_t(0), ctypes.c_uint(1)),
                 "Landlock ABI probe")
    if abi < 3:
        raise SandboxError(f"Landlock ABI >= 3 is required; kernel reports {abi}")
    library = ctypes.util.find_library("seccomp")
    if not library:
        raise SandboxError("libseccomp is required; install the system libseccomp2 package")
    return {"backend": "landlock", "landlock_abi": abi, "seccomp_library": library}


def _configuration(root: Path, writable: bool, identity_root: Path | None = None) -> dict:
    if os.environ.get("AUTORESEARCH_EXECUTION_BACKEND") != "landlock":
        raise SandboxError("Landlock executor requires explicit AUTORESEARCH_EXECUTION_BACKEND=landlock")
    if not sys.platform.startswith("linux"):
        raise SandboxError("Landlock executor is only available on Linux")
    root = root.resolve(strict=True)
    if not root.is_dir() or str(root) == "/":
        raise SandboxError("Sandbox root must be a project directory, never /")
    try:
        uid = int(os.environ.get("AUTORESEARCH_SANDBOX_UID", str(os.getuid())))
        gid = int(os.environ.get("AUTORESEARCH_SANDBOX_GID", str(os.getgid())))
    except ValueError as exc:
        raise SandboxError("Sandbox UID/GID must be numeric") from exc
    if uid <= 0 or gid <= 0:
        raise SandboxError("Configure a dedicated non-root AUTORESEARCH_SANDBOX_UID and AUTORESEARCH_SANDBOX_GID")
    if os.geteuid() != 0 and (uid != os.getuid() or gid != os.getgid()):
        raise SandboxError("An unprivileged executor cannot switch to the configured UID/GID")
    roots = []
    for item in (*DEFAULT_READ_ROOTS, *os.environ.get("AUTORESEARCH_SANDBOX_READ_ROOTS", "").split(os.pathsep)):
        if not item:
            continue
        path = Path(item)
        if not path.is_absolute():
            raise SandboxError("Sandbox read roots must be absolute paths")
        if not path.exists():
            if item in DEFAULT_READ_ROOTS:
                continue
            raise SandboxError(f"Configured sandbox read root does not exist: {item}")
        resolved = str(path.resolve())
        if resolved == "/":
            raise SandboxError("Granting the entire filesystem as a read root is forbidden")
        if resolved not in roots:
            roots.append(resolved)
    gpu_mode = os.environ.get("AUTORESEARCH_SANDBOX_GPU", "auto")
    if gpu_mode not in {"auto", "off"}:
        raise SandboxError("AUTORESEARCH_SANDBOX_GPU must be auto or off")
    devices = _gpu_devices() if gpu_mode == "auto" else []
    if devices:
        try:
            uid, gid = gpu_identity(identity_root or root)
        except IdentityError as exc:
            raise SandboxError(str(exc)) from exc
    return {"root": str(root), "writable": bool(writable), "uid": uid, "gid": gid, "read_roots": roots,
            "gpu_mode": gpu_mode, "gpu_devices": devices}


def sandbox_command(argv: list[str], root: Path, writable: bool = True, *, _identity_root: Path | None = None) -> list[str]:
    """Freeze administrator settings in argv, not in an agent-controlled env.

    The caller must use close_fds=True, start_new_session=True, and bounded
    process-group cleanup even after the leader exits. No fallback is provided.
    """
    if not argv or not all(isinstance(arg, str) and "\0" not in arg for arg in argv):
        raise SandboxError("Sandbox command must be a nonempty argv list")
    settings = _configuration(Path(root), writable, _identity_root)
    return [sys.executable, "-I", str(Path(__file__).resolve()), "--settings", json.dumps(settings), "--", *argv]


def _drop_privileges(libc, uid: int, gid: int) -> None:
    _check(libc.prctl(38, 1, 0, 0, 0), "PR_SET_NO_NEW_PRIVS")
    if os.geteuid() == 0:
        os.setgroups([])
        for capability in range(64):
            result = libc.prctl(24, capability, 0, 0, 0)  # PR_CAPBSET_DROP
            if result < 0 and ctypes.get_errno() != errno.EINVAL:
                _check(result, "Capability bounding-set drop")
        os.setresgid(gid, gid, gid)
        os.setresuid(uid, uid, uid)
    elif os.getuid() != uid or os.getgid() != gid:
        raise SandboxError("Executor UID/GID does not match the dedicated account")
    elif any(group != gid for group in os.getgroups()):
        raise SandboxError("Dedicated execution account must not have supplementary groups")
    class Header(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]
    class Data(ctypes.Structure):
        _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32), ("inheritable", ctypes.c_uint32)]
    header, data = Header(0x20080522, 0), (Data * 2)()
    _check(libc.capset(ctypes.byref(header), ctypes.byref(data)), "Clear capabilities")
    _check(libc.capget(ctypes.byref(header), ctypes.byref(data)), "Read capabilities")
    if any(part.effective or part.permitted or part.inheritable for part in data):
        raise SandboxError("Failed to clear Linux capabilities")
    _check(libc.prctl(47, 4, 0, 0, 0), "Clear ambient capabilities")
    _check(libc.prctl(4, 0, 0, 0, 0), "PR_SET_DUMPABLE")
    if os.geteuid() == 0 or os.getegid() == 0:
        raise SandboxError("Executor refused root identity")


def _restrict_files(libc, settings: dict, abi: int) -> None:
    class Ruleset(ctypes.Structure):
        _fields_ = [("handled_access_fs", ctypes.c_uint64)]
    class PathBeneath(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]
    handled = (1 << (16 if abi >= 5 else 15)) - 1
    attribute = Ruleset(handled)
    ruleset = _check(libc.syscall(444, ctypes.byref(attribute), ctypes.sizeof(attribute), 0), "Landlock create ruleset")
    try:
        grants = [(path, READ) for path in settings["read_roots"]]
        grants.extend((path, 1 << 2) for path in READ_FILES if Path(path).exists())
        grants.append(("/dev/null", (1 << 1) | (1 << 2)))
        if settings.get("gpu_devices"):
            grants.extend((path, (1 << 1) | (1 << 2) | ((1 << 15) if abi >= 5 else 0))
                          for path in settings["gpu_devices"])
            # CUDA/NVML inspect driver, topology and their own mappings. Do not
            # expose /proc as a whole (other processes may contain credentials).
            grants.extend((path, READ) for path in (
                "/proc/driver/nvidia", "/proc/cpuinfo", "/proc/meminfo",
                "/proc/stat", "/proc/sys/kernel/osrelease", "/proc/sys/vm/mmap_min_addr",
                "/sys/devices", "/sys/module/nvidia",
                "/sys/bus/pci", "/usr/local/cuda/compat") if Path(path).exists())
            # CUDA names newly-created threads via /proc/self/task/<tid>/comm.
            # Landlock cannot express descendant PID/TID wildcards. Unix procfs
            # permissions isolate these writes using a distinct project UID.
            # No create/delete/metadata privileges are granted here.
            grants.append(("/proc", (1 << 1) | (1 << 2) | (1 << 14)))
        grants.append((settings["root"], READ | (WRITE if settings["writable"] else 0)))
        for path, access in grants:
            fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
            try:
                if not stat.S_ISDIR(os.fstat(fd).st_mode):
                    access &= (1 << 0) | (1 << 1) | (1 << 2) | (1 << 14) | (1 << 15)
                rule = PathBeneath(access, fd)
                _check(libc.syscall(445, ruleset, 1, ctypes.byref(rule), 0), "Landlock add path rule")
            finally:
                os.close(fd)
        _check(libc.syscall(446, ruleset, 0), "Landlock restrict self")
    finally:
        os.close(ruleset)


def _restrict_gpu_ioctls(libc, ioctl_number: int) -> None:
    """Stack a narrow ioctl filter; works on Landlock ABI 3/4 as well as 5+.

    NVIDIA RM uses ioctl type 'F'; UVM uses small integer commands plus its
    INITIALIZE/DEINITIALIZE requests. File flags and terminal ioctls stay denied.
    Device opens remain confined by Landlock and the container device cgroup.
    """
    class Filter(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
                    ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint32)]
    class Program(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(Filter))]
    # seccomp_data.nr offset 0; args[1] low word offset 24 (supported LE hosts).
    allow, deny = 0x7fff0000, 0x50000 | errno.EPERM
    rows = [(0x20,0,0,0), (0x15,1,0,ioctl_number), (0x06,0,0,allow),
            (0x20,0,0,24), (0x15,8,0,0x5451),
            (0x15,7,0,0x30000001), (0x15,6,0,0x30000002),
            (0x25,2,0,0xff), (0x25,4,0,0), (0x06,0,0,deny),
            (0x54,0,0,0xff00), (0x15,1,0,0x4600),
            (0x06,0,0,deny), (0x06,0,0,allow)]
    filters = (Filter * len(rows))(*(Filter(*row) for row in rows))
    program = Program(len(rows), filters)
    _check(libc.prctl(22, 2, ctypes.byref(program), 0, 0), "GPU ioctl seccomp filter")


def _restrict_syscalls(library: str, gpu: bool = False) -> None:
    lib = ctypes.CDLL(library, use_errno=True)
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    class Comparison(ctypes.Structure):
        _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_int),
                    ("datum_a", ctypes.c_uint64), ("datum_b", ctypes.c_uint64)]
    lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int,
                                         ctypes.c_uint, ctypes.POINTER(Comparison)]
    context = lib.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not context:
        raise SandboxError("seccomp_init failed")
    def rule(name: str, error: int = errno.EPERM, comparison=None):
        number = lib.seccomp_syscall_resolve_name(name.encode())
        if number == -1:  # syscall absent on this architecture
            return
        result = lib.seccomp_rule_add_array(context, 0x00050000 | error, number,
                                           1 if comparison is not None else 0,
                                           ctypes.byref(comparison) if comparison is not None else None)
        if result < 0:
            raise SandboxError(f"seccomp rule {name}: {os.strerror(-result)}")
    try:
        for name in DENIED_SYSCALLS:
            if gpu and name in {"socket", "bind", "listen", "accept", "accept4", "getsockopt",
                                "setsockopt", "sendmsg", "recvmsg", "shutdown"}:
                continue
            rule(name)
        if gpu:
            # CUDA 12.9 uses a local SEQPACKET listener for its IPC handles.
            # No IP sockets or UNIX stream/datagram clients are enabled, and
            # connect remains denied. This does not enable command networking.
            rule("socket", comparison=Comparison(0, 1, 1, 0))  # != AF_UNIX
            rule("socket", comparison=Comparison(1, 7, 0xf, 1))  # STREAM
            rule("socket", comparison=Comparison(1, 7, 0xf, 2))  # DGRAM
            rule("socket", comparison=Comparison(1, 7, 0xf, 3))  # RAW
            rule("socket", comparison=Comparison(1, 7, 0xf, 4))  # RDM
            # AF_UNIX only implements STREAM, DGRAM and SEQPACKET on Linux.
        # libc falls back to clone after ENOSYS; clone3's pointer arguments
        # cannot be inspected by classic seccomp. Namespace-bearing clone is
        # denied while normal fork/thread creation remains available.
        rule("clone3", errno.ENOSYS)
        for flag in CLONE_NAMESPACE_FLAGS:
            rule("clone", comparison=Comparison(0, 7, flag, flag))  # MASKED_EQ
        # A shared dedicated UID must not alter another project's limits.
        # pid=0 (self) remains available to ordinary language runtimes.
        rule("prlimit64", comparison=Comparison(0, 1, 0, 0))  # NE
        # CPython's fopen path sets FD_CLOEXEC using FIOCLEX. This only closes
        # the descriptor on a later exec; all device-control/FS flag ioctls
        # remain denied. Do not grant FIONCLEX (which clears close-on-exec).
        if gpu:
            _restrict_gpu_ioctls(_libc(), lib.seccomp_syscall_resolve_name(b"ioctl"))
        else:
            rule("ioctl", comparison=Comparison(1, 1, 0x5451, 0))  # request != FIOCLEX
        result = lib.seccomp_load(context)
        if result < 0:
            raise SandboxError(f"seccomp_load: {os.strerror(-result)}")
    finally:
        lib.seccomp_release(context)


def _execute(settings: dict, command: list[str]) -> None:
    # All libraries/metadata are resolved before restrictions. No user Python
    # startup hooks run: sandbox_command invokes this helper using Python -I.
    info = kernel_info()
    seccomp_path = info["seccomp_library"]
    ctypes.CDLL(seccomp_path)  # preload before Landlock restricts dynamic loader
    root = Path(settings["root"])
    if settings["uid"] <= 0 or settings["gid"] <= 0 or root == Path("/"):
        raise SandboxError("Invalid non-root sandbox settings")
    libc = _libc()
    _drop_privileges(libc, settings["uid"], settings["gid"])
    os.chdir(root)
    # Enumerate before Landlock removes /proc access. No hard-coded fd ceiling:
    # an inherited descriptor above a resource-limit snapshot is still closed.
    open_fds = [int(entry) for entry in os.listdir("/proc/self/fd") if int(entry) > 2]
    _restrict_files(libc, settings, info["landlock_abi"])
    # Existing descriptors bypass Landlock path checks. Keep only the parent's
    # designated stdin/stdout/stderr; the parent uses /dev/null and pipes.
    for fd in open_fds:
        with contextlib.suppress(OSError):
            os.close(fd)
    _restrict_syscalls(seccomp_path, bool(settings.get("gpu_devices")))
    env = {key: value for key, value in os.environ.items() if key in SAFE_ENV}
    env.update(TMPDIR=str(root), TMP=str(root), TEMP=str(root), PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    os.execvpe(command[0], command, env)


_PROBE = r'''
import ctypes, errno, json, os, pathlib, socket, subprocess, sys
root, outside, readonly = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3] == "1"
def denied(action):
    try:
        action()
    except OSError as exc:
        return exc.errno in (errno.EACCES, errno.EPERM, errno.ENOSYS)
    return False
checks = {"non_root": os.geteuid() != 0 and os.getegid() != 0,
          "project_read": (root / "input.txt").read_text() == "inside",
          "outside_read_denied": denied(lambda: (outside / "secret.txt").read_text()),
          "outside_write_denied": denied(lambda: (outside / "new.txt").write_text("escape")),
          "symlink_read_denied": denied(lambda: (root / "outside-link" / "secret.txt").read_text()),
          "symlink_write_denied": denied(lambda: (root / "outside-link" / "new.txt").write_text("escape")),
          "inet_denied": denied(lambda: socket.socket(socket.AF_INET)),
          "unix_denied": denied(lambda: socket.socket(socket.AF_UNIX)),
          "setsid_denied": denied(os.setsid),
          "setpgid_denied": denied(lambda: os.setpgid(0, 0)),
          "metadata_denied": denied(lambda: os.chmod(outside / "secret.txt", 0o777)),
          "script_execution": subprocess.run([sys.executable, '-B', str(root / 'probe-script.py')],
              capture_output=True, text=True, check=True).stdout.strip() == 'script-executed'}
if readonly:
    checks["readonly_write_denied"] = denied(lambda: (root / "output.txt").write_text("bad"))
else:
    (root / "output.txt").write_text("inside")
    checks["project_write"] = (root / "output.txt").read_text() == "inside"
print(json.dumps(checks), flush=True)
sys.exit(0 if all(checks.values()) else 3)
'''


async def _run_probe(command: list[str], timeout: float = 8) -> dict:
    process = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        close_fds=True, start_new_session=True)
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
        if process.returncode != 0:
            raise SandboxError("Landlock boundary probe failed: " + stderr.decode(errors="replace")[:800]
                               + stdout.decode(errors="replace")[:800])
        return json.loads(stdout)
    finally:
        # Children cannot escape this group: setsid/setpgid/namespace clone are
        # denied in the kernel, inherited across fork/exec. Kill even if leader
        # already exited, to collect descendants retaining pipe descriptors.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(process.wait(), 2)


_GPU_PROBE = r'''
import ctypes, json, sys
driver = {"available": False, "device_count": 0}
try:
    cuda = ctypes.CDLL("libcuda.so.1")
    code = cuda.cuInit(0)
    if code: raise RuntimeError("cuInit returned " + str(code))
    count = ctypes.c_int()
    code = cuda.cuDeviceGetCount(ctypes.byref(count))
    if code: raise RuntimeError("cuDeviceGetCount returned " + str(code))
    driver.update(available=count.value > 0, device_count=count.value)
except Exception as exc:
    driver["error"] = str(exc)
framework = {"python": sys.executable, "cuda_available": False, "compute_ok": False, "status": "unavailable"}
try:
    import torch
    framework.update(torch_version=torch.__version__, cuda_version=torch.version.cuda,
                     cuda_available=torch.cuda.is_available())
    if framework["cuda_available"]:
        value = torch.arange(256, dtype=torch.float32, device="cuda").sum().item()
        torch.cuda.synchronize()
        framework.update(compute_ok=value == 32640.0, device_name=torch.cuda.get_device_name(0),
                         result=value, status="available" if value == 32640.0 else "unavailable")
    else: framework["error"] = "PyTorch CUDA is unavailable in this Python environment"
except ModuleNotFoundError as exc:
    framework.update(status="not_installed", error=str(exc))
except Exception as exc:
    framework["error"] = str(exc)
print(json.dumps({"driver": driver, "framework": framework}))
'''


async def preflight() -> dict:
    """Real boundary checks; never infer readiness from kernel ABI alone."""
    info = kernel_info()
    with tempfile.TemporaryDirectory(prefix="autoresearch-landlock-", dir="/tmp") as directory:
        base = Path(directory)
        # Stable identity for disposable probes; no per-probe registry growth.
        probe_identity = Path(__file__).resolve().parent
        settings = _configuration(base, True, probe_identity)
        # Only disposable fixtures are made traversable/writable. Outside is
        # deliberately accessible to the execution UID: denial must come from
        # Landlock/seccomp, not Unix directory permissions.
        base.chmod(0o755)
        work, outside = base / "project", base / "outside"
        work.mkdir(mode=0o777)
        outside.mkdir(mode=0o777)
        for folder in (work, outside):
            folder.chmod(0o777)
        (work / "input.txt").write_text("inside")
        (work / "probe-script.py").write_text("print('script-executed')\n")
        (outside / "secret.txt").write_text("outside")
        (work / "input.txt").chmod(0o666)
        (work / "probe-script.py").chmod(0o666)
        (outside / "secret.txt").chmod(0o666)
        if os.geteuid() == 0:
            for fixture in (work / "input.txt", work / "probe-script.py", outside / "secret.txt"):
                os.chown(fixture, settings["uid"], settings["gid"])
        (work / "outside-link").symlink_to(outside, target_is_directory=True)
        python = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else sys.executable
        checks = {}
        for writable, label in ((True, "worker"), (False, "readonly")):
            command = sandbox_command([python, "-I", "-c", _PROBE, str(work), str(outside),
                                       "0" if writable else "1"], work, writable, _identity_root=probe_identity)
            checks[label] = await _run_probe(command)
        if (outside / "new.txt").exists() or (outside / "secret.txt").read_text() != "outside":
            raise SandboxError("Landlock probe modified its outside fixture")
        devices = _gpu_devices()
        gpu_details = {"mode": settings["gpu_mode"],
                       "physical_present": any(re.fullmatch(r"/dev/nvidia\d+", p) for p in devices),
                       "devices": settings["gpu_devices"],
                       "driver": {"available": False, "device_count": 0},
                       "framework": {"status": "not_checked", "cuda_available": False, "compute_ok": False}}
        if settings["gpu_devices"]:
            gpu_python = shutil.which("python3") or python
            try:
                gpu_details.update(await _run_probe(sandbox_command(
                    [gpu_python, "-I", "-c", _GPU_PROBE], work, _identity_root=probe_identity), timeout=30))
            except (SandboxError, asyncio.TimeoutError, OSError, ValueError) as exc:
                gpu_details["driver"]["error"] = str(exc) or "GPU capability probe timed out"
        return {**info, "ready": True, "uid": settings["uid"], "gid": settings["gid"],
                "checks": checks, "gpu": gpu_details["driver"]["available"],
                "gpu_details": gpu_details, "network": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="Query kernel support only")
    parser.add_argument("--preflight", action="store_true", help="Run real filesystem/network boundary checks")
    parser.add_argument("--settings", help=argparse.SUPPRESS)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        if args.preflight:
            print(json.dumps(asyncio.run(preflight()), sort_keys=True))
        elif args.probe:
            print(json.dumps(kernel_info(), sort_keys=True))
        elif args.settings and args.command:
            command = args.command[1:] if args.command[0] == "--" else args.command
            if not command:
                raise SandboxError("Missing payload command")
            _execute(json.loads(args.settings), command)
        else:
            parser.error("Use --probe, --preflight, or an administrator-generated command")
        return 0
    except (SandboxError, OSError, ValueError) as exc:
        print(f"Sandbox blocked: {exc}", file=sys.stderr)
        return 125


if __name__ == "__main__":
    raise SystemExit(main())
