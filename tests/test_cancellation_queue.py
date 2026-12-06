"""Cancel a real semaphore wait without releasing other projects' execution slots."""
from __future__ import annotations

import asyncio
import json
import time

from fastapi.testclient import TestClient

from autoresearch.app import create_app


class BlockingRunner:
    def __init__(self):
        self.started = []
        self.interrupted = []

    async def run(self, *, cwd, **kwargs):
        project_id = json.loads((cwd / ".autoresearch/context.json").read_text())["project"]["id"]
        self.started.append(project_id)
        try:
            # Deliberately never release a slot unless its own task is cancelled.
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.interrupted.append(project_id)
            raise


def wait_for(predicate, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition was not reached before timeout")


def test_queued_project_cancels_without_waiting_for_other_slots(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTORESEARCH_MAX_CONCURRENT_RUNS", "2")
    runner = BlockingRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        def start(name):
            created = client.post("/api/projects", json={"name": name})
            assert created.status_code == 201
            pid = created.json()["id"]
            assert client.post(f"/api/projects/{pid}/messages", json={"content": "探索一个方向"}).status_code == 201
            return pid

        def detail(pid):
            return client.get(f"/api/projects/{pid}").json()

        first, second = start("占用名额1"), start("占用名额2")
        wait_for(lambda: len(runner.started) == 2)
        queued = start("等待名额")
        wait_for(lambda: bool(detail(queued)["runs"]))
        assert queued not in runner.started  # Actual global slot wait, not a slow model.

        response = client.post(f"/api/projects/{queued}/control", json={"action": "cancel"})
        assert response.status_code == 200
        wait_for(lambda: detail(queued)["project"]["status"] == "cancelled")
        assert detail(queued)["runs"][0]["status"] == "cancelled"
        assert set(runner.started) == {first, second}
        assert runner.interrupted == []
        assert detail(first)["project"]["status"] == "running"
        assert detail(second)["project"]["status"] == "running"

        # Once a slot is released, the cancelled project must never enter the runner.
        client.post(f"/api/projects/{first}/control", json={"action": "cancel"})
        wait_for(lambda: detail(first)["project"]["status"] == "cancelled")
        replacement = start("使用释放名额")
        wait_for(lambda: replacement in runner.started)
        assert queued not in runner.started
        assert runner.interrupted == [first]
        assert detail(second)["project"]["status"] == "running"
