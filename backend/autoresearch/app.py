from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .store import Store, atomic_text, now, uid
from .workflow import Engine
from .i18n import DEMO_PLAN_ZH, Language, request_language, translate
from .runtime import RuntimeConfig, RuntimeManager


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    goal: str = Field(default="", max_length=12000)
    mode: str = "collaborative"
    max_steps: int = Field(default=8, ge=1, le=30)
    max_minutes: int = Field(default=20, ge=1, le=120)
    language: Language = "zh"
    runtime: RuntimeConfig = Field(default_factory=RuntimeConfig)


class MessageInput(BaseModel):
    content: str = Field(min_length=1, max_length=16000)
    language: Language | None = None


class DemoInput(BaseModel):
    language: Language = "zh"


class DecisionInput(BaseModel):
    option_id: str


class ControlInput(BaseModel):
    action: str


def create_app(data_dir: Path | None = None, runner=None) -> FastAPI:
    runtimes = RuntimeManager(runner)
    root = data_dir or Path(os.environ.get("AUTORESEARCH_DATA_DIR", str(Path(__file__).resolve().parents[2] / "data")))
    store = Store(Path(root))
    engine = Engine(store, runner, runtimes=runtimes)

    @asynccontextmanager
    async def lifespan(app):
        engine.stopping = False
        store.recover()
        yield
        await engine.shutdown()

    app = FastAPI(title="Auto Research", version="0.2.0", lifespan=lifespan)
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

    def checked_path(pid: str, relative: str) -> Path:
        try:
            path = store.safe_path(pid, relative)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if not path.is_file():
            raise HTTPException(404, "文件不存在")
        return path

    def make_project(payload: ProjectInput, is_demo=False) -> dict:
        if payload.mode not in ("collaborative", "autonomous"):
            raise HTTPException(422, "mode须为collaborative或autonomous")
        if not payload.name.strip():
            raise HTTPException(422, "项目名称不能为空")
        p = store.put("project", {"id": uid("proj"), "name": payload.name.strip(), "goal": payload.goal,
            "mode": payload.mode, "language": payload.language, "status": "idle", "current_stage": "intake", "created_at": now(),
            "runtime": payload.runtime.model_dump(), "batch_runtime": None,
            "batch_requested_runtime": None, "batch_runtime_resolved": False,
            "plan_version": 1, "max_steps": payload.max_steps, "max_minutes": payload.max_minutes,
            "budget_used_steps": 0, "run_seconds": 0, "pause_requested": False, "pending_message": None,
            "total_run_count": 0, "total_run_seconds": 0, "round_number": 0,
            "pipeline": {}, "is_demo": is_demo})
        store.project_dir(p["id"])
        store.message(p["id"], "assistant", store.text(p["id"], "这个项目已创建。上传资料并描述你想研究的问题；我会先区分问答、方案探索与实验请求。")
            + store.text(p["id"], "你选择了有界自主推进：在本项目调用与时间上限内，可自主选择方向并进入实验。" if payload.mode == "autonomous" else "关键节点协作模式会等待你选择方向，并在扩大实验前确认。"), agent_role="lead")
        store.checkpoint(p["id"])
        return p

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": "0.2.0"}

    @app.get("/api/status")
    async def status():
        try:
            codex = await runtimes.catalog("codex")
        except Exception as exc:
            codex = {"available": False, "error": str(exc)}
        return {"codex": codex, "version": "0.2.0", "limits": {"project_concurrency": 1,
                "global_concurrency": 2, "max_run_seconds": 600, "upload_mb": 20,
                "external_background_jobs": False, "local_only": True}}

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

    @app.get("/api/projects/{pid}")
    async def detail(pid: str):
        return {"project": project(pid), **{plural: store.list(kind, pid) for kind, plural in [
            ("message", "messages"), ("artifact", "artifacts"), ("decision", "decisions"),
            ("run", "runs"), ("reference", "references"), ("event", "events")]}}

    @app.get("/api/projects/{pid}/runs/{rid}/activity")
    async def run_activity(pid: str, rid: str):
        try:
            return await asyncio.to_thread(engine.activity.get, pid, rid)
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
        elif len(content) < 100 and re.search(r"进展|状态|到哪|完成了吗|还要多久|做得怎么样|现在怎么样|跑完|\b(status|progress)\b|how is it going|are (?:we|you) done", content, re.I) and not re.search(r"改|换|停止|取消|新方向|执行|\b(change|switch|stop|cancel|execute|run|start)\b", content, re.I):
            store.message(pid, "assistant", store.text(pid, "当前状态：{status}；阶段：{stage}；已使用 {used}/{maximum} 次agent调用。详细运行与证据可在左侧查看。", status=p["status"], stage=p["current_stage"], used=p["budget_used_steps"], maximum=p["max_steps"]), agent_role="lead")
        else:
            engine.begin_message(pid, content)
        return msg

    @app.post("/api/projects/{pid}/references", status_code=201)
    async def references(pid: str, files: list[UploadFile] = File(...)):
        p = project(pid)
        if engine.active(pid):
            raise HTTPException(409, "当前步骤运行中，先暂停并等待步骤结束后再添加资料，避免修改正在读取的输入")
        if len(files) > 20:
            raise HTTPException(413, "每次最多上传20个文件")
        pending = []
        for file in files:
            filename = Path((file.filename or "reference.txt").replace("\\", "/")).name
            if filename in ("", ".", "..") or len(filename) > 200 or any(ord(c) < 32 for c in filename):
                raise HTTPException(422, "文件名无效")
            data = await file.read(20 * 1024 * 1024 + 1)
            await file.close()
            if len(data) > 20 * 1024 * 1024:
                raise HTTPException(413, "单文件最大20MB")
            pending.append((filename, data, file.content_type))
        # Upload reads yield to the event loop: recheck before mutating project inputs.
        if engine.active(pid):
            raise HTTPException(409, "上传期间项目已开始运行，请在当前步骤结束后重试")
        p = project(pid)
        refs = []
        for original, data, mime in pending:
            ident = uid("ref")
            filename = f"{ident}-{original}"
            rel = "references/" + filename
            path = store.safe_path(pid, rel)
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
            ref = store.put("reference", {"id": ident, "project_id": pid, "name": original,
                "filename": filename, "path": rel, "size": len(data), "mime_type": mime or mimetypes.guess_type(original)[0],
                "sha256": hashlib.sha256(data).hexdigest(), "source": "user_upload", "version": 1,
                "created_at": now(), "is_demo": p["is_demo"]})
            refs.append(ref)
        if refs:
            engine.invalidate_decisions(pid)
            store.update(pid, plan_version=p["plan_version"] + 1, pipeline={"next_stage": None}, status="idle")
            store.message(pid, "assistant", store.text(pid, "已保存{count}份原始资料。资料内容仅作研究证据；请在聊天中说明如何使用。原计划中的待答决定已过期。", count=len(refs)), agent_role="lead")
            store.checkpoint(pid)
        return refs

    @app.get("/api/projects/{pid}/references/{rid}")
    async def reference_preview(pid: str, rid: str, request: Request):
        ref = owned(pid, rid, "reference")
        path = checked_path(pid, ref["path"])
        mime = mimetypes.guess_type(ref["name"])[0] or ref.get("mime_type") or "application/octet-stream"
        previewable = mime.startswith("text/") or mime in ("application/json", "application/xml", "application/javascript") or Path(ref["name"]).suffix.lower() in (".md", ".py", ".yaml", ".yml", ".toml", ".log", ".ipynb")
        if previewable and path.stat().st_size > 2 * 1024 * 1024:
            return {"text": translate(request_language(request.headers.get("accept-language")), "文件超过2MB，请下载查看完整内容。"), "content_type": mime, "reference": ref, "previewable": False}
        return {"text": path.read_text(encoding="utf-8", errors="replace") if previewable else "",
                "content_type": mime, "reference": ref, "previewable": previewable}

    @app.get("/api/projects/{pid}/references/{rid}/raw")
    async def reference_raw(pid: str, rid: str):
        ref = owned(pid, rid, "reference")
        return FileResponse(checked_path(pid, ref["path"]), filename=ref["name"], headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/projects/{pid}/artifacts/{aid}")
    async def artifact(pid: str, aid: str):
        art = owned(pid, aid, "artifact")
        path = checked_path(pid, art["path"])
        if path.stat().st_size > 10 * 1024 * 1024:
            raise HTTPException(413, "文件过大，请下载查看")
        text = path.read_bytes().decode("utf-8", errors="replace")
        return {"text": text, "content_type": art["mime_type"], "artifact": art}

    @app.get("/api/projects/{pid}/artifacts/{aid}/raw")
    async def artifact_raw(pid: str, aid: str):
        art = owned(pid, aid, "artifact")
        return FileResponse(checked_path(pid, art["path"]), filename=art["filename"],
                            media_type=art["mime_type"], headers={"X-Content-Type-Options": "nosniff"})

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
        pipeline = p.get("pipeline", {})
        choice = payload.option_id
        store.message(pid, "user", store.text(pid, "选择：{label}", label=next(o["label"] for o in decision["options"] if o["id"] == choice)), decision_id=did)
        if p["is_demo"]:
            store.message(pid, "assistant", store.text(pid, "演示选择已保存。这不会执行实验或调用Codex。"), agent_role="lead")
            store.update(pid, status="idle")
        elif choice == "defer":
            store.update(pid, status="paused", pause_requested=True)
        else:
            if decision["type"] == "direction":
                pipeline["selected_idea"] = next(i for i in pipeline["lead"]["ideas"] if i["id"] == choice)
                pipeline["next_stage"] = "pilot"
            elif choice == "full":
                pipeline.update(next_stage="full", full_authorized=True)
            else:
                pipeline["next_stage"] = "report"
            store.update(pid, pipeline=pipeline)
            engine.start(pid)
        store.checkpoint(pid)
        return decision

    @app.post("/api/projects/{pid}/control")
    async def control(pid: str, payload: ControlInput):
        p = project(pid)
        if payload.action == "pause":
            store.update(pid, pause_requested=True, status="running" if engine.active(pid) else "paused")
            store.message(pid, "assistant", store.text(pid, "已暂停后续调度。当前步骤会继续到本轮结束。" if engine.active(pid) else "已暂停；资料与检查点已保存。"), agent_role="lead")
        elif payload.action == "cancel":
            if engine.active(pid):
                store.update(pid, pause_requested=True)
                store.message(pid, "assistant", store.text(pid, "正在请求中断当前agent，等待运行器确认退出。已有产物保留。"), agent_role="lead")
                engine.cancel(pid)
            else:
                store.update(pid, status="cancelled", pause_requested=True)
            engine.invalidate_decisions(pid)
        elif payload.action == "resume":
            if engine.active(pid):
                raise HTTPException(409, "当前步骤尚未退出，不能重复启动")
            if p["is_demo"]:
                store.update(pid, status="idle", pause_requested=False)
                store.message(pid, "assistant", store.text(pid, "演示项目已恢复显示，不会执行任务。"), agent_role="lead")
            elif any(d["status"] == "pending" for d in store.list("decision", pid)) and not p.get("pending_message"):
                store.update(pid, status="waiting_decision", pause_requested=False)
            else:
                pipeline = p.get("pipeline", {})
                if p.get("pending_message") or p["status"] in ("interrupted", "failed", "cancelled"):
                    # Always re-plan after ambiguous execution. Never replay the prior command automatically.
                    user_message = p.get("pending_message") or store.text(pid, "用户要求继续。请先核对已有产物和中断任务，不重复执行无法确认状态的实验；若需要重试须说明理由并形成新的可检查计划。")
                    pipeline = {"next_stage": "lead", "user_message": user_message, "recovery": True}
                    if p.get("pending_message"):
                        engine.reset_round_budget(pid)
                    engine.invalidate_decisions(pid)
                    store.update(pid, plan_version=p["plan_version"] + 1, pending_message=None)
                elif not pipeline.get("next_stage") or pipeline.get("next_stage", "").startswith("await_"):
                    pipeline = {"next_stage": "lead", "user_message": store.text(pid, "用户希望继续，请结合历史进展提出下一步。")}
                store.update(pid, pipeline=pipeline)
                engine.start(pid)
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
