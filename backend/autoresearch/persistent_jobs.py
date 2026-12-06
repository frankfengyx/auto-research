"""Platform-owned command supervisors, independent of agent turn lifetimes.

Control files are outside the research workspace. Cancellation is a request to
the live supervisor, never a signal sent to an untrusted/stale persisted PID.
"""
from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time
import uuid

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


TERMINAL = {"completed", "failed", "cancelled", "timed_out", "interrupted"}
OUTPUT_PAGE = 1024 * 1024
_reapers: set[asyncio.Task] = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic(path: Path, value: dict) -> None:
    temporary = path.with_name('.' + path.name + '.' + uuid.uuid4().hex)
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as out:
            json.dump(value, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


def _identity(pid: int) -> str | None:
    """Liveness evidence only. This value is never used to authorize a kill."""
    if sys.platform.startswith('linux'):
        try:
            boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
            if fields[0] == 'Z':
                return None
            return f'{boot}:{fields[19]}'
        except (OSError, ValueError, IndexError):
            return None
    try:
        result = subprocess.run(['/bin/ps', '-p', str(pid), '-o', 'lstart=', '-o', 'stat='],
                                capture_output=True, text=True, timeout=2)
        value = result.stdout.strip()
        if result.returncode or not value or value.split()[-1].startswith('Z'):
            return None
        # ps stat (R/S, foreground flags, etc.) changes during the process
        # lifetime. Only its start timestamp identifies the incarnation.
        return ' '.join(value.split()[:-1])
    except (OSError, subprocess.TimeoutExpired):
        return None


def _project_state(root: Path) -> Path:
    root = root.resolve()
    configured = os.environ.get('AUTORESEARCH_JOB_STATE_DIR')
    base = Path(configured).expanduser().resolve() if configured else (
        root.parent.parent / 'jobs' if root.parent.name == 'projects' else root.parent / '.autoresearch-jobs')
    if base == root or base.is_relative_to(root):
        raise ValueError('Managed job state must be outside the project workspace')
    key = hashlib.sha256(str(root).encode()).hexdigest()
    base.mkdir(mode=0o700, parents=True, exist_ok=True)

    def private_root_directory(path: Path) -> bool:
        # FUSE volumes may acknowledge mode=0700 but expose every directory as
        # 0777. Native project processes must not own supervisor control state.
        info = path.stat()
        if info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o077:
            return False
        for parent in path.parents:
            info = parent.stat()
            if info.st_uid != 0 or (stat.S_IMODE(info.st_mode) & 0o022 and not info.st_mode & stat.S_ISVTX):
                return False
        return True

    if sys.platform.startswith('linux') and os.geteuid() == 0 and not private_root_directory(base):
        if configured:
            raise ValueError('AUTORESEARCH_JOB_STATE_DIR must be root-owned private storage with Unix permissions; '
                             'use /opt/auto-research-jobs for FUSE-backed workspaces')
        base = Path('/opt/auto-research-jobs')
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not private_root_directory(base):
            raise ValueError('Managed jobs require private platform storage; configure AUTORESEARCH_JOB_STATE_DIR')
    directory = base / key
    if directory.is_symlink():
        raise ValueError('Managed job state cannot be a symlink')
    directory.mkdir(mode=0o700, exist_ok=True)
    return directory


class JobStore:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.directory = _project_state(self.root)

    def path(self, job_id: str) -> Path:
        if not isinstance(job_id, str) or not re.fullmatch(r'job_[0-9a-f]{32}', job_id):
            raise ValueError('Invalid job_id')
        directory = self.directory / job_id
        if directory.is_symlink():
            raise ValueError('Managed job directory cannot be a symlink')
        if not directory.is_dir():
            raise ValueError('Unknown job_id for this project; use job_list to inspect existing jobs')
        return directory

    def read(self, job_id: str) -> dict:
        path = self.path(job_id) / 'status.json'
        if path.is_symlink():
            raise ValueError('Managed job status cannot be a symlink')
        value = json.loads(path.read_text())
        if value.get('project_root') != str(self.root) or value.get('job_id') != job_id:
            raise ValueError('Managed job state does not match this project')
        if value['status'] not in TERMINAL:
            # The creator identity also covers a crash during the short launch
            # handoff, before the supervisor had a chance to record itself.
            pid = value.get('supervisor_pid') or value.get('creator_pid')
            expected = value.get('supervisor_identity') if value.get('supervisor_pid') else value.get('creator_identity')
            identity = _identity(pid) if pid else None
            if identity is None or identity != expected:
                # Do not write over a terminal result racing with this read.
                latest = json.loads(path.read_text())
                if latest['status'] in TERMINAL:
                    return latest
                value.update(status='interrupted', error='The command supervisor is no longer present; '
                             'the previous command outcome is unknown. Inspect its logs/files before restarting.')
        return value

    async def start(self, command: str, writable: bool, timeout: float | None) -> str:
        job_id = 'job_' + uuid.uuid4().hex
        directory = self.directory / job_id
        directory.mkdir(mode=0o700)
        value = {'job_id': job_id, 'project_root': str(self.root), 'command': command,
                 'writable': writable, 'timeout_seconds': timeout, 'status': 'starting',
                 'created_at': _now(), 'exit_code': None, 'supervisor_pid': None,
                 'creator_pid': os.getpid(), 'creator_identity': _identity(os.getpid())}
        _atomic(directory / 'status.json', value)
        # Configuration is inherited directly by a platform helper, never saved
        # to state JSON. Provider credentials are removed before payload launch.
        try:
            with (directory / 'supervisor.log').open('ab') as log:
                # Popen deliberately owns no asyncio transport: disposing the
                # MCP event loop must not close a transport and kill this job.
                process = subprocess.Popen([sys.executable, '-I', str(Path(__file__).resolve()),
                    '--supervise', str(directory)], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    close_fds=True, start_new_session=True)
        except OSError as exc:
            value.update(status='failed', error=f'Cannot start command supervisor: {exc}', finished_at=_now())
            _atomic(directory / 'status.json', value)
            raise
        # The supervisor writes its identity before launching the payload. Wait
        # for that handoff, not for command completion, so launch failure is real.
        while True:
            state = json.loads((directory / 'status.json').read_text())
            if state.get('supervisor_pid') or state['status'] in TERMINAL:
                break
            if process.poll() is not None:
                state.update(status='failed', error='Managed command supervisor could not start', finished_at=_now())
                _atomic(directory / 'status.json', state)
                break
            await asyncio.sleep(.02)
        # Reap while the current client exists; the supervisor remains detached
        # and its log descriptors remain valid if this event loop/client exits.
        async def reap():
            while process.poll() is None:
                await asyncio.sleep(.2)
        reaper = asyncio.create_task(reap())
        _reapers.add(reaper)
        reaper.add_done_callback(_reapers.discard)
        return job_id

    async def snapshot(self, job_id: str, wait_seconds: float = 0, offset: int | None = None) -> dict:
        deadline = time.monotonic() + wait_seconds
        while True:
            value = self.read(job_id)
            if value['status'] in TERMINAL or time.monotonic() >= deadline:
                break
            await asyncio.sleep(min(.1, max(0, deadline - time.monotonic())))
        log = self.path(job_id) / 'output.log'
        size = log.stat().st_size if log.exists() else 0
        start = max(0, size - OUTPUT_PAGE) if offset is None else min(offset, size)
        raw = b''
        if size:
            with log.open('rb') as stream:
                stream.seek(start)
                raw = stream.read(OUTPUT_PAGE)
        result = {key: value.get(key) for key in ('job_id', 'status', 'timeout_seconds', 'created_at',
                  'started_at', 'finished_at', 'pid', 'error') if value.get(key) is not None}
        result.update(timeout_seconds=value.get('timeout_seconds'), output=raw.decode(errors='replace'), output_offset=start,
                      next_output_offset=start + len(raw), output_bytes=size,
                      truncated=start > 0 or start + len(raw) < size)
        if value.get('exit_code') is not None:
            result['exitStatus'] = {'exitCode': value['exit_code']}
        return result

    def listing(self) -> dict:
        jobs = []
        for directory in sorted(self.directory.glob('job_*')):
            value = self.read(directory.name)
            jobs.append({key: value.get(key) for key in ('job_id', 'status', 'command', 'created_at',
                         'started_at', 'finished_at', 'pid', 'exit_code', 'error') if value.get(key) is not None})
        return {'status': 'completed', 'jobs': jobs}

    async def cancel(self, job_id: str) -> dict:
        value = self.read(job_id)
        if value['status'] not in TERMINAL:
            _atomic(self.path(job_id) / 'cancel.request', {'requested_at': _now()})
        result = await self.snapshot(job_id, 5)
        if result['status'] not in TERMINAL:
            result['cancellation_requested'] = True
        return result


async def cancel_project_jobs(root: Path) -> list[dict]:
    store = JobStore(root)
    return await asyncio.gather(*(store.cancel(item['job_id']) for item in store.listing()['jobs']
                                 if item['status'] not in TERMINAL or item['status'] == 'interrupted'))


async def _supervise(directory: Path) -> None:
    from autoresearch.runner_mcp import launch
    from autoresearch.acp_transport import stop_process, safe_error

    path = directory / 'status.json'
    value = json.loads(path.read_text())
    value.update(supervisor_pid=os.getpid(), supervisor_identity=_identity(os.getpid()), started_at=_now())
    _atomic(path, value)
    process = None
    pump = None
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopping.set)
    try:
        terminal = await launch(value['command'], Path(value['project_root']), value['writable'])
        process = terminal.process
        # Terminal schedules its bounded UI reader without awaiting it. Replace
        # it immediately with a full durable log sink before yielding again.
        terminal.reader.cancel()
        await asyncio.gather(terminal.reader, return_exceptions=True)
        value.update(status='running', pid=process.pid)
        _atomic(path, value)

        async def persist_output():
            with (directory / 'output.log').open('ab', buffering=0) as out:
                while data := await process.stdout.read(65536):
                    out.write(data)

        pump = asyncio.create_task(persist_output())
        started = time.monotonic()
        outcome = None
        while process.returncode is None or not pump.done():
            if stopping.is_set() or (directory / 'cancel.request').exists():
                outcome = 'cancelled'
                break
            if value['timeout_seconds'] is not None and time.monotonic() - started >= value['timeout_seconds']:
                outcome = 'timed_out'
                break
            if pump.done() and pump.exception():
                raise pump.exception()
            await asyncio.sleep(.05)
        # A normally completed shell is not a stop request. Allow children still
        # writing output to finish, rather than killing them because it exited.
        # Signals are reserved for explicit cancellation/deadlines, and use the
        # live supervisor's owned process, never a PID read from disk.
        if outcome:
            await stop_process(process)
            try:
                await asyncio.wait_for(asyncio.shield(pump), 2)
            except asyncio.TimeoutError:
                # A child that deliberately created another process group can
                # retain output after group cleanup. Report that uncertainty.
                pump.cancel()
                await asyncio.gather(pump, return_exceptions=True)
                outcome = 'interrupted'
                value['error'] = 'Stop could not confirm all command output writers exited; inspect detached processes before restarting.'
        else:
            await pump
        value.update(status=outcome or ('completed' if process.returncode == 0 else 'failed'),
                     exit_code=process.returncode, finished_at=_now())
    except BaseException as exc:
        if process is not None:
            await stop_process(process)
        if pump and not pump.done():
            pump.cancel()
            await asyncio.gather(pump, return_exceptions=True)
        value.update(status='failed', error=safe_error(exc), finished_at=_now())
    finally:
        _atomic(path, value)


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != '--supervise':
        raise SystemExit('Expected a platform-owned command supervisor directory')
    asyncio.run(_supervise(Path(sys.argv[2]).resolve()))
