"""Normal host execution for coding agents whose native terminal cannot launch.

This is not a syscall or filesystem sandbox. Commands use ordinary OS permissions,
networking, IPC and devices. A root Linux service launches them as a persistent
non-root project identity; a desktop service uses its existing user identity.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autoresearch.gpu_identity import gpu_identity


RUNTIME_ENV = {
    'PATH', 'LANG', 'LC_ALL', 'TERM', 'SHELL', 'SYSTEMROOT', 'VIRTUAL_ENV',
    'PYTHONPATH', 'PYTHONUNBUFFERED', 'LD_LIBRARY_PATH', 'DYLD_LIBRARY_PATH',
    'CUDA_VISIBLE_DEVICES', 'CUDA_DEVICE_ORDER', 'NVIDIA_VISIBLE_DEVICES',
    'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS',
    'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
    'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy',
    'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE',
    'PIP_INDEX_URL', 'PIP_EXTRA_INDEX_URL', 'PIP_CERT', 'UV_INDEX_URL',
    'HF_ENDPOINT', 'HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE',
    'HF_HOME', 'HF_HUB_CACHE', 'HF_DATASETS_CACHE', 'HF_ASSETS_CACHE',
    'HF_HUB_DISABLE_TELEMETRY', 'HF_HUB_DISABLE_PROGRESS_BARS', 'TRANSFORMERS_CACHE',
    'TOKENIZERS_PARALLELISM', 'TORCH_HOME', 'TORCH_EXTENSIONS_DIR', 'TORCH_DISTRIBUTED_DEBUG',
    'NUMBA_CACHE_DIR', 'WANDB_MODE', 'WANDB_DIR', 'WANDB_CACHE_DIR', 'WANDB_PROJECT', 'WANDB_ENTITY',
    'CUDA_HOME', 'CUDA_PATH', 'CUDA_MODULE_LOADING', 'NCCL_DEBUG', 'NCCL_SOCKET_IFNAME',
    'GLOO_SOCKET_IFNAME', 'MASTER_ADDR', 'MASTER_PORT', 'WORLD_SIZE', 'RANK', 'LOCAL_RANK',
}


def command_environment(root: Path, overrides: dict | None = None) -> dict:
    # Preserve runtime/proxy configuration, not the service's account tokens.
    # Explicit command environment is applied after privilege drop, never to
    # the privileged Python launcher (e.g. an agent-supplied LD_PRELOAD).
    env = {k: v for k, v in os.environ.items() if k in RUNTIME_ENV}
    env.update(HOME=str(root), TMPDIR=str(root), TMP=str(root), TEMP=str(root),
               XDG_CACHE_HOME=str(root / '.cache'), XDG_CONFIG_HOME=str(root / '.config'),
               XDG_DATA_HOME=str(root / '.local' / 'share'))
    env.setdefault('PATH', '/usr/local/bin:/usr/bin:/bin')
    if overrides:
        env.update({str(k): str(v) for k, v in overrides.items()})
    return env


def command(argv: list[str], root: Path, *, cwd: Path | None = None,
            identity_root: Path | None = None) -> list[str]:
    root = root.resolve(strict=True)
    if not root.is_dir() or root == Path('/'):
        raise ValueError('Execution requires a project directory')
    if not argv or any(not isinstance(s, str) or '\0' in s for s in argv):
        raise ValueError('Command must be a nonempty argument list')
    uid, gid = os.getuid(), os.getgid()
    if os.geteuid() == 0:
        if not sys.platform.startswith('linux'):
            raise ValueError('Run the desktop service as your ordinary user')
        # Ordinary commands can write world-writable mounted volumes. Never
        # import a privileged helper from such a volume on the next command.
        # Check both the lexical interpreter path (a writable venv symlink can
        # be replaced) and its resolved binary. -I -S excludes venv startup/site
        # hooks, but cannot make an untrusted executable safe to run as root.
        for target in (Path(__file__).resolve(), Path(sys.executable).absolute(), Path(sys.executable).resolve()):
            for path in (target, *target.parents):
                info = path.stat()
                if info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o022:
                    raise ValueError('Root-managed execution requires root-owned application code, Python interpreter, '
                                     'and parent directories without group/other writes. Install the running application '
                                     'and its Python environment under /opt on a normal filesystem, '
                                     'or run the service as an ordinary user.')
        uid, gid = gpu_identity(identity_root or root)
    settings = {'uid': uid, 'gid': gid, 'root': str(root), 'cwd': str((cwd or root).resolve())}
    return [sys.executable, '-I', '-S', str(Path(__file__).resolve()), json.dumps(settings), '--', *argv]


def launcher_environment(overrides: dict | None = None) -> dict:
    """Keep explicit command values out of argv and privileged loader variables."""
    environment = {k: v for k, v in os.environ.items() if k in RUNTIME_ENV}
    if overrides:
        environment['AUTORESEARCH_COMMAND_ENV_JSON'] = json.dumps(overrides)
    return environment


def execute(settings: dict, argv: list[str]) -> None:
    if settings['uid'] <= 0 or settings['gid'] <= 0:
        raise ValueError('Research commands must not run as root')
    if os.geteuid() == 0:
        from autoresearch.linux_sandbox import _drop_privileges, _libc
        _drop_privileges(_libc(), settings['uid'], settings['gid'])
    elif (os.getuid(), os.getgid()) != (settings['uid'], settings['gid']):
        raise ValueError('Execution identity does not match the service user')
    overrides = json.loads(os.environ.pop('AUTORESEARCH_COMMAND_ENV_JSON', '{}'))
    environment = command_environment(Path(settings['root']), overrides)
    os.chdir(settings['cwd'])
    os.execvpe(argv[0], argv, environment)


async def preflight() -> dict:
    """Check real ordinary execution without imposing a research procedure."""
    from autoresearch.linux_sandbox import _GPU_PROBE, _gpu_devices
    with tempfile.TemporaryDirectory(prefix='autoresearch-managed-') as temp:
        root = Path(temp)
        if os.geteuid() == 0:
            root.chmod(0o777)  # Disposable probe only; never chmod research data.
        python = shutil.which('python3') or sys.executable
        code = "import json,os,socket; from pathlib import Path; p=Path('probe.txt'); p.write_text('ok'); assert p.read_text()=='ok'; s=socket.socket(); s.close(); print(json.dumps({'uid':os.getuid(),'gid':os.getgid(),'file_io':True,'socket_creation':True}))"
        async def probe(source):
            proc = await asyncio.create_subprocess_exec(*command([python, '-c', source], root,
                identity_root=Path(__file__).resolve().parent),
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, start_new_session=True)
            try:
                out, err = await asyncio.wait_for(proc.communicate(), 30)
                if proc.returncode:
                    raise RuntimeError(err.decode(errors='replace')[-2000:])
                return json.loads(out)
            finally:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
        checks = await probe(code)
        devices = _gpu_devices() if sys.platform.startswith('linux') else []
        details = {'mode': 'host', 'physical_present': bool(devices), 'devices': devices,
                   'driver': {'available': False, 'device_count': 0},
                   'framework': {'status': 'not_checked', 'cuda_available': False, 'compute_ok': False}}
        if devices:
            try:
                details.update(await probe(_GPU_PROBE))
            except (RuntimeError, TimeoutError, ValueError) as exc:
                details['driver']['error'] = str(exc) or 'GPU probe timed out'
        return {'backend': 'managed', 'ready': True, **checks, 'network': True,
                'network_scope': 'OS networking enabled; internet reachability depends on host configuration',
                'filesystem_boundary': 'ordinary OS user permissions; not a project filesystem sandbox',
                'gpu': details['driver']['available'], 'gpu_details': details}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('settings')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    execute(json.loads(args.settings), args.command[1:] if args.command[:1] == ['--'] else args.command)
