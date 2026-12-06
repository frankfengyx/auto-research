"""Root-managed, stable per-project identities for the GPU executor.

The registry is outside research workspaces and must support Unix ownership and
private mode bits. It allocates numeric identities, not operating-system users.
"""
from __future__ import annotations

import contextlib
import fcntl
import grp
import json
import os
from pathlib import Path
import pwd
import stat
import uuid


FIRST_ID = 10_000
LAST_ID = 60_000


class IdentityError(RuntimeError):
    pass


def _mapped_id_ranges() -> list[tuple[int, int]]:
    ranges = []
    for path in ('/proc/self/uid_map', '/proc/self/gid_map'):
        try:
            entries = [tuple(map(int, line.split())) for line in Path(path).read_text().splitlines()]
        except (OSError, ValueError) as exc:
            raise IdentityError('Cannot inspect UID/GID namespace mappings for GPU execution') from exc
        if not entries or any(len(item) != 3 or min(item) < 0 or item[2] == 0 for item in entries):
            raise IdentityError('Invalid UID/GID namespace mapping for GPU execution')
        ranges.append([(inside, inside + length) for inside, _outside, length in entries])
    return [(max(a, c), min(b, d)) for a, b in ranges[0] for c, d in ranges[1] if max(a, c) < min(b, d)]


def _system_ids() -> set[int]:
    return {entry.pw_uid for entry in pwd.getpwall()} | {entry.gr_gid for entry in grp.getgrall()}


def _process_ids() -> set[int]:
    identities: set[int] = set()
    for entry in Path('/proc').iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            text = (entry / 'status').read_text()
        except FileNotFoundError:  # Process exited during the snapshot.
            continue
        except PermissionError as exc:
            raise IdentityError('Cannot inspect process identities for safe GPU UID allocation') from exc
        for line in text.splitlines():
            if line.startswith(('Uid:', 'Gid:')):
                identities.update(int(value) for value in line.split()[1:])
    return identities


def _check_private(fd: int, *, directory: bool = False) -> None:
    info = os.fstat(fd)
    correct_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    expected_mode = 0o700 if directory else 0o600
    if (not correct_type or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != expected_mode
            or (not directory and info.st_nlink != 1)):
        raise IdentityError('GPU identity registry must be root-owned with directory mode 0700 and file mode 0600')


def _read_registry(directory_fd: int) -> dict[str, dict[str, int]]:
    try:
        fd = os.open('identities.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory_fd)
    except FileNotFoundError:
        return {}
    try:
        _check_private(fd)
        with os.fdopen(fd, 'r', closefd=False) as stream:
            document = json.load(stream)
    except (ValueError, TypeError) as exc:
        raise IdentityError('GPU identity registry is invalid; preserve and repair it before running') from exc
    finally:
        os.close(fd)
    if not isinstance(document, dict) or document.get('version') != 1 or not isinstance(document.get('projects'), dict):
        raise IdentityError('Unsupported GPU identity registry format')
    projects = document['projects']
    used = set()
    for root, identity in projects.items():
        if not isinstance(root, str) or not root.startswith('/') or root == '/' or not isinstance(identity, dict):
            raise IdentityError('GPU identity registry contains an invalid project')
        uid, gid = identity.get('uid'), identity.get('gid')
        if (type(uid) is not int or type(gid) is not int or uid != gid
                or not FIRST_ID <= uid <= LAST_ID or uid in used):
            raise IdentityError('GPU identity registry contains a conflicting or invalid identity')
        used.add(uid)
    return projects


def _write_registry(directory_fd: int, projects: dict) -> None:
    temporary = f'.identities-{uuid.uuid4().hex}.tmp'
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600, dir_fd=directory_fd)
    try:
        _check_private(fd)
        with os.fdopen(fd, 'w', closefd=False) as stream:
            json.dump({'version': 1, 'projects': projects}, stream, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(fd)
        os.replace(temporary, 'identities.json', src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        os.fsync(directory_fd)
    finally:
        os.close(fd)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=directory_fd)


def _gpu_identity(root: Path) -> tuple[int, int]:
    """Allocate once, then reuse; never fall back to a shared/root identity."""
    if os.geteuid() != 0:
        raise IdentityError('GPU per-project identity allocation requires a root-managed launcher; payloads remain non-root')
    root = Path(root).resolve(strict=True)
    if not root.is_dir() or root == Path('/'):
        raise IdentityError('GPU identity requires a project directory, never /')
    registry = Path(os.environ.get('AUTORESEARCH_SANDBOX_IDENTITY_DIR', '/run/autoresearch-identities'))
    if not registry.is_absolute():
        raise IdentityError('GPU identity registry directory must be an absolute path')
    # Do not chmod/chown an existing directory: refuse unsafe/FUSE storage.
    registry.mkdir(mode=0o700, parents=False, exist_ok=True)
    directory_fd = os.open(registry, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        _check_private(directory_fd, directory=True)
        # Separate exclusive creation from reopening: concurrent O_CREAT +
        # O_NOFOLLOW opens can spuriously return ENOENT on macOS/APFS.
        try:
            lock_fd = os.open('registry.lock', os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                              0o600, dir_fd=directory_fd)
        except FileExistsError:
            lock_fd = os.open('registry.lock', os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory_fd)
        try:
            _check_private(lock_fd)
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            projects = _read_registry(directory_fd)
            system = _system_ids()
            mapped = _mapped_id_ranges()
            def usable(value):
                return any(start <= value < end for start, end in mapped)
            if any(not usable(identity['uid']) for identity in projects.values()):
                raise IdentityError('A saved GPU project identity is outside this host UID/GID namespace mapping')
            if any(identity['uid'] in system for identity in projects.values()):
                raise IdentityError('A reserved GPU project identity now conflicts with an operating-system account')
            key = str(root)
            if key in projects:
                return projects[key]['uid'], projects[key]['gid']
            used = system | _process_ids() | {identity['uid'] for identity in projects.values()}
            identity = next((value for value in range(FIRST_ID, LAST_ID + 1) if value not in used and usable(value)), None)
            if identity is None:
                raise IdentityError('No unused identity is available within the GPU UID/GID range and host namespace mapping')
            projects[key] = {'uid': identity, 'gid': identity}
            _write_registry(directory_fd, projects)
            return identity, identity
        finally:
            os.close(lock_fd)
    except OSError as exc:
        raise IdentityError(f'GPU identity registry access failed: {exc.strerror}') from exc
    finally:
        os.close(directory_fd)


def gpu_identity(root: Path) -> tuple[int, int]:
    try:
        return _gpu_identity(root)
    except OSError as exc:
        raise IdentityError(f'GPU identity registry access failed: {exc.strerror}') from exc
