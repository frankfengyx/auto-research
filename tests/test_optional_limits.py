"""Operator limits are opt-in; large inputs are streamed, never silently truncated."""
import asyncio
import hashlib

from fastapi.testclient import TestClient
import pytest

from autoresearch.app import create_app
from autoresearch.limits import optional_positive_int
from test_workflow import FixtureRunner, create_project, wait_detail


@pytest.fixture(autouse=True)
def clear_limits(monkeypatch):
    for name in ("AUTORESEARCH_MAX_MESSAGE_CHARS", "AUTORESEARCH_MAX_UPLOAD_MB",
                 "AUTORESEARCH_MAX_UPLOAD_FILES", "AUTORESEARCH_MAX_CONCURRENT_RUNS"):
        monkeypatch.delenv(name, raising=False)


def test_default_input_limits_do_not_reject_larger_research_material(tmp_path):
    runner = FixtureRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        long_message = "Research details\n" * 2000
        pid = create_project(client, goal=long_message, max_minutes=14400)
        assert client.get(f"/api/projects/{pid}").json()["project"]["max_minutes"] == 14400
        assert client.post(f"/api/projects/{pid}/messages", json={"content": long_message}).status_code == 201
        wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert long_message in runner.calls[0]["prompt"]
        data = b"x" * (21 * 1024 * 1024)
        response = client.post(f"/api/projects/{pid}/references", files={"files": ("benchmark.bin", data)})
        assert response.status_code == 201, response.text
        assert response.json()[0]["size"] == len(data)
        assert response.json()[0]["sha256"] == hashlib.sha256(data).hexdigest()
        many = [("files", (f"paper-{i}.txt", b"small reference")) for i in range(21)]
        assert client.post(f"/api/projects/{pid}/references", files=many).status_code == 201
        status = client.get("/api/status").json()
        limits = status["limits"]
        assert all(limits[key] is None for key in ("upload_mb", "upload_files", "message_chars", "global_concurrency"))
        assert "external_background_jobs" not in limits
        assert status["capabilities"] == {
            "managed_background_jobs": {"supported": True, "scope": "platform_execution_mcp",
                "survive_turn_end": True, "survive_service_restart": True,
                "automatic_resume_after_host_restart": False},
            "native_background_jobs": {"scope": "native_project_session",
                "survive_turn_end": True, "survive_service_restart": False},
            "external_job_scheduler": False}


def test_explicit_limits_are_reported_and_enforced_without_partial_upload(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTORESEARCH_MAX_MESSAGE_CHARS", "10")
    monkeypatch.setenv("AUTORESEARCH_MAX_UPLOAD_MB", "1")
    monkeypatch.setenv("AUTORESEARCH_MAX_UPLOAD_FILES", "2")
    monkeypatch.setenv("AUTORESEARCH_MAX_CONCURRENT_RUNS", "1")
    app = create_app(tmp_path, FixtureRunner())
    with TestClient(app) as client:
        pid = create_project(client, goal="short")
        assert client.post("/api/projects", json={"name": "long", "goal": "x" * 11}).status_code == 422
        assert client.post(f"/api/projects/{pid}/messages", json={"content": "x" * 11}).status_code == 422
        files = [("files", ("small.txt", b"first")), ("files", ("large.bin", b"x" * (1024 * 1024 + 1)))]
        assert client.post(f"/api/projects/{pid}/references", files=files).status_code == 413
        many = [("files", (f"paper-{i}.txt", b"small")) for i in range(3)]
        assert client.post(f"/api/projects/{pid}/references", files=many).status_code == 413
        assert not client.get(f"/api/projects/{pid}").json()["references"]
        limits = client.get("/api/status").json()["limits"]
        assert {key: limits[key] for key in ("upload_mb", "upload_files", "message_chars", "global_concurrency")} == {
            "upload_mb": 1, "upload_files": 2, "message_chars": 10, "global_concurrency": 1}


@pytest.mark.parametrize("configured_limit", [None, "1"])
def test_global_concurrency_is_only_limited_when_configured(tmp_path, monkeypatch, configured_limit):
    if configured_limit:
        monkeypatch.setenv("AUTORESEARCH_MAX_CONCURRENT_RUNS", configured_limit)
    runner = FixtureRunner(slow=True)
    app = create_app(tmp_path, runner)
    with TestClient(app) as client:
        ids = [create_project(client) for _ in range(3)]
        for pid in ids:
            client.post(f"/api/projects/{pid}/messages", json={"content": "Run"})
        expected = 1 if configured_limit else 3
        wait_detail(client, ids[-1], lambda d: len(runner.calls) == expected and bool(d["runs"]))
        assert len(runner.calls) == expected
        if configured_limit:
            client.post(f"/api/projects/{ids[0]}/control", json={"action": "cancel"})
            wait_detail(client, ids[1], lambda d: len(runner.calls) == 2)


@pytest.mark.parametrize("value", ["0", "-1", "1.5", "invalid"])
def test_invalid_optional_limit_fails_explicitly(monkeypatch, value):
    monkeypatch.setenv("AUTORESEARCH_MAX_CONCURRENT_RUNS", value)
    with pytest.raises(ValueError, match="positive integer or unset"):
        optional_positive_int("AUTORESEARCH_MAX_CONCURRENT_RUNS")
