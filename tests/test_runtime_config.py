"""Runtime selection tests; fixture runners never call a model."""
import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from autoresearch.app import create_app
from autoresearch.runtime import RuntimeConfig, RuntimeManager, default_runtime
from autoresearch.runner import CodexRunner
from test_workflow import FixtureRunner, wait_detail


class ConfiguredFixture(FixtureRunner):
    def __init__(self, runtime, ledger, action="answer", blocked=False):
        super().__init__(action=action)
        self.runtime = deepcopy(runtime)
        self.ledger = ledger
        self.blocked = blocked

    async def status(self):
        return {"installed": True, "available": True, "ready": True, "version": "fixture",
                "default_model": "configured-a", "default_provider": "fixture-provider", "default_effort": "low",
                "providers": ["fixture-provider"],
                "models": [{"id": model, "name": model, "provider": "fixture-provider",
                            "efforts": ["low", "high"], "default_effort": "low"}
                           for model in ("configured-a", "recommended-b")],
                "capabilities": {"effort": True, "model_listing": True}}

    async def run(self, **kwargs):
        context = json.loads((kwargs["cwd"] / ".autoresearch/context.json").read_text())
        self.ledger.append({"runtime": deepcopy(self.runtime), "role": kwargs["role"], "project": context["project"]})
        if self.blocked:
            await kwargs["cancel_event"].wait()
            raise asyncio.CancelledError()
        await kwargs["on_event"]({"type": "started", "payload": {"resolved_runtime": deepcopy(self.runtime)}})
        return await super().run(**kwargs)


def fixture_app(tmp_path, action="answer", blocked_first=False):
    app = create_app(tmp_path)
    ledger = []
    def build(config):
        return ConfiguredFixture(config, ledger, action=action,
                                 blocked=blocked_first and config["model"] == "configured-a")
    app.state.runtimes.factories = {agent: build for agent in RuntimeManager.NAMES}
    return app, ledger


def create(client, name="test", runtime=None):
    payload = {"name": name}
    if runtime is not None:
        payload["runtime"] = runtime
    r = client.post("/api/projects", json=payload)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def config(model=None, agent="codex", effort=None):
    return {"agent": agent, "model": model, "provider": None, "effort": effort}


def test_catalog_preferences_and_uninstalled_selection_do_not_run(tmp_path):
    app, ledger = fixture_app(tmp_path)
    with TestClient(app) as client:
        catalog = client.get("/api/runtimes").json()["runtimes"]
        assert [item["id"] for item in catalog] == ["codex", "qwen", "kimi", "workbuddy"]
        assert all(item["default_model"] == "configured-a" for item in catalog)
        pid = create(client)
        before = client.get(f"/api/projects/{pid}").json()
        response = client.patch(f"/api/projects/{pid}/runtime", json=config("uninstalled-model", "workbuddy"))
        assert response.status_code == 200
        after = client.get(f"/api/projects/{pid}").json()
        assert after["project"]["runtime"]["agent"] == "workbuddy"
        assert after["messages"] == before["messages"]
        assert after["runs"] == [] and after["project"]["batch_runtime"] is None
        assert after["project"]["plan_version"] == before["project"]["plan_version"]
        assert ledger == []
        assert client.patch(f"/api/projects/{pid}/runtime", json={"agent": "unknown"}).status_code == 422
        assert client.patch(f"/api/projects/{pid}/runtime", json={"agent": "codex", "model": "x\ncmd"}).status_code == 422


def test_runtime_changes_apply_next_turn_and_each_agent_keeps_own_session(tmp_path):
    app, ledger = fixture_app(tmp_path)
    with TestClient(app) as client:
        pid = create(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "First turn"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        first_thread = detail["runs"][0]["thread_id"]
        assert detail["runs"][0]["resolved_runtime"]["model"] == "configured-a"
        client.patch(f"/api/projects/{pid}/runtime", json=config("recommended-b", "qwen", "high"))
        client.post(f"/api/projects/{pid}/messages", json={"content": "Switch agent"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert ledger[-1]["runtime"]["agent"] == "qwen"
        assert detail["runs"][-1]["resolved_runtime"]["effort"] == "high"
        assert set(detail["project"]["sessions"]) == {"codex", "qwen"}
        client.patch(f"/api/projects/{pid}/runtime", json=config("configured-a"))
    app2, ledger2 = fixture_app(tmp_path)
    with TestClient(app2) as client:
        assert not ledger2
        client.post(f"/api/projects/{pid}/messages", json={"content": "Back to Codex"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert detail["runs"][-1]["thread_id"] == first_thread
        assert len(detail["runs"]) == 3


def test_queued_task_keeps_snapshot_and_projects_do_not_leak(tmp_path):
    app, ledger = fixture_app(tmp_path, blocked_first=True)
    app.state.engine.slots = asyncio.Semaphore(1)
    with TestClient(app) as client:
        first = create(client, "blocking", config("configured-a"))
        second = create(client, "queued", config("recommended-b", "qwen"))
        client.post(f"/api/projects/{first}/messages", json={"content": "Explain A"})
        wait_detail(client, first, lambda d: bool(ledger))
        client.post(f"/api/projects/{second}/messages", json={"content": "Explain B"})
        queued = wait_detail(client, second, lambda d: bool(d["runs"]))
        assert queued["runs"][0]["requested_runtime"]["model"] == "recommended-b"
        assert queued["runs"][0]["resolved_runtime"] is None
        client.patch(f"/api/projects/{second}/runtime", json=config("configured-a", "kimi"))
        client.post(f"/api/projects/{first}/control", json={"action": "cancel"})
        done = wait_detail(client, second, lambda d: d["project"]["status"] == "idle")
        assert done["runs"][0]["resolved_runtime"]["agent"] == "qwen"
        assert done["runs"][0]["resolved_runtime"]["model"] == "recommended-b"
        assert ledger[-1]["runtime"]["agent"] == "qwen"
        assert done["project"]["runtime"]["agent"] == "kimi"


def test_explicit_model_provider_and_effort_reach_native_runtime(tmp_path):
    app, ledger = fixture_app(tmp_path)
    with TestClient(app) as client:
        runtime = {"agent": "codex", "model": "new-model-not-in-catalog", "provider": "custom-provider", "effort": "ultra"}
        pid = create(client, runtime=runtime)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explain"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert ledger[0]["runtime"] == runtime
        assert detail["runs"][0]["resolved_runtime"] == runtime


def test_native_validation_failure_and_unready_are_explicit(tmp_path):
    app, ledger = fixture_app(tmp_path)
    class UnreadyFixture(ConfiguredFixture):
        async def status(self):
            return {"installed": True, "ready": False, "error": "Sign in first"}
    class NativeRejectingFixture(ConfiguredFixture):
        async def run(self, **kwargs):
            raise RuntimeError("Native runtime rejected unsupported model")
    app.state.runtimes.factories["kimi"] = lambda runtime: UnreadyFixture(runtime, ledger)
    app.state.runtimes.factories["codex"] = lambda runtime: NativeRejectingFixture(runtime, ledger)
    with TestClient(app) as client:
        pid = create(client, runtime=config("missing"))
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explain"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "failed")
        assert detail["runs"][0]["error"] == "Native runtime rejected unsupported model"
        assert detail["runs"][0]["resolved_runtime"] is None
        pid = create(client, runtime=config(agent="kimi"))
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explain"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "failed")
        assert detail["runs"][0]["error"] == "Sign in first"
        assert ledger == []


def test_legacy_fake_injection_has_no_false_actual_model(tmp_path):
    runner = FixtureRunner(action="answer")
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create(client, runtime=config("chosen"))
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explain"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert detail["runs"][0]["requested_runtime"]["model"] == "chosen"
        assert detail["runs"][0]["resolved_runtime"] is None
        assert len(runner.calls) == 1


def test_codex_catalog_uses_config_not_recommended_and_does_no_model_work(monkeypatch):
    methods = []
    class Server:
        def __init__(self, *args): pass
        async def start(self): pass
        async def close(self): pass
        async def request(self, method, params):
            methods.append(method)
            if method == "account/read": return {"account": {"type": "chatgpt"}}
            if method == "config/read": return {"config": {"model": "configured-a", "model_provider": "custom", "model_reasoning_effort": "high", "model_providers": {"custom": {"secret": "do-not-return"}}}}
            if method == "model/list": return {"data": [{"id": "configured-a", "displayName": "A", "supportedReasoningEfforts": [{"reasoningEffort": "high"}], "defaultReasoningEffort": "low", "isDefault": False}, {"id": "recommended-b", "displayName": "B", "isDefault": True}]}
            raise AssertionError(method)
    class Version:
        returncode = 0
        async def communicate(self): return b"fixture-version", b""
    async def spawn(*args, **kwargs): return Version()
    monkeypatch.setattr("autoresearch.runner._AppServer", Server)
    monkeypatch.setattr("autoresearch.runner.asyncio.create_subprocess_exec", spawn)
    monkeypatch.delenv("AUTORESEARCH_MODEL", raising=False)
    monkeypatch.delenv("AUTORESEARCH_REASONING_EFFORT", raising=False)
    status = asyncio.run(CodexRunner(binary="fixture", runtime=default_runtime()).status())
    assert status["default_model"] == "configured-a"
    assert status["default_effort"] == "high"
    assert status["models"][1]["recommended"]
    assert "secret" not in json.dumps(status)
    assert "thread/start" not in methods and "turn/start" not in methods


def test_explicit_model_uses_its_effort_default_not_previous_models():
    async def exercise():
        manager = RuntimeManager()
        async def catalog(agent, refresh=False):
            return {"ready": True, "name": "fixture", "default_model": "previous",
                    "default_effort": "high", "default_provider": None,
                    "models": [{"id": "previous", "efforts": ["high"], "default_effort": "high"},
                               {"id": "new", "efforts": ["medium"], "default_effort": "medium"}]}
        manager.catalog = catalog
        assert (await manager.resolve(config("new")))["effort"] == "medium"
        assert (await manager.resolve(config()))["effort"] == "high"
        assert (await manager.resolve(config("new", effort="high")))["effort"] == "high"
    asyncio.run(exercise())


def test_explicit_new_model_does_not_inherit_previous_provider():
    async def exercise():
        manager = RuntimeManager()
        async def catalog(agent, refresh=False):
            return {"ready": True, "name": "fixture", "default_model": "previous",
                    "default_effort": "high", "default_provider": "previous-provider",
                    "models": [{"id": "previous", "provider": "previous-provider"},
                               {"id": "known-new", "provider": "new-provider"}]}
        manager.catalog = catalog
        selected = await manager.resolve(config("unlisted-new"))
        assert selected["provider"] is None and selected["effort"] is None
        assert (await manager.resolve(config("known-new")))["provider"] == "new-provider"
        assert (await manager.resolve(config()))["provider"] == "previous-provider"
    asyncio.run(exercise())
