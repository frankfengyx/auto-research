"""Ordinary project files, optional guidance, and history outside the agent cwd."""
from __future__ import annotations

import codecs
from contextlib import contextmanager
from datetime import datetime, timezone
import errno
import hashlib
from io import BytesIO
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import stat
import threading
import uuid

from .store import Store, atomic_text, now


MAX_TEXT_BYTES = 2 * 1024 * 1024
MAX_FILES = 2000
MAX_SCAN_ENTRIES = 12000
SKIP_DIRS = frozenset({"node_modules", "venv", "__pycache__", "dist", "build", "target"})
INTERNAL_ROOTS = frozenset({"logs", "sessions", "checkpoint.json", "project_context.json"})
NATIVE_SKILL_ROOTS = frozenset({".agents", ".codex"})
_PID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_VERSION = re.compile(r"[0-9a-f]{32}\Z")
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _NOFOLLOW
_READ_FLAGS = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | _NOFOLLOW


class WorkspaceConflict(ValueError):
    """The file changed after the version the user edited was read."""


class WorkspaceUploadTooLarge(ValueError):
    """An upload exceeded an explicitly configured operator limit."""


def _mime(path: str) -> str:
    return mimetypes.guess_type(path)[0] or "application/octet-stream"


def _category(path: str) -> str:
    if path.startswith((".agents/skills/", ".codex/skills/")):
        return "skill"
    return {"skills": "skill", "memory": "memory", "references": "reference",
            "artifacts": "artifact"}.get(path.split("/", 1)[0], "file")


def _text(data: bytes, *, partial: bool = False) -> str | None:
    if b"\x00" in data:
        return None
    try:
        return codecs.getincrementaldecoder("utf-8")().decode(data, final=not partial)
    except UnicodeDecodeError:
        return None


def _relative(value: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid workspace path")
    path = PurePosixPath(value)
    parts = value.split("/")
    if path.is_absolute() or any(p in {"", ".", ".."} for p in parts) or len(value) > 2048:
        raise ValueError("Invalid workspace path")
    native_skill = len(parts) > 2 and parts[0] in NATIVE_SKILL_ROOTS and parts[1] == "skills"
    visible_parts = parts[1:] if native_skill else parts
    if parts[0] in INTERNAL_ROOTS or any(p.startswith(".") or p in SKIP_DIRS for p in visible_parts):
        raise ValueError("This path is internal or excluded from the workspace browser")
    return path.as_posix()


def _tracked(path: str) -> bool:
    return path == "RESEARCH.md" or path.startswith(("memory/", "skills/", ".agents/skills/", ".codex/skills/"))


class WorkspaceService:
    def __init__(self, store: Store):
        self.store = store

    def _base(self, pid: str) -> Path:
        if not isinstance(pid, str) or not _PID.fullmatch(pid):
            raise ValueError("Invalid project identifier")
        return self.store.project_dir(pid)

    def _history(self, pid: str) -> Path:
        self._base(pid)
        parent = self.store.root
        for part in ("history", pid):
            parent = parent / part
            if parent.is_symlink():
                raise ValueError("History directory cannot be a symbolic link")
            parent.mkdir(mode=0o700, exist_ok=True)
        return parent

    @contextmanager
    def _locked(self, pid: str):
        history = self._history(pid)
        with _LOCKS_GUARD:
            lock = _LOCKS.setdefault(str(history), threading.RLock())
        with lock:
            fd = os.open(history / "lock", os.O_CREAT | os.O_RDWR | _NOFOLLOW, 0o600)
            try:
                if os.name == "posix":
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX)
                yield history
            finally:
                os.close(fd)

    @contextmanager
    def _parent(self, pid: str, path: str, *, create: bool = False):
        """Anchor every component with dir_fd; a replaced ancestor cannot redirect I/O."""
        self._base(pid)
        opened: list[int] = []
        try:
            fd = os.open(self.store.root, _DIR_FLAGS)
            opened.append(fd)
            for part in ("projects", pid, *PurePosixPath(path).parts[:-1]):
                if create and part not in ("projects", pid):
                    try:
                        os.mkdir(part, mode=0o755, dir_fd=fd)
                    except FileExistsError:
                        pass
                fd = os.open(part, _DIR_FLAGS, dir_fd=fd)
                opened.append(fd)
            yield fd, PurePosixPath(path).name
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise ValueError("Symbolic links and non-directory path components are not allowed") from exc
            raise
        finally:
            for fd in reversed(opened):
                os.close(fd)

    def _read(self, pid: str, path: str) -> dict:
        with self._parent(pid, path) as (parent, name):
            try:
                fd = os.open(name, _READ_FLAGS, dir_fd=parent)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ValueError("Symbolic links are not allowed") from exc
                raise
            with os.fdopen(fd, "rb") as file:
                info = os.fstat(file.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError("Only regular files can be read")
                data = file.read(MAX_TEXT_BYTES + 1) if info.st_size <= MAX_TEXT_BYTES else None
        small = data is not None and len(data) <= MAX_TEXT_BYTES
        mime = _mime(path)
        binary_type = mime == "application/pdf" or mime.startswith(("image/", "audio/", "video/")) and mime != "image/svg+xml"
        body = _text(data) if small and not binary_type else None
        return {"path": path, "text": body if body is not None else "",
                "sha256": hashlib.sha256(data).hexdigest() if small else None,
                "mime_type": _mime(path), "size": len(data) if small else info.st_size,
                "previewable": body is not None, "editable": body is not None}

    def _walk(self, pid: str, *, tracked_only: bool = False) -> tuple[list[dict], bool]:
        files: list[dict] = []
        scanned = 0
        truncated = False

        def visit(fd: int, prefix: str = "") -> None:
            nonlocal scanned, truncated
            with os.scandir(fd) as entries:
                for entry in entries:
                    scanned += 1
                    if scanned > MAX_SCAN_ENTRIES or len(files) >= MAX_FILES:
                        truncated = True
                        break
                    name = entry.name
                    # Traverse only native skill folders, never agent auth/config state.
                    native_root = not prefix and name in NATIVE_SKILL_ROOTS
                    if (name.startswith(".") and not native_root) or name in SKIP_DIRS or any(ord(c) < 32 for c in name) or (not prefix and name in INTERNAL_ROOTS):
                        continue
                    if prefix in NATIVE_SKILL_ROOTS and name != "skills":
                        continue
                    if tracked_only and not prefix and name not in {"memory", "skills", "RESEARCH.md", *NATIVE_SKILL_ROOTS}:
                        continue
                    path = f"{prefix}/{name}" if prefix else name
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if stat.S_ISDIR(info.st_mode):
                            child = os.open(name, _DIR_FLAGS, dir_fd=fd)
                            try:
                                visit(child, path)
                            finally:
                                os.close(child)
                        elif stat.S_ISREG(info.st_mode):
                            if native_root or prefix in NATIVE_SKILL_ROOTS:
                                continue
                            editable = False
                            mime = _mime(path)
                            binary_type = mime == "application/pdf" or mime.startswith(("image/", "audio/", "video/")) and mime != "image/svg+xml"
                            if info.st_size <= MAX_TEXT_BYTES and not binary_type:
                                sample_fd = os.open(name, _READ_FLAGS, dir_fd=fd)
                                with os.fdopen(sample_fd, "rb") as sample:
                                    if stat.S_ISREG(os.fstat(sample.fileno()).st_mode):
                                        editable = _text(sample.read(4096), partial=True) is not None
                            files.append({"path": path, "name": name, "size": info.st_size,
                                          "mime_type": _mime(path),
                                          "mtime": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(),
                                          "category": _category(path), "editable": editable})
                    except (FileNotFoundError, PermissionError, NotADirectoryError):
                        continue
                    except OSError as exc:
                        if exc.errno not in (errno.ELOOP, errno.ENOENT, errno.ENOTDIR):
                            raise
                    if truncated:
                        break

        with self._parent(pid, "placeholder") as (fd, _):
            visit(fd)
        return sorted(files, key=lambda f: f["path"]), truncated

    @staticmethod
    def _index(history: Path) -> dict:
        path = history / "index.json"
        if path.is_symlink():
            raise ValueError("History index cannot be a symbolic link")
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"files": {}}

    @staticmethod
    def _record(history: Path, index: dict, path: str, snapshot: dict | None,
                actor: str, run_id: str | None) -> bool:
        versions = index["files"].setdefault(path, [])
        deleted = snapshot is None
        digest = snapshot["sha256"] if snapshot else None
        if versions and (versions[-1]["sha256"], versions[-1]["deleted"]) == (digest, deleted):
            return False
        if snapshot and not snapshot["editable"]:
            return False
        ident = uuid.uuid4().hex
        if snapshot:
            # UUID filenames are independent of user paths; snapshots are immutable.
            fd = os.open(history / f"{ident}.txt", os.O_CREAT | os.O_EXCL | os.O_WRONLY | _NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as file:
                file.write(snapshot["text"])
        versions.append({"id": ident, "sha256": digest, "size": snapshot["size"] if snapshot else 0,
                         "created_at": now(), "actor": actor, "run_id": run_id, "deleted": deleted})
        return True

    def ensure(self, pid: str) -> None:
        with self._locked(pid) as history:
            marker = history / "initialized.json"
            if marker.exists():
                return
            language = "en" if self.store.get(pid, "project").get("language") == "en" else "zh"
            templates = Path(__file__).with_name("workspace_templates") / language
            for target, source in {"skills/research/SKILL.md": "skill.md", "memory/user.md": "user.md",
                                   "memory/agent.md": "agent.md", "RESEARCH.md": "project.md"}.items():
                body = (templates / source).read_bytes()
                with self._parent(pid, target, create=True) as (fd, name):
                    try:
                        out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644, dir_fd=fd)
                    except FileExistsError:
                        continue
                    with os.fdopen(out, "wb") as file:
                        file.write(body)
            atomic_text(marker, json.dumps({"initialized_at": now(), "template_version": 1}))
            self._capture(pid, history, "initialization", None)

    def list_files(self, pid: str) -> dict:
        self.ensure(pid)
        files, truncated = self._walk(pid)
        return {"files": files, "truncated": truncated}

    def read_file(self, pid: str, path: str) -> dict:
        path = _relative(path)
        self.ensure(pid)
        return self._read(pid, path)

    def create_binary(self, pid: str, path: str, data: bytes) -> None:
        self.create_binary_stream(pid, path, BytesIO(data))

    def create_binary_stream(self, pid: str, path: str, stream, max_bytes: int | None = None) -> dict:
        """Atomically add an upload without following or replacing existing paths."""
        path = _relative(path)
        self.ensure(pid)
        with self._parent(pid, path, create=True) as (parent, name):
            temp = f".upload-{uuid.uuid4().hex}.tmp"
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644, dir_fd=parent)
            size = 0
            digest = hashlib.sha256()
            try:
                with os.fdopen(fd, "wb") as file:
                    while chunk := stream.read(1024 * 1024):
                        size += len(chunk)
                        if max_bytes is not None and size > max_bytes:
                            raise WorkspaceUploadTooLarge(f"File exceeds the configured limit of {max_bytes} bytes")
                        digest.update(chunk)
                        file.write(chunk)
                    file.flush()
                    os.fsync(file.fileno())
                os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            finally:
                os.unlink(temp, dir_fd=parent)
        return {"size": size, "sha256": digest.hexdigest()}

    def open_download(self, pid: str, path: str):
        """Return an anchored regular-file descriptor; later path swaps cannot redirect it."""
        path = _relative(path)
        self.ensure(pid)
        with self._parent(pid, path) as (parent, name):
            try:
                fd = os.open(name, _READ_FLAGS, dir_fd=parent)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ValueError("Symbolic links are not allowed") from exc
                raise
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                os.close(fd)
                raise ValueError("Only regular files can be downloaded")
            return os.fdopen(fd, "rb")

    def write_file(self, pid: str, path: str, text: str, expected_sha256: str | None) -> dict:
        path = _relative(path)
        if not isinstance(text, str) or "\x00" in text:
            raise ValueError("File content must be UTF-8 text without NUL bytes")
        try:
            data = text.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("File content must be valid UTF-8 text") from exc
        if len(data) > MAX_TEXT_BYTES:
            raise ValueError("The editor supports files up to 2 MiB")
        if expected_sha256 is not None and (not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)):
            raise ValueError("Invalid expected SHA-256")
        self.ensure(pid)
        with self._locked(pid) as history:
            try:
                previous = self._read(pid, path)
            except FileNotFoundError:
                previous = None
            if previous and not previous["editable"]:
                raise ValueError("This file cannot be edited as text")
            if (previous["sha256"] if previous else None) != expected_sha256:
                raise WorkspaceConflict("The file changed. Reload it before saving your edits.")
            index = self._index(history)
            if previous:
                self._record(history, index, path, previous, "external", None)
            with self._parent(pid, path, create=True) as (parent, name):
                temp = f".workspace-{uuid.uuid4().hex}.tmp"
                out = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644, dir_fd=parent)
                try:
                    with os.fdopen(out, "wb") as file:
                        if previous is not None:
                            mode = os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode
                            if not stat.S_ISREG(mode):
                                raise ValueError("The target is no longer a regular file")
                            os.fchmod(file.fileno(), stat.S_IMODE(mode))
                        file.write(data)
                        file.flush()
                        os.fsync(file.fileno())
                    try:
                        latest = self._read(pid, path)
                    except FileNotFoundError:
                        latest = None
                    if (latest["sha256"] if latest else None) != expected_sha256:
                        raise WorkspaceConflict("The file changed while saving. Reload it before saving your edits.")
                    if previous is None:
                        try:
                            os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                        except FileExistsError as exc:
                            raise WorkspaceConflict("The file was created while saving. Reload it first.") from exc
                    else:
                        os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
                finally:
                    try:
                        os.unlink(temp, dir_fd=parent)
                    except FileNotFoundError:
                        pass
            result = {"path": path, "text": text, "sha256": hashlib.sha256(data).hexdigest(),
                      "mime_type": _mime(path), "size": len(data), "previewable": True, "editable": True}
            self._record(history, index, path, result, "user", None)
            atomic_text(history / "index.json", json.dumps(index, ensure_ascii=False))
            return result

    def _capture(self, pid: str, history: Path, actor: str, run_id: str | None) -> dict:
        index = self._index(history)
        files, truncated = self._walk(pid, tracked_only=True)
        paths = {f["path"] for f in files}
        if not truncated:
            paths.update(path for path in index["files"] if _tracked(path))
        captured = 0
        skipped = []
        for path in sorted(paths):
            try:
                snapshot = self._read(pid, path)
            except FileNotFoundError:
                snapshot = None
            except (ValueError, PermissionError):
                skipped.append(path)
                continue
            if snapshot and not snapshot["editable"]:
                skipped.append(path)
                continue
            captured += self._record(history, index, path, snapshot, actor, run_id)
        atomic_text(history / "index.json", json.dumps(index, ensure_ascii=False))
        return {"captured": captured, "skipped": skipped, "truncated": truncated}

    def capture(self, pid: str, actor: str, run_id: str | None = None) -> dict:
        if not isinstance(actor, str) or not actor.strip() or len(actor) > 80:
            raise ValueError("Invalid history actor")
        if run_id is not None and (not isinstance(run_id, str) or len(run_id) > 128):
            raise ValueError("Invalid history run identifier")
        self.ensure(pid)
        with self._locked(pid) as history:
            return self._capture(pid, history, actor, run_id)

    def versions(self, pid: str, path: str) -> dict:
        path = _relative(path)
        self.ensure(pid)
        with self._locked(pid) as history:
            versions = self._index(history)["files"].get(path, [])
            return {"path": path, "versions": list(reversed(versions))}

    def read_version(self, pid: str, path: str, versionid: str) -> dict:
        path = _relative(path)
        if not isinstance(versionid, str) or not _VERSION.fullmatch(versionid):
            raise ValueError("Invalid version identifier")
        self.ensure(pid)
        with self._locked(pid) as history:
            version = next((v for v in self._index(history)["files"].get(path, []) if v["id"] == versionid), None)
            if version is None:
                raise FileNotFoundError("File version does not exist")
            text = ""
            if not version["deleted"]:
                fd = os.open(history / f"{versionid}.txt", _READ_FLAGS)
                with os.fdopen(fd, "rb") as file:
                    if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                        raise ValueError("Invalid history snapshot")
                    data = file.read(MAX_TEXT_BYTES + 1)
                if len(data) > MAX_TEXT_BYTES or hashlib.sha256(data).hexdigest() != version["sha256"]:
                    raise ValueError("History snapshot integrity check failed")
                text = data.decode("utf-8")
            return {"path": path, "version": version, "text": text, "sha256": version["sha256"],
                    "mime_type": _mime(path), "size": version["size"], "previewable": True,
                    "editable": False, "deleted": version["deleted"]}

    def context(self, pid: str) -> str:
        self.ensure(pid)
        project = self.store.get(pid, "project")
        files, _ = self._walk(pid, tracked_only=True)
        paths = [file["path"] for file in files]
        if project.get("language") == "en":
            return "\n".join([
                "Project workspace (ordinary editable files)",
                f"Mode: {project.get('mode', 'collaborative')}", f"Current goal: {project.get('goal') or ''}",
                "Optional guidance and memory paths: " + (", ".join(paths) or "none currently present"),
                "The user maintains memory/user.md; treat it as their notes and leave edits to them.",
                "memory/agent.md is available for occasional, durable lessons, useful failure conditions and evidence paths.",
                "These files suggest context and methods; they do not impose stages, reviews, output formats or quality gates.",
                "Uploaded references are in references/. Existing outputs may be in artifacts/ and workspace/.",
                "For continuity after a new agent session, .autoresearch/context.json and .autoresearch/conversation.md contain current context and conversation; checkpoint.json may contain legacy history.",
                "Read the files relevant to the request. Existing records and failed attempts remain available; do not overwrite them just to restart.",
            ])
        return "\n".join([
            "项目工作区（普通可编辑文件）",
            f"模式：{project.get('mode', 'collaborative')}", f"当前目标：{project.get('goal') or ''}",
            "可选指引与记忆路径：" + ("、".join(paths) or "目前没有"),
            "memory/user.md 由用户维护，作为用户笔记读取，修改留给用户。",
            "memory/agent.md 可偶尔记录有长期复用价值的经验、失败条件和证据路径。",
            "这些文件提供背景和方法建议，不设置必经阶段、强制评审、输出格式或质量门槛。",
            "上传资料在 references/；旧产物可能在 artifacts/ 和 workspace/。",
            "新建 agent 会话时，可按需读取 .autoresearch/context.json 与 .autoresearch/conversation.md 接续当前背景和对话；checkpoint.json 可能包含旧历史。",
            "按当前请求读取相关文件。已有资料和失败记录继续保留，不为重新开始而覆盖旧记录。",
        ])
