from __future__ import annotations

import asyncio
import json
import mimetypes
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .store import Store, atomic_text, now, uid
from .workflow import Engine
from .workspace import WorkspaceConflict, WorkspaceUploadTooLarge
from .i18n import DEMO_PLAN_ZH, Language, request_language, translate
from .runtime import RuntimeConfig, RuntimeManager
from .limits import optional_positive_int, validate_message_length
from .activity import current_job_activity


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    goal: str = ""
    mode: str = "autonomous"
    max_minutes: int | None = Field(default=None, ge=1)
    language: Language = "zh"
    runtime: RuntimeConfig = Field(default_factory=RuntimeConfig)

    _goal_length = field_validator("goal")(validate_message_length)


class SettingsInput(BaseModel):
    mode: str
    max_minutes: int | None = Field(default=None, ge=1)


class FileInput(BaseModel):
    path: str = Field(min_length=1, max_length=2000)
    text: str = Field(max_length=2 * 1024 * 1024)
    expected_sha256: str | None = None


class MessageInput(BaseModel):
    content: str = Field(min_length=1)
    language: Language | None = None

    _content_length = field_validator("content")(validate_message_length)


class DemoInput(BaseModel):
    language: Language = "zh"


class DecisionInput(BaseModel):
    option_id: str


class ControlInput(BaseModel):
    action: str


class InteractionResponseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    response: dict


def create_app(data_dir: Path | None = None, runner=None) -> FastAPI:
    runtimes = RuntimeManager(runner)
    root = data_dir or Path(os.environ.get("AUTORESEARCH_DATA_DIR", str(Path(__file__).resolve().parents[2] / "data")))
    store = Store(Path(root))
    engine = Engine(store, runner, runtimes=runtimes)

    @asynccontextmanager
    async def lifespan(app):
        engine.stopping = False
        store.migrate_projects()
        store.recover()
        engine.interactions.recover()
        yield
        await engine.shutdown()

    app = FastAPI(title="Auto Research", version="0.4.0", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"])
    app.state.store = store
    app.state.engine = engine
    app.state.runtimes = runtimes

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        detail = exc.detail
        if isinstance(detail, str):
            detail = translate(request_language(request.headers.get("accept-language")), detail)
        return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=exc.headers)

    def project(pid: str) -> dict:
        try:
            return store.get(pid, "project")
        except KeyError:
            raise HTTPException(404, "项目不存在")

    def owned(pid: str, ident: str, kind: str) -> dict:
        project(pid)
        try:
            obj = store.get(ident, kind)
        except KeyError:
            raise HTTPException(404, "记录不存在")
        if obj["project_id"] != pid:
            raise HTTPException(404, "记录不存在")
        return obj

    def make_project(payload: ProjectInput, is_demo=False) -> dict:
        if payload.mode not in ("collaborative", "autonomous"):
            raise HTTPException(422, "mode须为collaborative或autonomous")
        if not payload.name.strip():
            raise HTTPException(422, "项目名称不能为空")
        p = store.put("project", {"id": uid("proj"), "name": payload.name.strip(), "goal": payload.goal,
            "mode": payload.mode, "language": payload.language, "status": "idle", "current_stage": "research", "created_at": now(),
            "runtime": payload.runtime.model_dump(), "batch_runtime": None,
            "batch_requested_runtime": None, "batch_runtime_resolved": False,
            "plan_version": 1, "max_minutes": payload.max_minutes, "workspace_version": 1, "sessions": {},
            "budget_used_steps": 0, "run_seconds": 0, "pause_requested": False, "pending_message": None,
            "total_run_count": 0, "total_run_seconds": 0, "round_number": 0,
            "pipeline": {}, "is_demo": is_demo})
        engine.files.ensure(p["id"])
        store.message(p["id"], "assistant", engine.text(p["id"],
            "项目已创建。可以添加资料并告诉我你的目标；研究指导和两份经验笔记都可以随时编辑。",
            "Project created. Add references and describe your goal. The research skill and both memory files are editable."), agent_role="system")
        store.checkpoint(p["id"])
        return p

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": "0.4.0"}

    @app.get("/api/status")
    async def status():
        try:
            codex = await runtimes.catalog("codex")
        except Exception as exc:
            codex = {"available": False, "error": str(exc)}
        return {"codex": codex, "version": "0.4.0", "limits": {"project_concurrency": 1,
                "global_concurrency": engine.max_concurrent_runs, "max_run_seconds": None,
                "upload_mb": optional_positive_int("AUTORESEARCH_MAX_UPLOAD_MB"),
                "upload_files": optional_positive_int("AUTORESEARCH_MAX_UPLOAD_FILES"),
                "message_chars": optional_positive_int("AUTORESEARCH_MAX_MESSAGE_CHARS"),
                "local_only": True},
                "capabilities": {
                    "managed_background_jobs": {"supported": True, "scope": "platform_execution_mcp",
                        "survive_turn_end": True, "survive_service_restart": True,
                        "automatic_resume_after_host_restart": False},
                    "native_background_jobs": {"scope": "native_project_session",
                        "survive_turn_end": True, "survive_service_restart": False},
                    "external_job_scheduler": False}}

    @app.get("/api/runtimes")
    async def runtime_catalog(refresh: bool = False):
        return {"runtimes": await runtimes.catalogs(refresh=refresh)}

    @app.get("/api/projects")
    async def projects():
        return store.list("project")

    @app.post("/api/projects", status_code=201)
    async def create_project(payload: ProjectInput):
        return make_project(payload)

    @app.patch("/api/projects/{pid}/runtime")
    async def project_runtime(pid: str, payload: RuntimeConfig):
        project(pid)
        updated = store.update(pid, runtime=payload.model_dump())
        store.checkpoint(pid)
        return updated

    @app.patch("/api/projects/{pid}/settings")
    async def settings(pid: str, payload: SettingsInput):
        project(pid)
        if payload.mode not in ("collaborative", "autonomous"):
            raise HTTPException(422, "mode须为collaborative或autonomous")
        updated = store.update(pid, mode=payload.mode, max_minutes=payload.max_minutes)
        store.checkpoint(pid)
        return updated

    async def file_call(pid, method, *args):
        project(pid)
        try:
            await asyncio.to_thread(engine.files.ensure, pid)
            return await asyncio.to_thread(method, pid, *args)
        except WorkspaceConflict as exc:
            raise HTTPException(409, str(exc))
        except WorkspaceUploadTooLarge as exc:
            raise HTTPException(413, str(exc))
        except FileNotFoundError:
            raise HTTPException(404, "文件不存在")
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.get("/api/projects/{pid}/files")
    async def files(pid: str):
        return await file_call(pid, engine.files.list_files)

    @app.get("/api/projects/{pid}/file")
    async def file(pid: str, path: str):
        return await file_call(pid, engine.files.read_file, path)

    @app.put("/api/projects/{pid}/file")
    async def write_file(pid: str, payload: FileInput):
        result = await file_call(pid, engine.files.write_file, payload.path, payload.text, payload.expected_sha256)
        store.event(pid, "file_edited", payload.path, path=payload.path)
        return result

    @app.get("/api/projects/{pid}/file/versions")
    async def versions(pid: str, path: str):
        return await file_call(pid, engine.files.versions, path)

    @app.get("/api/projects/{pid}/file/version")
    async def version(pid: str, path: str, id: str):
        return await file_call(pid, engine.files.read_version, path, id)

    async def download(pid: str, path: str, filename: str | None = None):
        stream = await file_call(pid, engine.files.open_download, path)
        mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
        inline = mime in {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp"}
        async def chunks():
            try:
                while block := await asyncio.to_thread(stream.read, 64 * 1024):
                    yield block
            finally:
                stream.close()
        disposition = "inline" if inline else "attachment"
        return StreamingResponse(chunks(), media_type=mime, headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(filename or Path(path).name)}"})

    @app.get("/api/projects/{pid}/file/raw")
    async def raw_file(pid: str, path: str):
        return await download(pid, path)

    @app.get("/api/projects/{pid}")
    async def detail(pid: str):
        return {"project": project(pid), **{plural: store.list(kind, pid) for kind, plural in [
            ("message", "messages"), ("artifact", "artifacts"), ("decision", "decisions"),
            ("run", "runs"), ("reference", "references"), ("event", "events"),
            ("interaction", "interactions")]}}

    @app.post("/api/projects/{pid}/interactions/{iid}/response")
    async def interaction_response(pid: str, iid: str, payload: InteractionResponseInput):
        owned(pid, iid, "interaction")
        try:
            result = engine.interactions.respond(pid, iid, payload.response)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        store.checkpoint(pid)
        return result

    @app.get("/api/projects/{pid}/runs/{rid}/activity")
    async def run_activity(pid: str, rid: str):
        try:
            view = await asyncio.to_thread(engine.activity.get, pid, rid)
            return await asyncio.to_thread(current_job_activity, view, store.project_dir(pid))
        except KeyError:
            raise HTTPException(404, "记录不存在")
        except ValueError:
            raise HTTPException(400, "无效文件路径")

    @app.post("/api/projects/{pid}/messages", status_code=201)
    async def message(pid: str, payload: MessageInput):
        p = project(pid)
        content = payload.content.strip()
        if not content:
            raise HTTPException(422, "消息不能为空")
        if payload.language is not None:
            p = store.update(pid, language=payload.language)
            store.checkpoint(pid)
        msg = store.message(pid, "user", content)
        if p["is_demo"]:
            store.message(pid, "assistant", store.text(pid, "这是演示项目，消息已保存在本地，但不会调用Codex或执行实验。请创建真实项目来运行研究。"), agent_role="lead")
        else:
            engine.begin_message(pid, content, msg["id"])
        return store.get(msg["id"], "message")

    @app.post("/api/projects/{pid}/references", status_code=201)
    async def references(pid: str, files: list[UploadFile] = File(...)):
        p = project(pid)
        max_files = optional_positive_int("AUTORESEARCH_MAX_UPLOAD_FILES")
        max_mb = optional_positive_int("AUTORESEARCH_MAX_UPLOAD_MB")
        max_bytes = max_mb * 1024 * 1024 if max_mb else None
        refs = []
        try:
            if max_files is not None and len(files) > max_files:
                raise HTTPException(413, f"Upload exceeds the configured limit of {max_files} files")
            pending = []
            for file in files:
                original = Path((file.filename or "reference.txt").replace("\\", "/")).name
                if original in ("", ".", "..") or len(original) > 200 or any(ord(c) < 32 for c in original):
                    raise HTTPException(422, "文件名无效")
                # The multipart parser has already spooled the upload to disk.
                # Validate its measured size without loading all files into RAM.
                if max_bytes is not None and file.size is not None and file.size > max_bytes:
                    raise HTTPException(413, f"File exceeds the configured limit of {max_mb} MiB")
                pending.append((original, file))
            for original, file in pending:
                ident = uid("ref")
                filename = f"{ident}-{original}"
                rel = "references/" + filename
                await file.seek(0)
                write = asyncio.create_task(file_call(pid, engine.files.create_binary_stream, rel, file.file, max_bytes))
                try:
                    measured = await asyncio.shield(write)
                except asyncio.CancelledError:
                    # Let the disk copy finish before closing its spooled source.
                    await write
                    raise
                ref = store.put("reference", {"id": ident, "project_id": pid, "name": original,
                    "filename": filename, "path": rel, **measured,
                    "mime_type": file.content_type or mimetypes.guess_type(original)[0],
                    "source": "user_upload", "version": 1,
                    "created_at": now(), "is_demo": p["is_demo"]})
                refs.append(ref)
        finally:
            for file in files:
                await file.close()
        if refs:
            store.message(pid, "assistant", engine.text(pid,
                f"已保存 {len(refs)} 份资料。可以在对话里说明如何使用。",
                f"Saved {len(refs)} reference files. Describe how you want to use them in chat."), agent_role="system")
            store.checkpoint(pid)
        return refs

    @app.get("/api/projects/{pid}/references/{rid}")
    async def reference_preview(pid: str, rid: str, request: Request):
        ref = owned(pid, rid, "reference")
        file = await file_call(pid, engine.files.read_file, ref["path"])
        return {"text": file["text"], "content_type": file["mime_type"], "reference": ref,
                "previewable": file["previewable"]}

    @app.get("/api/projects/{pid}/references/{rid}/raw")
    async def reference_raw(pid: str, rid: str):
        ref = owned(pid, rid, "reference")
        return await download(pid, ref["path"], ref["name"])

    @app.get("/api/projects/{pid}/artifacts/{aid}")
    async def artifact(pid: str, aid: str):
        art = owned(pid, aid, "artifact")
        file = await file_call(pid, engine.files.read_file, art["path"])
        if not file["previewable"]:
            raise HTTPException(413, "文件过大，请下载查看")
        return {"text": file["text"], "content_type": art["mime_type"], "artifact": art}

    @app.get("/api/projects/{pid}/artifacts/{aid}/raw")
    async def artifact_raw(pid: str, aid: str):
        art = owned(pid, aid, "artifact")
        return await download(pid, art["path"], art["filename"])

    @app.post("/api/projects/{pid}/decisions/{did}")
    async def resolve(pid: str, did: str, payload: DecisionInput):
        p = project(pid)
        previous = owned(pid, did, "decision")
        if previous["status"] == "resolved" and previous.get("selected_option_id") == payload.option_id:
            return previous
        if engine.active(pid):
            raise HTTPException(409, "项目已有运行中的任务")
        try:
            decision, changed = store.resolve_decision(pid, did, payload.option_id)
        except KeyError:
            raise HTTPException(404, "决定不存在")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        if not changed:
            return decision
        label = next(o["label"] for o in decision["options"] if o["id"] == payload.option_id)
        content = store.text(pid, "选择：{label}", label=label)
        msg = store.message(pid, "user", content, decision_id=did)
        if p["is_demo"]:
            store.message(pid, "assistant", store.text(pid, "演示选择已保存。这不会执行实验或调用Codex。"), agent_role="system")
            store.update(pid, status="idle")
        else:
            engine.begin_message(pid, content, msg["id"])
        store.checkpoint(pid)
        return decision

    @app.post("/api/projects/{pid}/control")
    async def control(pid: str, payload: ControlInput):
        p = project(pid)
        if payload.action in ("pause", "cancel"):
            try:
                await engine.cancel(pid, "paused" if payload.action == "pause" else "cancelled")
            except Exception as exc:
                raise HTTPException(503, str(exc)) from exc
            store.message(pid, "assistant", engine.text(pid,
                "已停止该项目的 agent 与平台管理的实验进程，已有文件与对话保留。外部集群等独立服务上的作业需另行核对。",
                "Stopped this project's agent and managed experiment processes. Files and conversation are preserved; jobs on independent services such as external clusters need a separate status check."), agent_role="system")
        elif payload.action == "resume":
            if engine.active(pid):
                raise HTTPException(409, "当前步骤尚未退出，不能重复启动")
            if p["is_demo"]:
                store.update(pid, status="idle", pause_requested=False)
            else:
                engine.resume(pid)
        else:
            raise HTTPException(422, "action须为pause、resume或cancel")
        store.checkpoint(pid)
        return project(pid)

    @app.post("/api/demo", status_code=201)
    async def demo(payload: DemoInput | None = None):
        language = payload.language if payload else "zh"
        p = make_project(ProjectInput(language=language,
            name=translate(language, "演示 · 上下文读取研究"),
            goal=translate(language, "比较依赖感知上下文读取与固定截断。这是虚构示例，没有运行实验。")), is_demo=True)
        pid = p["id"]
        run = store.put("run", {"id": uid("run"), "project_id": pid, "role": "lead", "stage": "ideas", "status": "completed",
            "summary": store.text(pid, "演示：已准备候选与计划（未调用模型）"), "created_at": now(), "finished_at": now(),
            "requested_runtime": None, "resolved_runtime": None,
            "thread_id": None, "plan_version": 1, "language": language, "is_demo": True, "source_ids": [], "error": None})
        engine.add_artifact(pid, run, "演示：候选方案比较", store.text(pid, DEMO_PLAN_ZH), kind="plan", is_demo=True, validation_status="demo_only")
        store.message(pid, "assistant", store.text(pid, "这是可检查的演示：左侧按阶段找产物，右侧查看内容，中央继续讨论。候选与复核均为预置示例，未读取你的资料、未调用Codex、未执行实验。"), agent_role="lead")
        store.update(pid, current_stage="ideas", pipeline={"next_stage": "await_direction"})
        engine.decision(pid, "direction", "演示：选择最小验证方向", "点击仅演示持久化决策，不会执行研究。", [
            {"id": "dependency", "label": "依赖感知读取", "description": "比较跨文件任务的读取量与解决率", "recommended": True},
            {"id": "incremental", "label": "失败后增量读取", "description": "在固定预算内逐步补充文件", "recommended": False}])
        store.checkpoint(pid)
        return project(pid)

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app


app = create_app()
