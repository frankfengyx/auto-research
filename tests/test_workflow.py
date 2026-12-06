"""Conversation, persistence and API integration. Fixtures do not validate a model."""
from __future__ import annotations
import asyncio
import json
import time
from types import SimpleNamespace
from fastapi.testclient import TestClient
from autoresearch.app import create_app


class FixtureRunner:
    def __init__(self, action="answer", slow=False):
        self.calls = []
        self.slow = slow

    async def status(self):
        return {"available": True, "authenticated": True, "ready": True}

    async def run(self, *, cwd, prompt, on_event, cancel_event, role, output_schema=None, thread_id=None):
        self.calls.append({"role": role, "cwd": cwd, "prompt": prompt, "schema": output_schema, "thread_id": thread_id})
        thread = thread_id or f"fixture-{cwd.name}"
        await on_event({"type": "started", "thread_id": thread})
        if self.slow:
            await cancel_event.wait()
            raise asyncio.CancelledError()
        (cwd / "free-form-result.md").write_text("Fixture only, no scientific result.")
        return SimpleNamespace(text="A natural-language reply, without a schema.", thread_id=thread, error=None)


def wait_detail(client, pid, condition, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = client.get(f"/api/projects/{pid}").json()
        if condition(detail):
            return detail
        time.sleep(.02)
    raise AssertionError(json.dumps(detail, ensure_ascii=False))


def create_project(client, **extra):
    response = client.post("/api/projects", json={"name": "Integration fixture", **extra})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_demo_and_persistence_never_call_model(tmp_path):
    runner = FixtureRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        assert client.get("/api/health").json()["ok"]
        pid = client.post("/api/demo").json()["id"]
        detail = client.get(f"/api/projects/{pid}").json()
        art = detail["artifacts"][0]
        assert art["is_demo"] is True
        assert client.get(f"/api/projects/{pid}/artifacts/{art['id']}").status_code == 200
        assert client.post(f"/api/projects/{pid}/messages", json={"content": "continue"}).status_code == 201
    with TestClient(create_app(tmp_path, runner)) as client:
        detail = client.get(f"/api/projects/{pid}").json()
        assert any(m["content"] == "continue" for m in detail["messages"])
        assert detail["artifacts"]
    assert runner.calls == []


def test_uploads_preserve_versions_and_project_boundaries(tmp_path):
    with TestClient(create_app(tmp_path, FixtureRunner())) as client:
        pid, second = create_project(client), create_project(client)
        a = client.post(f"/api/projects/{pid}/references", files={"files": ("../../paper.txt", b"first", "text/plain")}).json()[0]
        b = client.post(f"/api/projects/{pid}/references", files={"files": ("paper.txt", b"second", "text/plain")}).json()[0]
        assert a["id"] != b["id"] and a["path"] != b["path"]
        assert client.get(f"/api/projects/{pid}/references/{a['id']}/raw").content == b"first"
        assert client.get(f"/api/projects/{pid}/references/{b['id']}/raw").content == b"second"
        assert client.get(f"/api/projects/{second}/references/{a['id']}/raw").status_code == 404
        assert not (tmp_path.parent / "paper.txt").exists()


def test_freeform_agent_no_scientific_gates_and_native_session_survives_restart(tmp_path):
    runner = FixtureRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client, mode="autonomous")
        assert client.get(f"/api/projects/{pid}").json()["project"]["max_minutes"] is None
        client.post(f"/api/projects/{pid}/messages", json={"content": "自主跑完到报告，不必问我"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert len(runner.calls) == 1 and not detail["decisions"]
        assert runner.calls[0]["schema"] is None
        assert "自主跑完到报告" in runner.calls[0]["prompt"]  # Not swallowed as a status request.
        assert detail["messages"][-1]["content"].startswith("A natural-language")
        assert any(f["path"] == "free-form-result.md" for f in client.get(f"/api/projects/{pid}/files").json()["files"])
        old_messages = detail["messages"]
        thread = detail["runs"][0]["thread_id"]
    fresh = FixtureRunner()
    with TestClient(create_app(tmp_path, fresh)) as client:
        assert fresh.calls == []
        client.post(f"/api/projects/{pid}/messages", json={"content": "Compare with the earlier result"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert fresh.calls[0]["thread_id"] == thread
        assert detail["messages"][:len(old_messages)] == old_messages
        context = json.loads((tmp_path / "projects" / pid / ".autoresearch/context.json").read_text())
        assert any(m["content"] == "自主跑完到报告，不必问我" for m in context["messages"])


def test_active_messages_queue_and_are_delivered_once_without_invalidating_research(tmp_path):
    class QueueRunner(FixtureRunner):
        async def run(self, **kwargs):
            result = await super().run(**kwargs)
            if len(self.calls) == 1:
                await asyncio.sleep(.25)
            return result
    runner = QueueRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "First request"})
        wait_detail(client, pid, lambda d: bool(runner.calls))
        client.post(f"/api/projects/{pid}/messages", json={"content": "Change the comparison metric"})
        assert client.post(f"/api/projects/{pid}/references", files={"files": ("late.txt", b"new source")}).status_code == 201
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert len(runner.calls) == 2
        assert "Change the comparison metric" in runner.calls[1]["prompt"]
        assert runner.calls[1]["thread_id"]
        assert [m["delivery_status"] for m in detail["messages"] if m["role"] == "user"] == ["delivered", "delivered"]
        assert detail["references"] and not detail["decisions"]


def test_pause_shutdown_and_resume_preserve_files_and_do_not_replay_automatically(tmp_path):
    runner = FixtureRunner(slow=True)
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Original request"})
        wait_detail(client, pid, lambda d: bool(runner.calls))
        client.post(f"/api/projects/{pid}/control", json={"action": "pause"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "paused")
        thread = detail["runs"][0]["thread_id"]
        assert detail["runs"][0]["status"] == "cancelled"
    fresh = FixtureRunner()
    with TestClient(create_app(tmp_path, fresh)) as client:
        assert fresh.calls == []
        assert client.get(f"/api/projects/{pid}").json()["project"]["status"] == "paused"
        client.post(f"/api/projects/{pid}/control", json={"action": "resume"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert len(fresh.calls) == 1 and fresh.calls[0]["thread_id"] == thread
        assert "避免重复提交" in fresh.calls[0]["prompt"]
        assert len(detail["runs"]) == 2
    stopping = FixtureRunner(slow=True)
    with TestClient(create_app(tmp_path, stopping)) as client:
        client.post(f"/api/projects/{pid}/messages", json={"content": "Another long turn"})
        wait_detail(client, pid, lambda d: bool(stopping.calls))
    with TestClient(create_app(tmp_path, fresh)) as client:
        assert client.get(f"/api/projects/{pid}").json()["project"]["status"] == "interrupted"
        assert len(fresh.calls) == 1


def test_legacy_controller_is_retained_as_history_but_never_reentered(tmp_path):
    app = create_app(tmp_path, FixtureRunner())
    with TestClient(app) as client:
        pid = create_project(client)
        p = app.state.store.get(pid)
        p.pop("workspace_version")
        p.update(status="waiting_decision", pipeline={"next_stage": "await_direction"}, max_steps=8, max_minutes=20)
        app.state.store.put("project", p)
        decision = app.state.engine.decision(pid, "direction", "Old gate", "history", [{"id": "x", "label": "Old choice"}])
    runner = FixtureRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["project"]["legacy_limits"] == {"max_steps": 8, "max_minutes": 20}
        assert detail["project"]["max_minutes"] is None
        assert detail["decisions"][0]["id"] == decision["id"]
        client.post(f"/api/projects/{pid}/messages", json={"content": "Continue my actual request"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert len(runner.calls) == 1
        assert detail["project"]["pipeline"] == {"next_stage": "await_direction"}


def test_editable_skill_memory_history_and_conflict_api(tmp_path):
    with TestClient(create_app(tmp_path, FixtureRunner())) as client:
        pid = create_project(client)
        url = f"/api/projects/{pid}/file"
        for path in ("skills/research/SKILL.md", "memory/user.md", "memory/agent.md"):
            original = client.get(url, params={"path": path}).json()
            body = {"path": path, "text": "My revised guidance", "expected_sha256": original["sha256"]}
            saved = client.put(url, json=body)
            assert saved.status_code == 200, saved.text
            assert client.put(url, json=body).status_code == 409
            history = client.get(url + "/versions", params={"path": path}).json()["versions"]
            assert len(history) >= 2
            previous = client.get(url + "/version", params={"path": path, "id": history[-1]["id"]}).json()
            assert previous["text"] == original["text"]
            assert client.get(url + "/raw", params={"path": path}).text == "My revised guidance"
        assert client.get(url, params={"path": "../research.sqlite3"}).status_code == 400
        assert client.patch(f"/api/projects/{pid}/settings", json={"mode": "autonomous", "max_minutes": None}).status_code == 200
        assert client.patch(f"/api/projects/{pid}/settings", json={"mode": "invalid"}).status_code == 422
