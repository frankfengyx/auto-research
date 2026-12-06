"""Product control semantics across native sessions and managed jobs."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading

from fastapi.testclient import TestClient
import pytest

from autoresearch.app import create_app
from autoresearch.runtime import default_runtime
from test_workflow import FixtureRunner, create_project, wait_detail


class RecordingPool:
    def __init__(self):
        self.closed_projects = []
        self.closed_all = False

    async def close_project(self, root):
        self.closed_projects.append(root)

    async def close_all(self):
        self.closed_all = True


def test_engine_supplies_pool_to_native_runner(tmp_path):
    app = create_app(tmp_path)
    runner = app.state.runtimes.create(default_runtime())
    assert runner.session_pool is app.state.engine.native_sessions


def test_normal_turn_and_service_shutdown_do_not_cancel_managed_jobs(tmp_path, monkeypatch):
    pool = RecordingPool()
    stopped = []
    async def stop_jobs(root):
        stopped.append(root)
        return []
    monkeypatch.setattr("autoresearch.workflow.NativeSessionPool", lambda: pool)
    monkeypatch.setattr("autoresearch.persistent_jobs.cancel_project_jobs", stop_jobs)
    app = create_app(tmp_path, FixtureRunner())
    with TestClient(app) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Run"})
        wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert not stopped and not pool.closed_projects and not pool.closed_all
    assert pool.closed_all and not stopped and not pool.closed_projects


@pytest.mark.parametrize("action", ["pause", "cancel"])
def test_explicit_stop_waits_for_native_and_managed_jobs_between_turns(tmp_path, monkeypatch, action):
    pool = RecordingPool()
    stopped = []
    async def stop_jobs(root):
        await asyncio.sleep(.02)
        stopped.append(root)
        return [{"job_id": "long-training", "status": "cancelled"}]
    monkeypatch.setattr("autoresearch.workflow.NativeSessionPool", lambda: pool)
    monkeypatch.setattr("autoresearch.persistent_jobs.cancel_project_jobs", stop_jobs)
    app = create_app(tmp_path, FixtureRunner())
    with TestClient(app) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Run"})
        wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        response = client.post(f"/api/projects/{pid}/control", json={"action": action})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == ("paused" if action == "pause" else "cancelled")
        assert stopped == [app.state.store.project_dir(pid)] == pool.closed_projects


@pytest.mark.parametrize("outcome", ["running", "interrupted", "exception"])
def test_unconfirmed_job_stop_remains_a_visible_failure(tmp_path, monkeypatch, outcome):
    pool = RecordingPool()
    async def stop_jobs(root):
        if outcome == "exception":
            raise OSError("Cannot read the owned job status")
        return [{"job_id": "training", "status": outcome}]
    monkeypatch.setattr("autoresearch.workflow.NativeSessionPool", lambda: pool)
    monkeypatch.setattr("autoresearch.persistent_jobs.cancel_project_jobs", stop_jobs)
    app = create_app(tmp_path, FixtureRunner())
    with TestClient(app) as client:
        pid = create_project(client)
        response = client.post(f"/api/projects/{pid}/control", json={"action": "cancel"})
        assert response.status_code == 503
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["project"]["status"] == "failed"
        assert detail["project"]["stop_error"]
        assert any(e["type"] == "stop_failed" for e in detail["events"])
        assert not any(e["type"] == "processes_stopped" for e in detail["events"])
        assert pool.closed_projects == [app.state.store.project_dir(pid)]


def test_native_stop_failure_does_not_skip_managed_job_cleanup(tmp_path, monkeypatch):
    class BrokenPool(RecordingPool):
        async def close_project(self, root):
            raise RuntimeError("Native process did not exit")
    stopped = []
    async def stop_jobs(root):
        stopped.append(root)
        return []
    monkeypatch.setattr("autoresearch.workflow.NativeSessionPool", BrokenPool)
    monkeypatch.setattr("autoresearch.persistent_jobs.cancel_project_jobs", stop_jobs)
    app = create_app(tmp_path, FixtureRunner())
    with TestClient(app) as client:
        pid = create_project(client)
        response = client.post(f"/api/projects/{pid}/control", json={"action": "cancel"})
        assert response.status_code == 503 and "Native process did not exit" in response.text
        assert stopped == [app.state.store.project_dir(pid)]


def test_new_message_cannot_restart_agent_while_stop_is_cleaning_up(tmp_path, monkeypatch):
    stopping = threading.Event()
    class SlowPool(RecordingPool):
        async def close_project(self, root):
            stopping.set()
            await asyncio.sleep(.15)
            await super().close_project(root)
    async def stop_jobs(root):
        return []
    monkeypatch.setattr("autoresearch.workflow.NativeSessionPool", SlowPool)
    monkeypatch.setattr("autoresearch.persistent_jobs.cancel_project_jobs", stop_jobs)
    runner = FixtureRunner()
    app = create_app(tmp_path, runner)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as workers:
        pid = create_project(client)
        future = workers.submit(client.post, f"/api/projects/{pid}/control", json={"action": "pause"})
        assert stopping.wait(2)
        assert client.post(f"/api/projects/{pid}/messages", json={"content": "Next task"}).status_code == 201
        assert future.result().status_code == 200
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["project"]["status"] == "paused"
        assert not runner.calls
        assert any(m.get("delivery_status") == "queued" for m in detail["messages"])
