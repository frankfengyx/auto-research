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

    async def run(self, *, cwd, prompt, on_event, cancel_event, role, output_schema):
        context = json.loads((cwd / "project_context.json").read_text())
        self.calls.append({"context": context, "prompt": prompt, "role": role})
        english = context["project"]["language"] == "en"
        if self.invalid:
            output = {"wrong": "schema"}
        elif "next_action" in output_schema["properties"]:
            output = {
                "response": "Fixture answer; no scientific claim." if english else "测试回答，不构成科研结论。",
                "next_action": self.action,
                "ideas": [{"id": "idea_a", "title": "Candidate A" if english else "候选甲",
                           "hypothesis": "A testable hypothesis" if english else "待检验假设",
                           "pilot_plan": "Use a fixed baseline and bounded sample" if english else "固定基线与小样本",
                           "references": []}],
                "selected_idea_id": "idea_a", "full_experiment_authorized": False, "used_history": [],
            }
        elif "verdict" in output_schema["properties"]:
            output = {"verdict": "pass", "summary": "Fixture review complete" if english else "测试复核完成", "issues": []}
        else:
            evidence = []
            if role == "worker":
                filename = f"fixture-{len(self.calls)}.txt"
                (cwd / filename).write_text("fixture only")
                evidence = [filename]
            output = {"summary": "Fixture step complete" if english else "测试步骤完成",
                      "content": "# Fixture report\n\nNo scientific result." if english else "# 测试报告\n\n不构成科研结果。",
                      "evidence": evidence, "outcome": "completed"}
        return SimpleNamespace(text=json.dumps(output, ensure_ascii=False), thread_id="fixture", error=None)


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
        # A localized status request changes future output language, without starting a model task.
        client.post(f"/api/projects/{pid}/messages", json={"content": "What is the current status?", "language": "en"})
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["messages"][:len(previous)] == previous
        assert detail["project"]["language"] == "en"
        assert detail["messages"][-1]["content"].startswith("Current status:")
        assert len(runner.calls) == 1
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explain the same reference"})
        detail = wait_for(client, pid, lambda d: d["project"]["status"] == "idle")
        call = runner.calls[-1]
        assert call["context"]["project"]["language"] == "en"
        assert "Output language: en." in call["prompt"]
        assert "must be in English" in call["prompt"]
        assert "所有输出用中文" not in call["prompt"]
        assert any(m["content"] == "解释资料" for m in call["context"]["recent_messages"])
        checkpoint = json.loads((tmp_path / "projects" / pid / "checkpoint.json").read_text())
        assert checkpoint["language"] == "en"
    with TestClient(create_app(tmp_path, LocaleRunner())) as client:
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["project"]["language"] == "en"
        assert detail["messages"][:len(previous)] == previous


def test_english_workflow_localizes_gates_and_artifacts(tmp_path):
    runner = LocaleRunner(action="propose")
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = client.post("/api/projects", json={"name": "Locale fixture", "language": "en"}).json()["id"]
        upload = client.post(f"/api/projects/{pid}/references", files={"files": ("source.txt", b"fixture", "text/plain")})
        assert upload.status_code == 201
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explore a direction"})
        detail = wait_for(client, pid, lambda d: d["project"]["status"] == "waiting_decision")
        direction = next(d for d in detail["decisions"] if d["status"] == "pending")
        assert direction["title"] == "Choose a direction for the pilot experiment"
        assert direction["options"][-1]["label"] == "Defer"
        client.post(f"/api/projects/{pid}/decisions/{direction['id']}", json={"option_id": "idea_a"})
        detail = wait_for(client, pid, lambda d: any(x["type"] == "full_experiment" for x in d["decisions"]))
        full = next(d for d in detail["decisions"] if d["status"] == "pending")
        assert "agent calls" in full["description"]
        assert "Use a fixed baseline" in full["description"]
        assert full["options"][0]["label"] == "Run the full experiment"
        client.post(f"/api/projects/{pid}/decisions/{full['id']}", json={"option_id": "full"})
        detail = wait_for(client, pid, lambda d: d["project"]["status"] == "completed")
        assert len(runner.calls) == 7
        assert_english(json.dumps(detail, ensure_ascii=False))
        for artifact in detail["artifacts"]:
            preview = client.get(f"/api/projects/{pid}/artifacts/{artifact['id']}").json()
            assert_english(preview["text"])
        assert all(c["context"]["project"]["language"] == "en" for c in runner.calls)


def test_english_failure_and_restart_recovery_messages(tmp_path):
    runner = LocaleRunner(invalid=True)
    app = create_app(tmp_path, runner)
    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "Recovery fixture", "language": "en"}).json()["id"]
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explain this"})
        detail = wait_for(client, pid, lambda d: d["project"]["status"] == "failed")
        assert "structured output was invalid" in detail["messages"][-1]["content"]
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
        assert client.get(f"/api/projects/{p['id']}").json()["messages"][-1]["content"].startswith("当前状态")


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
