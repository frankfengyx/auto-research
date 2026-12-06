"""Transport failures remain failures; scientific negative results are ordinary text."""
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from autoresearch.app import create_app
from test_workflow import FixtureRunner, create_project, wait_detail


@pytest.mark.parametrize("failure", [True, False])
def test_failure_and_negative_result_semantics(tmp_path, failure):
    class OutcomeRunner(FixtureRunner):
        async def run(self, **kwargs):
            result = await super().run(**kwargs)
            result.text = "No measured improvement. Existing evidence is preserved."
            result.error = "Sandbox cannot execute commands" if failure else None
            return result
    runner = OutcomeRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Run the task"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] in ("idle", "failed"))
        assert detail["project"]["status"] == ("failed" if failure else "idle")
        assert detail["runs"][0]["status"] == ("failed" if failure else "completed")
        assert len(runner.calls) == 1 and not detail["decisions"]
        if failure:
            assert "Sandbox" in detail["runs"][0]["error"]
            assert not any(e["type"] == "run_completed" for e in detail["events"])
        assert any("No measured improvement" in m["content"] for m in detail["messages"])
    fresh = FixtureRunner()
    with TestClient(create_app(tmp_path, fresh)) as client:
        assert fresh.calls == []
        assert len(client.get(f"/api/projects/{pid}").json()["runs"]) == 1
