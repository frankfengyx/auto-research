from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from autoresearch.app import create_app


class FixtureRunner:
    """Exercises orchestration only. These responses are not scientific results."""
    def __init__(self, action="propose", slow=False):
        self.calls = []
        self.action = action
        self.slow = slow

    async def status(self):
        return {"available": True, "authenticated": True, "ready": True}

    async def run(self, *, cwd, prompt, on_event, cancel_event, role, output_schema):
        self.calls.append({"role": role, "cwd": cwd, "prompt": prompt})
        if self.slow:
            await cancel_event.wait()
            return SimpleNamespace(text="", thread_id="fixture", error="cancelled")
        props = output_schema["properties"]
        if "next_action" in props:
            out = {"response": "这是测试夹具生成的计划，不是真实研究。", "next_action": self.action,
                   "ideas": [{"id": "idea_a", "title": "方向A", "hypothesis": "一个可检验假设",
                              "pilot_plan": "固定小样本、基线和预算进行验证", "references": []},
                             {"id": "idea_b", "title": "方向B", "hypothesis": "另一个可检验假设",
                              "pilot_plan": "相同预算的替代验证", "references": []}],
                   "selected_idea_id": "idea_a", "full_experiment_authorized": self.action == "full",
                   "used_history": []}
        elif "verdict" in props:
            out = {"verdict": "pass", "summary": "夹具复核完成", "issues": []}
        else:
            evidence = []
            if role == "worker":
                filename = f"fixture-{len(self.calls)}.json"
                (cwd / filename).write_text(json.dumps({"fixture": True, "metric": 0.5}))
                evidence.append(filename)
            out = {"summary": "夹具步骤完成", "content": "# 测试产物\n\n仅用于验证编排。",
                   "evidence": evidence, "outcome": "completed"}
        await on_event({"type": "started", "thread_id": f"fixture-{len(self.calls)}"})
        return SimpleNamespace(text=json.dumps(out, ensure_ascii=False),
                               thread_id=f"fixture-{len(self.calls)}", error=None)


def wait_detail(client, pid, condition, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = client.get(f"/api/projects/{pid}").json()
        if condition(detail):
            return detail
        time.sleep(0.02)
    raise AssertionError(json.dumps(detail, ensure_ascii=False))


def create_project(client, **extra):
    response = client.post("/api/projects", json={"name": "集成测试", **extra})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_demo_and_persistence_never_call_model(tmp_path):
    runner = FixtureRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        assert client.get("/api/health").json()["ok"]
        project = client.post("/api/demo").json()
        pid = project["id"]
        assert project["is_demo"] is True
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["artifacts"]
        art = detail["artifacts"][0]
        assert art["is_demo"] is True
        assert client.get(f"/api/projects/{pid}/artifacts/{art['id']}").status_code == 200
        assert client.post(f"/api/projects/{pid}/messages", json={"content": "继续"}).status_code == 201
    with TestClient(create_app(tmp_path, runner)) as client:
        detail = client.get(f"/api/projects/{pid}").json()
        assert any(m["content"] == "继续" for m in detail["messages"])
        assert detail["artifacts"]
    assert runner.calls == []


def test_uploads_preserve_versions_and_project_boundaries(tmp_path):
    with TestClient(create_app(tmp_path, FixtureRunner())) as client:
        pid = create_project(client)
        second = create_project(client)
        first = client.post(f"/api/projects/{pid}/references", files={"files": ("../../paper.txt", b"first", "text/plain")})
        assert first.status_code == 201
        a = first.json()[0]
        b = client.post(f"/api/projects/{pid}/references", files={"files": ("paper.txt", b"second", "text/plain")}).json()[0]
        assert a["id"] != b["id"] and a["path"] != b["path"]
        assert client.get(f"/api/projects/{pid}/references/{a['id']}/raw").content == b"first"
        assert client.get(f"/api/projects/{pid}/references/{b['id']}/raw").content == b"second"
        assert client.get(f"/api/projects/{second}/references/{a['id']}/raw").status_code == 404
        assert not (tmp_path.parent / "paper.txt").exists()


def test_collaborative_gates_full_experiment_and_idempotence(tmp_path):
    runner = FixtureRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "请探索这个方向"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "waiting_decision")
        direction = next(d for d in detail["decisions"] if d["status"] == "pending")
        assert len(runner.calls) == 2
        choice = direction["options"][1]["id"]  # User may select an un-recommended idea.
        url = f"/api/projects/{pid}/decisions/{direction['id']}"
        assert client.post(url, json={"option_id": choice}).status_code == 200
        assert client.post(url, json={"option_id": choice}).status_code == 200
        detail = wait_detail(client, pid, lambda d: any(x["type"] == "full_experiment" and x["status"] == "pending" for x in d["decisions"]))
        assert len(runner.calls) == 4
        assert "方向B" in runner.calls[2]["prompt"]
        full = next(d for d in detail["decisions"] if d["status"] == "pending")
        assert client.post(f"/api/projects/{pid}/decisions/{full['id']}", json={"option_id": "full"}).status_code == 200
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] in ("completed", "failed"))
        assert detail["project"]["status"] == "completed", detail["messages"]
        assert len(runner.calls) == 7
        assert len([r for r in detail["runs"] if r["role"] == "worker"]) == 2
        assert any(a["kind"] == "report" for a in detail["artifacts"])
        reviewer_dirs = [r["cwd"] for r in runner.calls if r["role"] == "reviewer"]
        assert len(set(reviewer_dirs)) == 3


def test_new_reference_expires_old_decision(tmp_path):
    runner = FixtureRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "探索"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "waiting_decision")
        decision = next(d for d in detail["decisions"] if d["status"] == "pending")
        assert client.post(f"/api/projects/{pid}/references", files={"files": ("new.txt", b"new evidence")}).status_code == 201
        response = client.post(f"/api/projects/{pid}/decisions/{decision['id']}", json={"option_id": "idea_a"})
        assert response.status_code == 409
        assert len(runner.calls) == 2


def test_active_status_question_does_not_pause_and_cancel_stops(tmp_path):
    runner = FixtureRunner(slow=True)
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "探索方向"})
        wait_detail(client, pid, lambda d: bool(d["runs"]))
        client.post(f"/api/projects/{pid}/messages", json={"content": "现在进展如何？"})
        detail = client.get(f"/api/projects/{pid}").json()
        assert not detail["project"]["pause_requested"]
        client.post(f"/api/projects/{pid}/control", json={"action": "cancel"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "cancelled")
        assert detail["runs"][0]["status"] == "cancelled"
        assert len(runner.calls) == 1


def test_shutdown_recovers_without_automatically_replaying(tmp_path):
    runner = FixtureRunner(slow=True)
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "探索方向"})
        wait_detail(client, pid, lambda d: bool(d["runs"]))
    fresh = FixtureRunner()
    with TestClient(create_app(tmp_path, fresh)) as client:
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["project"]["status"] == "interrupted"
        assert detail["runs"][0]["status"] == "interrupted"
        assert fresh.calls == []
        assert any(m["content"] == "探索方向" for m in detail["messages"])


def test_new_user_request_renews_bounded_budget_on_same_project(tmp_path):
    runner = FixtureRunner(action="answer")
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client, max_steps=1)
        for content in ("解释第一份资料", "继续解释第二份资料"):
            client.post(f"/api/projects/{pid}/messages", json={"content": content})
            wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        detail = client.get(f"/api/projects/{pid}").json()
        assert len(runner.calls) == 2
        assert len(detail["runs"]) == 2
