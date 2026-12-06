from __future__ import annotations

import json
import re
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from autoresearch.app import create_app


class LocaleRunner:
    """Deterministic orchestration fixture, not a real model or research result."""
    def __init__(self, action="answer", invalid=False):
        self.calls = []
        self.action = action
        self.invalid = invalid

    async def status(self):
        return {"available": True, "ready": True}

    async def run(self, *, cwd, prompt, on_event, cancel_event, role, output_schema=None, thread_id=None):
        context = json.loads((cwd / ".autoresearch/context.json").read_text())
        self.calls.append({"context": context, "prompt": prompt, "role": role})
        english = context["project"]["language"] == "en"
        return SimpleNamespace(text="Fixture answer; no scientific claim." if english else "测试回答，不构成科研结论。",
                               thread_id=thread_id or "fixture", error="Fixture connection error" if self.invalid else None)


def wait_for(client, pid, predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        detail = client.get(f"/api/projects/{pid}").json()
        if predicate(detail):
            return detail
        time.sleep(0.01)
    raise AssertionError(detail)


def assert_english(text):
    assert not re.search(r"[\u3400-\u9fff]", text), text


def test_demo_locale_and_default_never_execute(tmp_path):
    runner = LocaleRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        default = client.post("/api/demo").json()
        assert default["language"] == "zh"
        assert "演示" in default["name"]
        project = client.post("/api/demo", json={"language": "en"}).json()
        assert project["language"] == "en"
        assert project["is_demo"]
        detail = client.get(f"/api/projects/{project['id']}").json()
        assert_english(json.dumps(detail, ensure_ascii=False))
        art = detail["artifacts"][0]
        preview = client.get(f"/api/projects/{project['id']}/artifacts/{art['id']}").json()
        assert "No experiments executed" in preview["text"]
        assert_english(preview["text"])
        decision = detail["decisions"][0]
        assert client.post(f"/api/projects/{project['id']}/decisions/{decision['id']}", json={"option_id": "dependency"}).status_code == 200
        client.post(f"/api/projects/{project['id']}/control", json={"action": "pause"})
        client.post(f"/api/projects/{project['id']}/control", json={"action": "resume"})
        detail = client.get(f"/api/projects/{project['id']}").json()
        assert_english(json.dumps(detail, ensure_ascii=False))
        assert runner.calls == []


def test_message_language_persists_without_rewriting_history(tmp_path):
    runner = LocaleRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = client.post("/api/projects", json={"name": "语言保持"}).json()["id"]
        client.post(f"/api/projects/{pid}/messages", json={"content": "解释资料"})
        previous = wait_for(client, pid, lambda d: d["project"]["status"] == "idle")["messages"]
        assert len(runner.calls) == 1
        # Every user message is delivered to the agent, including status questions.
        client.post(f"/api/projects/{pid}/messages", json={"content": "What is the current status?", "language": "en"})
        detail = wait_for(client, pid, lambda d: d["project"]["status"] == "idle")
        assert detail["messages"][:len(previous)] == previous
        assert detail["project"]["language"] == "en"
        assert len(runner.calls) == 2
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explain the same reference"})
        detail = wait_for(client, pid, lambda d: d["project"]["status"] == "idle")
        call = runner.calls[-1]
        assert call["context"]["project"]["language"] == "en"
        assert "Reply in English" in call["prompt"]
        assert "所有输出用中文" not in call["prompt"]
        assert any(m["content"] == "解释资料" for m in call["context"]["messages"])
        checkpoint = json.loads((tmp_path / "projects" / pid / "checkpoint.json").read_text())
        assert checkpoint["language"] == "en"
    with TestClient(create_app(tmp_path, LocaleRunner())) as client:
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["project"]["language"] == "en"
        assert detail["messages"][:len(previous)] == previous


def test_english_workspace_and_freeform_replies(tmp_path):
    runner = LocaleRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = client.post("/api/projects", json={"name": "Locale fixture", "language": "en"}).json()["id"]
        client.post(f"/api/projects/{pid}/references", files={"files": ("source.txt", b"fixture", "text/plain")})
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explore a direction"})
        detail = wait_for(client, pid, lambda d: d["project"]["status"] == "idle")
        assert len(runner.calls) == 1
        assert_english(json.dumps(detail, ensure_ascii=False))
        skill = client.get(f"/api/projects/{pid}/file", params={"path": "skills/research/SKILL.md"}).json()
        assert_english(skill["text"])


def test_english_failure_and_restart_recovery_messages(tmp_path):
    runner = LocaleRunner(invalid=True)
    app = create_app(tmp_path, runner)
    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "Recovery fixture", "language": "en"}).json()["id"]
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explain this"})
        detail = wait_for(client, pid, lambda d: d["project"]["status"] == "failed")
        assert "Fixture connection error" in detail["messages"][-1]["content"]
        assert_english(json.dumps(detail, ensure_ascii=False))
        # Simulate an unclean service exit; no model task is running in this fixture.
        app.state.store.update(pid, status="running")
        app.state.store.update(detail["runs"][0]["id"], status="running")
    fresh = LocaleRunner()
    with TestClient(create_app(tmp_path, fresh)) as client:
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["project"]["status"] == "interrupted"
        assert "service recovered" in detail["messages"][-1]["content"]
        assert_english(json.dumps(detail, ensure_ascii=False))
        assert fresh.calls == []


def test_legacy_project_defaults_to_chinese_without_history_changes(tmp_path):
    app = create_app(tmp_path, LocaleRunner())
    with TestClient(app) as client:
        p = client.post("/api/projects", json={"name": "旧项目"}).json()
        before = client.get(f"/api/projects/{p['id']}").json()["messages"]
        p.pop("language")
        app.state.store.put("project", p)
        assert client.get("/api/projects").json()[0]["language"] == "zh"
        detail = client.get(f"/api/projects/{p['id']}").json()
        assert detail["project"]["language"] == "zh"
        assert detail["messages"] == before
        client.post(f"/api/projects/{p['id']}/messages", json={"content": "状态"})
        detail = wait_for(client, p["id"], lambda d: d["project"]["status"] == "idle")
        assert detail["messages"][-1]["content"].startswith("测试回答")


def test_http_errors_use_accept_language_and_reject_unsupported_language(tmp_path):
    with TestClient(create_app(tmp_path, LocaleRunner())) as client:
        url = "/api/projects/missing"
        assert client.get(url).json()["detail"] == "项目不存在"
        assert client.get(url, headers={"Accept-Language": "en-US,en;q=0.9"}).json()["detail"] == "Project not found"
        assert client.get(url, headers={"Accept-Language": "en;q=0.2,zh-CN;q=0.9"}).json()["detail"] == "项目不存在"
        for path, body in [("/api/projects", {"name": "X", "language": "fr"}), ("/api/demo", {"language": "fr"})]:
            assert client.post(path, json=body).status_code == 422
        pid = client.post("/api/projects", json={"name": "X"}).json()["id"]
        assert client.post(f"/api/projects/{pid}/messages", json={"content": "hello", "language": "fr"}).status_code == 422
