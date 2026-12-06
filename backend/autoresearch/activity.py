"""Bounded public activity projection. Raw agent logs are never an API response."""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit, urlunsplit

from .store import atomic_text, now


MAX_ITEMS = 64
MAX_BYTES = 60 * 1024  # leave space for API envelope below 64 KiB
READ_BYTES = 512 * 1024
SNAPSHOT_VERSION = 2
TERMINAL = {"completed", "failed", "cancelled", "interrupted"}


def clean(value, root: Path, limit=1000) -> str:
    """Only bounded display text: redact credentials and host-specific paths."""
    if not isinstance(value, str):
        return ""
    text = value[:12000]
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = re.sub(r"(?i)\b(?:bearer|basic)\s+[^\s\"']+", "[credential redacted]", text)
    text = re.sub(r'''(?ix)(["']?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|authorization|password|passwd|secret|token)["']?\s*[=:]\s*)(?:"[^"]*"|'[^']*'|[^\s,;}]+)''', r"\1[redacted]", text)
    text = re.sub(r"(?i)(--(?:api-key|token|password|secret)\s+)(?:\"[^\"]*\"|'[^']*'|\S+)", r"\1[redacted]", text)
    text = re.sub(r"\b(?:sk-|gh[pousr]_|github_pat_)[A-Za-z0-9_-]{8,}", "[credential redacted]", text)
    # URLs lose embedded auth, queries and fragments. Preserve their public
    # destination separately so absolute-path redaction cannot corrupt them.
    urls = []
    def url(match):
        try:
            parts = urlsplit(match.group(0))
            safe = urlunsplit((parts.scheme, parts.hostname or "", parts.path, "", ""))
        except ValueError:
            safe = "[URL]"
        urls.append(safe)
        return f"URLPLACEHOLDER{len(urls)-1}END"
    text = re.sub(r"https?://[^\s<>\"')]+", url, text)
    text = text.replace(str(root.resolve()) + "/", "project/").replace(str(root.resolve()), "project")
    text = re.sub(r"(?<![\w.])(?:[A-Za-z]:[\\/]|/)[^\s\"'`<>;|,)\]}]*", "[external path]", text)
    text = re.sub(r"(?<!\w)~/[^\s\"'`<>;|,)\]}]*", "[external path]", text)
    for index, safe in enumerate(urls):
        text = text.replace(f"URLPLACEHOLDER{index}END", safe)
    return text[:limit] + ("…" if len(text) > limit else "")


def _status(value, complete=False, exit_code=None, failed=False):
    if failed or (isinstance(exit_code, int) and exit_code != 0) or value in {"failed", "error", "declined"}:
        return "failed"
    if value in {"cancelled", "canceled"}:
        return "cancelled"
    if value == "interrupted":
        return "interrupted"
    return "completed" if complete or value in {"completed", "success"} else "running"


def _exit_code(item):
    code = item.get("exitCode")
    if isinstance(code, int) and not isinstance(code, bool):
        return code
    result = item.get("result") or {}
    if not isinstance(result, dict):
        return None
    candidates = [result.get("structuredContent")]
    # Private executor wraps its exit status in one small JSON text block.
    for block in (result.get("content") or [])[:8]:
        if isinstance(block, dict) and block.get("type") == "text":
            text = block.get("text", "")
            if isinstance(text, str) and len(text) < 128 * 1024:
                try:
                    candidates.append(json.loads(text))
                except (ValueError, TypeError):
                    pass
    for candidate in candidates:
        if isinstance(candidate, dict):
            status = candidate.get("exitStatus") or {}
            code = status.get("exitCode") if isinstance(status, dict) else None
            if isinstance(code, int) and not isinstance(code, bool):
                return code
    return None


def _job_result(item):
    result = item.get("result") or {}
    if not isinstance(result, dict):
        return None
    candidates = [result.get("structuredContent")]
    for block in (result.get("content") or [])[:8]:
        if isinstance(block, dict) and block.get("type") == "text" and len(block.get("text", "")) < 128 * 1024:
            try:
                candidates.append(json.loads(block["text"]))
            except (ValueError, TypeError):
                pass
    return next((value for value in candidates if isinstance(value, dict)
                 and isinstance(value.get("job_id"), str) and value.get("status") in
                 {"starting", "running", "completed", "failed", "timed_out", "cancelled", "interrupted"}), None)


def project_event(event: dict, root: Path) -> dict | None:
    """Allowlist protocol fields, not arbitrary payload/diagnostic rendering."""
    typ, method = event.get("type"), event.get("method", "")
    payload = event.get("payload") or {}
    if not isinstance(payload, dict):
        return None
    at = event.get("at") or now()
    if typ in {"assistant_delta", "usage"}:
        return None
    if typ == "retrying" or (typ == "error" and payload.get("willRetry") is True):
        retry = payload.get("retry")
        return {"id": "retry", "kind": "retry", "status": "running", "label": "Reconnecting",
                "detail": f"Retry {retry}" if isinstance(retry, int) else "Retrying model connection", "started_at": at}
    if typ in {"error", "blocked"}:
        return {"id": "run-error", "kind": "stage", "status": "failed", "label": "Execution blocked" if typ == "blocked" else "Execution error",
                "finished_at": at}
    if method == "turn/plan/updated":
        steps = payload.get("plan") or []
        detail = "\n".join(clean(step.get("step", ""), root, 180) for step in steps[:12] if isinstance(step, dict))
        return {"id": "plan", "kind": "plan", "status": "info", "label": "Updated plan", "detail": detail, "started_at": at}
    if method == "session/update":
        update = payload.get("sessionUpdate")
        if update == "plan":
            return {"id": "plan", "kind": "plan", "status": "info", "label": "Updated plan", "started_at": at}
        if update not in {"tool_call", "tool_call_update"} or payload.get("kind") == "think":
            return None
        kind = {"execute": "command", "read": "file", "edit": "file", "delete": "file", "move": "file"}.get(payload.get("kind"), "tool")
        return {"id": str(payload.get("toolCallId") or "acp-tool")[:160], "kind": kind,
                "status": _status(payload.get("status")), "label": clean(payload.get("title") or "Tool call", root, 160),
                "_update_only": update == "tool_call_update",
                "_preserve_kind": payload.get("kind") is None,
                "finished_at" if payload.get("status") in TERMINAL else "started_at": at}
    item = payload.get("item") or {}
    if not isinstance(item, dict) or method not in {"item/started", "item/completed"}:
        return None
    item_type = item.get("type")
    complete = method == "item/completed"
    if item_type == "agentMessage":
        text = item.get("text", "")
        if item.get("phase") != "commentary" or not complete or not isinstance(text, str) or text.lstrip().startswith(("{", "[", "```")):
            return None
        kind, label, detail = "commentary", "Progress update", clean(text, root, 1200)
    elif item_type == "commandExecution":
        kind, label, detail = "command", "Run command", ""
    elif item_type == "fileChange":
        kind, label = "file", "Edit files"
        detail = "\n".join(clean(change.get("path", ""), root, 180) for change in (item.get("changes") or [])[:12] if isinstance(change, dict))
    elif item_type == "webSearch":
        kind, label = "web", "Search web"
        action = item.get("action") or {}
        detail = clean(action.get("query") or action.get("url") or "", root, 400) if isinstance(action, dict) else ""
    elif item_type == "mcpToolCall":
        kind, label, detail = "tool", clean(item.get("tool") or "Tool call", root, 100), ""
        if item.get("server") == "autoresearch" and item.get("tool") in {"execute", "job_status", "job_cancel"}:
            if item.get("tool") != "execute" and not complete:
                return None
            kind, label = "command", "Run command"
    else:
        # Includes reasoning, user messages, final answers, compaction, and
        # unknown future protocol events. Unknown content stays private.
        return None
    code = _exit_code(item)
    result = item.get("result") or {}
    failed = bool(item.get("error")) or (isinstance(result, dict) and result.get("isError") is True)
    activity = {"id": str(item.get("id") or hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()[:24])[:160],
                "kind": kind, "status": "info" if kind == "commentary" else _status(item.get("status"), complete, code, failed),
                "label": label, "finished_at" if complete else "started_at": at}
    if detail:
        activity["detail"] = detail
    if kind == "command":
        arguments = item.get("arguments") or {}
        command = item.get("command") or (arguments.get("command") if isinstance(arguments, dict) else "")
        if isinstance(command, list):
            command = " ".join(str(arg) for arg in command)
        if command:
            activity["command"] = clean(command, root, 1600)
        if isinstance(command, str):
            if re.search(r"\b(?:python3?|python\.exe)\b", command): activity["label"] = "Run Python"
            elif re.match(r"\s*(?:cat|head|tail|sed)\b", command): activity["label"] = "Read file"
            elif re.match(r"\s*(?:rg|grep|find|ls)\b", command): activity["label"] = "Search files"
    if code is not None:
        activity["exit_code"] = code
    job = _job_result(item) if item.get("server") == "autoresearch" else None
    if job:
        if item.get("tool") == "execute":
            activity["_replaces"] = activity["id"]
        activity["id"] = "job:" + job["job_id"][:160]
        activity["status"] = {"timed_out": "failed", "starting": "running"}.get(job["status"], job["status"])
        if activity["status"] == "running":
            activity.pop("finished_at", None)
            activity["started_at"] = at
        if item.get("tool") != "execute":
            activity.pop("command", None)
            activity["_preserve_label"] = True
    return activity


class ActivityProjection:
    def __init__(self, store):
        self.store = store
        self._lock = threading.RLock()
        self._cache = OrderedDict()
        self._live = set()

    def _load(self, pid, rid):
        if rid in self._cache:
            self._cache.move_to_end(rid)
            return self._cache[rid]
        path = self.store.safe_path(pid, f"logs/{rid}-activity.json")
        state = {"items": [], "cursor": 0, "truncated": False, "updated_at": None, "skip_line": False}
        if path.exists() and path.stat().st_size <= 64 * 1024:
            try:
                saved = json.loads(path.read_text())
                if saved.get("version") == SNAPSHOT_VERSION and isinstance(saved.get("items"), list):
                    state.update(saved)
            except (ValueError, OSError):
                pass
        self._cache[rid] = state
        while len(self._cache) > 64:
            old, _ = self._cache.popitem(last=False)
            self._live.discard(old)
        return state

    def _apply(self, state, item):
        items = state["items"]
        update_only = item.pop("_update_only", False)
        preserve_kind = item.pop("_preserve_kind", False)
        preserve_label = item.pop("_preserve_label", False)
        replaces = item.pop("_replaces", None)
        if replaces:
            for previous in items:
                if previous["id"] == replaces:
                    previous["id"] = item["id"]

        # ACP updates can omit kind, including updates for hidden think tools.
        # An update must refer to a previously admitted public tool start.
        if update_only and not any(previous["id"] == item["id"] for previous in items):
            return
        for index, previous in enumerate(items):
            if previous["id"] == item["id"]:
                if preserve_kind:
                    item["kind"] = previous["kind"]
                if preserve_label:
                    item["label"] = previous["label"]
                if update_only and item.get("label") == "Tool call":
                    item["label"] = previous["label"]
                item = {**previous, **item}
                if item["status"] == "running":
                    item.pop("finished_at", None)
                if previous.get("started_at"):
                    item["started_at"] = previous["started_at"]
                items[index] = item
                break
        else:
            items.append(item)
        # Any later concrete activity confirms the connection has recovered.
        if item["kind"] in {"tool", "command", "file", "web", "commentary", "plan"}:
            for previous in items:
                if previous["kind"] == "retry" and previous["status"] == "running":
                    previous.update(status="completed", finished_at=item.get("started_at") or item.get("finished_at"))
        state["updated_at"] = item.get("finished_at") or item.get("started_at") or now()
        while len(items) > MAX_ITEMS - 1 or len(json.dumps(state, ensure_ascii=False).encode()) > MAX_BYTES:
            items.pop(0)
            state["truncated"] = True

    def _save(self, pid, rid, state):
        atomic_text(self.store.safe_path(pid, f"logs/{rid}-activity.json"), json.dumps({**state, "version": SNAPSHOT_VERSION}, ensure_ascii=False))

    def publish(self, pid, rid, event, offset):
        # A token delta never even opens the snapshot or performs a DB update.
        if event.get("type") in {"assistant_delta", "usage"}:
            return
        root = self.store.root / "projects" / pid
        item = project_event(event, root)
        if item is None:
            return
        with self._lock:
            state = self._load(pid, rid)
            self._live.add(rid)
            self._apply(state, item)
            state["cursor"] = offset
            self._save(pid, rid, state)

    def _history(self, pid, rid, state, terminal=False):
        path = self.store.safe_path(pid, f"logs/{rid}.jsonl")
        if not path.exists():
            return False, False
        size = path.stat().st_size
        if state["cursor"] > size:
            state.update(cursor=0, items=[], skip_line=False, truncated=True)
        if state["cursor"] >= size:
            return True, False
        with path.open("rb") as stream:
            stream.seek(state["cursor"])
            block = stream.read(READ_BYTES)
        consumed = 0
        if state.get("skip_line"):
            newline = block.find(b"\n")
            if newline < 0:
                state["cursor"] += len(block)
                self._save(pid, rid, state)
                return True, state["cursor"] < size
            consumed = newline + 1
            state["skip_line"] = False
        end = block.rfind(b"\n") + 1
        for line in block[consumed:end].splitlines():
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    continue
                item = project_event(event, self.store.root / "projects" / pid)
                if item:
                    self._apply(state, item)
            except (ValueError, TypeError, AttributeError):
                state["truncated"] = True
        if end:
            state["cursor"] += end
        elif len(block) == READ_BYTES:
            state.update(cursor=state["cursor"] + len(block), skip_line=True, truncated=True)
        if terminal and state["cursor"] < size and len(block) < READ_BYTES:
            # A stopped/recovered run may end in a partial JSON line. It can
            # never complete, so stop polling and report the omitted tail.
            state.update(cursor=size, skip_line=False, truncated=True)
        self._save(pid, rid, state)
        return True, state["cursor"] < size

    def get(self, pid, rid):
        # The endpoint calls this entire operation in a worker thread.
        self.store.get(pid, "project")
        run = self.store.get(rid, "run")
        if run["project_id"] != pid:
            raise KeyError(rid)
        with self._lock:
            state = self._load(pid, rid)
            if rid in self._live:
                source, pending = "live", False
            else:
                found, pending = self._history(pid, rid, state, run.get("status") in TERMINAL)
                source = "history" if found or state["items"] else "empty"
            items = deepcopy(state["items"])
            status = run.get("status", "interrupted")
            # Model turn completion is not scientific or platform validation.
            # Only the canonical run record controls the stage's terminal state.
            if status in TERMINAL:
                for item in items:
                    if item["status"] == "running" and not re.fullmatch(r"job:job_[0-9a-f]{32}", item["id"]):
                        item["status"] = ("completed" if item["kind"] == "retry" and status == "completed" else
                                          "cancelled" if status == "cancelled" else "interrupted")
                        item["finished_at"] = run.get("finished_at")
            if source != "empty":
                items.insert(0, {"id": "run-stage", "kind": "stage", "status": status if status in TERMINAL else "running",
                    "label": "Research stage", "started_at": run.get("created_at"), "finished_at": run.get("finished_at")})
            for item in items:
                # Platform job IDs are public handles with their own lifecycle.
                # Keep those recognizable without exposing arbitrary native IDs.
                if not re.fullmatch(r"job:job_[0-9a-f]{32}", item["id"]):
                    item["id"] = rid + ":" + hashlib.sha256(item["id"].encode()).hexdigest()[:20]
            return {"run_id": rid, "items": items, "updated_at": run.get("finished_at") or state["updated_at"],
                    "source": source, "truncated": bool(state["truncated"]), "catching_up": pending}


def current_job_activity(view: dict, root: Path) -> dict:
    """Overlay current managed-job state without rewriting historical events."""
    from .persistent_jobs import JobStore

    result = deepcopy(view)
    entries = [item for item in result["items"] if re.fullmatch(r"job:job_[0-9a-f]{32}", item["id"])]
    if not entries:
        return result
    registry = None
    failure = None
    try:
        registry = JobStore(root)
    except Exception as exc:
        failure = exc
    for item in entries:
        try:
            if failure is not None:
                raise failure
            state = registry.read(item["id"][4:])
            status = state.get("status")
            if status not in {"starting", "running", "completed", "failed", "cancelled", "timed_out", "interrupted"}:
                raise ValueError("Unknown managed job state")
            item["status"] = {"starting": "running", "timed_out": "failed"}.get(status, status)
            item["status_source"] = "managed_job_registry"
            item.pop("exit_code", None)
            if item["status"] in {"running", "interrupted"}:
                item.pop("finished_at", None)
            else:
                if state.get("finished_at"):
                    item["finished_at"] = state["finished_at"]
                if type(state.get("exit_code")) is int:
                    item["exit_code"] = state["exit_code"]
            if state.get("error"):
                item["detail"] = clean(str(state["error"]), root, 1000)
            elif status == "interrupted":
                item["detail"] = "The command supervisor is no longer present; the job outcome is unknown."
        except Exception as exc:
            item["status"] = "interrupted"
            item["status_source"] = "managed_job_registry"
            item.pop("finished_at", None)
            item.pop("exit_code", None)
            reason = clean(str(exc) or type(exc).__name__, root, 500)
            item["detail"] = "Managed job status could not be confirmed; inspect existing logs/files before restarting. " + reason
    while len(result["items"]) > 1 and len(json.dumps(result, ensure_ascii=False).encode()) > MAX_BYTES:
        result["items"].pop(1)  # Keep the run heading and latest visible activity.
        result["truncated"] = True
    return result
