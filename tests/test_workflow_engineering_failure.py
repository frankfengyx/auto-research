"""HTTP regression coverage for failure, insufficient evidence, and negative results.

The runner is a fixture, not a scientific or live CLI validation.
"""

import json

import pytest
from fastapi.testclient import TestClient

from autoresearch.app import create_app
from test_workflow import FixtureRunner, create_project, wait_detail


class OutcomeRunner(FixtureRunner):
    def __init__(self, outcome, worker_number=1, evidence=True):
        super().__init__()
        self.outcome = outcome
        self.worker_number = worker_number
        self.evidence = evidence
        self.workers = 0

    async def run(self, **kwargs):
        result = await super().run(**kwargs)
        if kwargs["role"] == "worker":
            self.workers += 1
            if self.workers == self.worker_number:
                output = json.loads(result.text)
                output["outcome"] = self.outcome
                if self.outcome == "engineering_failure":
                    output["summary"] = "Sandbox denied the command; no experiment ran."
                    output["content"] = "The experiment could not run. This does not refute the hypothesis."
                else:
                    output["summary"] = "No measured improvement on the fixture."
                    output["content"] = "Candidate 0.5; baseline 0.5. No improvement, within the fixture only."
                if not self.evidence:
                    output["evidence"] = []
                result.text = json.dumps(output)
        return result


def select_direction(client, pid):
    detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "waiting_decision")
    decision = next(d for d in detail["decisions"] if d["status"] == "pending")
    assert decision["type"] == "direction"
    assert client.post(f"/api/projects/{pid}/decisions/{decision['id']}",
                       json={"option_id": "idea_a"}).status_code == 200


@pytest.mark.parametrize("worker_number,evidence", [(1, False), (1, True), (2, True)])
def test_engineering_failure_stops_without_review_or_model_report(tmp_path, worker_number, evidence):
    runner = OutcomeRunner("engineering_failure", worker_number, evidence)
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        assert client.post(f"/api/projects/{pid}/messages", json={"content": "Explore a bounded fixture"}).status_code == 201
        select_direction(client, pid)
        if worker_number == 2:
            detail = wait_detail(client, pid, lambda d: any(x["type"] == "full_experiment" and x["status"] == "pending" for x in d["decisions"]))
            full = next(d for d in detail["decisions"] if d["status"] == "pending")
            assert client.post(f"/api/projects/{pid}/decisions/{full['id']}", json={"option_id": "full"}).status_code == 200

        detail = wait_detail(client, pid, lambda d: d["project"]["status"] in ("failed", "completed"))
        assert detail["project"]["status"] == "failed"
        assert detail["project"]["pause_requested"] is True
        assert len(runner.calls) == (3 if worker_number == 1 else 5)
        failed = detail["runs"][-1]
        assert failed["role"] == "worker"
        assert failed["status"] == "failed"
        assert failed["outcome"] == "engineering_failure"
        assert failed["result"]["outcome"] == "engineering_failure"
        assert "Sandbox denied" in failed["error"]
        assert not any(e["type"] == "run_completed" and e.get("run_id") == failed["id"] for e in detail["events"])
        assert not any(d["status"] == "pending" for d in detail["decisions"])
        assert detail["project"]["pipeline"]["next_stage"] == ("pilot" if worker_number == 1 else "full")
        failed_artifact = next(a for a in detail["artifacts"] if a["kind"] == "experiment" and a["run_id"] == failed["id"])
        assert failed_artifact["outcome"] == "engineering_failure"
        content = client.get(f"/api/projects/{pid}/artifacts/{failed_artifact['id']}").json()["text"]
        assert "does not refute" in content
        assert bool(failed_artifact["evidence_ids"]) is evidence
        # The deterministic recovery note is allowed; no successful final report or extra model call is.
        notes = [a for a in detail["artifacts"] if a["kind"] == "report"]
        assert notes and all(a["outcome"] == "interrupted" for a in notes)

    fresh = FixtureRunner()
    with TestClient(create_app(tmp_path, fresh)) as client:
        saved = client.get(f"/api/projects/{pid}").json()
        assert saved["project"]["status"] == "failed"
        assert saved["runs"][-1]["status"] == "failed"
        assert fresh.calls == []


@pytest.mark.parametrize("outcome,evidence", [("insufficient_evidence", False), ("completed", True)])
def test_insufficient_evidence_and_negative_results_keep_report_semantics(tmp_path, outcome, evidence):
    runner = OutcomeRunner(outcome, evidence=evidence)
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Explore a bounded fixture"})
        select_direction(client, pid)
        if outcome == "completed":
            detail = wait_detail(client, pid, lambda d: any(x["type"] == "full_experiment" and x["status"] == "pending" for x in d["decisions"]))
            full = next(d for d in detail["decisions"] if d["status"] == "pending")
            client.post(f"/api/projects/{pid}/decisions/{full['id']}", json={"option_id": "report"})
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] in ("completed", "failed"))
        assert detail["project"]["status"] == "completed"
        workers = [r for r in detail["runs"] if r["role"] == "worker"]
        assert len(workers) == 1 and workers[0]["status"] == "completed"
        assert workers[0]["outcome"] == outcome
        assert len(runner.calls) == 5  # Plan/review, pilot/review, then report.
        assert any(a["kind"] == "report" and a["validation_status"] == "unreviewed_report" for a in detail["artifacts"])
        if outcome == "insufficient_evidence":
            assert not any(d["type"] == "full_experiment" for d in detail["decisions"])
