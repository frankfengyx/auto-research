from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .i18n import translate
from .runtime import default_runtime


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


class Store:
    """SQLite is canonical; checkpoint files are derived, human-readable views."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / "research.sqlite3"
        with self.connect() as conn:
            conn.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS records (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT NOT NULL UNIQUE,
                    kind TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS project_kind ON records(project_id,kind,seq);
            """)

    def connect(self):
        conn = sqlite3.connect(self.db, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def put(self, kind: str, obj: dict) -> dict:
        project_id = obj["id"] if kind == "project" else obj["project_id"]
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO records(id,kind,project_id,body) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET body=excluded.body",
                (obj["id"], kind, project_id, json.dumps(obj, ensure_ascii=False)),
            )
        return obj

    def get(self, ident: str, kind: str | None = None) -> dict:
        with self.connect() as conn:
            row = conn.execute("SELECT kind,body FROM records WHERE id=?", (ident,)).fetchone()
        if row is None or (kind and row["kind"] != kind):
            raise KeyError(ident)
        obj = json.loads(row["body"])
        if row["kind"] == "project":
            obj.setdefault("language", "zh")
            obj.setdefault("runtime", default_runtime())
            obj.setdefault("batch_runtime", None)
        elif row["kind"] == "run":
            obj.setdefault("requested_runtime", None)
            obj.setdefault("resolved_runtime", None)
        return obj

    def update(self, ident: str, **changes) -> dict:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT body FROM records WHERE id=?", (ident,)).fetchone()
            if row is None:
                raise KeyError(ident)
            obj = json.loads(row["body"])
            obj.update(changes)
            conn.execute("UPDATE records SET body=? WHERE id=?", (json.dumps(obj, ensure_ascii=False), ident))
        return obj

    def list(self, kind: str, project_id: str | None = None) -> list[dict]:
        sql = "SELECT body FROM records WHERE kind=?"
        args = [kind]
        if project_id:
            sql += " AND project_id=?"
            args.append(project_id)
        with self.connect() as conn:
            rows = conn.execute(sql + " ORDER BY seq", args).fetchall()
        objects = [json.loads(row["body"]) for row in rows]
        if kind == "project":
            for obj in objects:
                obj.setdefault("language", "zh")
                obj.setdefault("runtime", default_runtime())
                obj.setdefault("batch_runtime", None)
        elif kind == "run":
            for obj in objects:
                obj.setdefault("requested_runtime", None)
                obj.setdefault("resolved_runtime", None)
        return objects

    def text(self, project_id: str, source: str, **values) -> str:
        return translate(self.get(project_id, "project")["language"], source, **values)

    def project_dir(self, project_id: str) -> Path:
        self.get(project_id, "project")
        path = self.root / "projects" / project_id
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("项目目录不能是符号链接")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def safe_path(self, project_id: str, relative: str) -> Path:
        base = self.project_dir(project_id).resolve()
        path = base / relative
        # Reject every symlink component, including links pointing back inside.
        if path.is_absolute() and not path.is_relative_to(base):
            raise ValueError("文件路径超出项目范围")
        cursor = base
        for part in Path(relative).parts:
            if part in ("..", "/"):
                raise ValueError("无效文件路径")
            cursor /= part
            if cursor.is_symlink():
                raise ValueError("不允许读取符号链接产物")
        if not path.resolve().is_relative_to(base):
            raise ValueError("文件路径超出项目范围")
        return path

    def message(self, project_id: str, role: str, content: str, **extra) -> dict:
        return self.put("message", {"id": uid("msg"), "project_id": project_id, "role": role,
                                    "content": content, "created_at": now(), **extra})

    def event(self, project_id: str, kind: str, message: str, **extra) -> dict:
        return self.put("event", {"id": uid("evt"), "project_id": project_id, "type": kind,
                                  "message": message, "created_at": now(), **extra})

    def checkpoint(self, project_id: str) -> dict:
        p = self.get(project_id, "project")
        checkpoint = {
            "project_id": project_id, "goal": p["goal"], "plan_version": p["plan_version"],
            "stage": p["current_stage"], "status": p["status"], "mode": p["mode"], "language": p["language"],
            "runtime": p["runtime"], "batch_runtime": p.get("batch_runtime"),
            "batch_requested_runtime": p.get("batch_requested_runtime"),
            "pipeline": p.get("pipeline", {}), "budget_used_steps": p["budget_used_steps"],
            "max_minutes": p.get("max_minutes"), "sessions": p.get("sessions", {}),
            "workspace_version": p.get("workspace_version"),
            "run_seconds": p.get("run_seconds", 0), "updated_at": now(),
            "recent_runs": self.list("run", project_id)[-12:],
            "decisions": self.list("decision", project_id),
            "artifacts": self.list("artifact", project_id)[-20:],
            "pending_messages": [m["id"] for m in self.list("message", project_id) if m.get("delivery_status") == "queued"],
        }
        atomic_text(self.safe_path(project_id, "checkpoint.json"), json.dumps(checkpoint, ensure_ascii=False, indent=2))
        return checkpoint

    def migrate_projects(self) -> None:
        for p in self.list("project"):
            if p.get("workspace_version") == 1:
                continue
            # Retain the old controller state as history, never execute it again.
            self.update(p["id"], workspace_version=1, sessions={}, max_minutes=None,
                        legacy_limits={"max_steps": p.get("max_steps"), "max_minutes": p.get("max_minutes")},
                        status="idle" if p.get("status") == "waiting_decision" else p.get("status", "idle"))

    def recover(self) -> None:
        for p in self.list("project"):
            running = [r for r in self.list("run", p["id"]) if r["status"] == "running"]
            for r in running:
                self.update(r["id"], status="interrupted", finished_at=now(),
                            error=self.text(p["id"], "服务重启，原运行是否完成尚未确认；不会自动重跑。"))
            for m in self.list("message", p["id"]):
                if m.get("delivery_status") == "processing":
                    self.update(m["id"], delivery_status="interrupted")
            if p["status"] == "running" or running:
                self.update(p["id"], status="interrupted", pause_requested=True)
                self.message(p["id"], "assistant", self.text(p["id"], "服务已恢复。原任务标记为中断，未自动重跑；继续时会先核对历史产物。"), agent_role="lead")
                self.event(p["id"], "recovery", self.text(p["id"], "发现中断任务，等待用户继续"))
                self.checkpoint(p["id"])

    def resolve_decision(self, project_id: str, decision_id: str, option_id: str) -> tuple[dict, bool]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("SELECT id,body FROM records WHERE id IN (?,?)", (project_id, decision_id)).fetchall()
            objs = {r["id"]: json.loads(r["body"]) for r in rows}
            if project_id not in objs or decision_id not in objs:
                raise KeyError(decision_id)
            p, d = objs[project_id], objs[decision_id]
            if d.get("project_id") != project_id:
                raise KeyError(decision_id)
            if d["status"] == "resolved" and d.get("selected_option_id") == option_id:
                return d, False
            if d["status"] != "pending" or d["plan_version"] != p["plan_version"]:
                raise ValueError("此决定已处理或已过期，请使用当前计划的决定")
            if option_id not in {o["id"] for o in d["options"]}:
                raise ValueError("无效选项")
            d.update(status="resolved", selected_option_id=option_id, resolved_at=now())
            conn.execute("UPDATE records SET body=? WHERE id=?", (json.dumps(d, ensure_ascii=False), decision_id))
        return d, True
