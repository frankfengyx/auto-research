"""Native requests cross the product API; no synthetic research approvals."""
import asyncio

from fastapi.testclient import TestClient
import pytest

from autoresearch.app import create_app
from autoresearch.interactions import validate_response
from test_workflow import FixtureRunner, create_project, wait_detail


class AskingRunner(FixtureRunner):
    def __init__(self, method="item/tool/requestUserInput", params=None):
        super().__init__()
        self.method = method
        self.params = params or {"questions": [{"id": "metric", "header": "Metric", "question": "Which metric?",
                                                "options": [{"label": "Accuracy", "description": "Classification accuracy"}]}]}
        self.answers = []

    async def run(self, **kwargs):
        answer = await kwargs["on_event"]({"type": "interaction_request", "request_id": "native-1",
                                           "method": self.method, "params": self.params})
        self.answers.append(answer)
        return await super().run(**kwargs)


def test_native_user_question_round_trip_and_duplicate_cross_project_checks(tmp_path):
    runner = AskingRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        pid, other = create_project(client), create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Run"})
        detail = wait_detail(client, pid, lambda d: bool(d["interactions"]))
        interaction = detail["interactions"][0]
        assert interaction["status"] == "pending" and not detail["decisions"]
        iid = interaction["id"]
        response = {"answers": {"metric": {"answers": ["Accuracy"]}}}
        assert client.post(f"/api/projects/{other}/interactions/{iid}/response", json={"response": response}).status_code == 404
        invalid = {"answers": {"invented-question": {"answers": ["Accuracy"]}}}
        assert client.post(f"/api/projects/{pid}/interactions/{iid}/response", json={"response": invalid}).status_code == 422
        answer = client.post(f"/api/projects/{pid}/interactions/{iid}/response", json={"response": response})
        assert answer.status_code == 200 and answer.json()["status"] == "answered"
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert runner.answers == [response]
        assert client.post(f"/api/projects/{pid}/interactions/{iid}/response", json={"response": response}).status_code == 409
        assert detail["interactions"][0]["response"] == response


@pytest.mark.parametrize("method,params,response", [
    ("item/commandExecution/requestApproval", {"command": "python experiment.py"}, {"decision": "accept"}),
    ("item/fileChange/requestApproval", {"reason": "Edit an experiment file"}, {"decision": "decline"}),
    ("session/request_permission", {"options": [{"optionId": "one", "name": "Allow once", "kind": "allow_once"}]},
     {"outcome": {"outcome": "selected", "optionId": "one"}}),
])
def test_native_approval_is_neither_pregranted_nor_silently_denied(tmp_path, method, params, response):
    runner = AskingRunner(method, params)
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Run"})
        detail = wait_detail(client, pid, lambda d: bool(d["interactions"]))
        assert not runner.answers
        iid = detail["interactions"][0]["id"]
        result = client.post(f"/api/projects/{pid}/interactions/{iid}/response", json={"response": response})
        assert result.status_code == 200, result.text
        wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert runner.answers == [response]


@pytest.mark.parametrize("action", ["pause", "cancel"])
def test_explicit_stop_cancels_pending_question_without_fabricating_an_answer(tmp_path, action):
    runner = AskingRunner()
    with TestClient(create_app(tmp_path, runner)) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Run"})
        wait_detail(client, pid, lambda d: bool(d["interactions"]))
        assert client.post(f"/api/projects/{pid}/control", json={"action": action}).status_code == 200
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["interactions"][0]["status"] == "cancelled"
        assert not runner.answers and "response" not in detail["interactions"][0]


def test_shutdown_and_crash_recovery_mark_pending_requests_interrupted(tmp_path):
    runner = AskingRunner()
    app = create_app(tmp_path, runner)
    with TestClient(app) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Run"})
        wait_detail(client, pid, lambda d: bool(d["interactions"]))
    assert app.state.store.list("interaction", pid)[0]["status"] == "interrupted"
    # Simulate a hard service exit that never got to its shutdown handler.
    record = app.state.store.list("interaction", pid)[0]
    app.state.store.update(record["id"], status="pending")
    with TestClient(create_app(tmp_path, FixtureRunner())) as client:
        detail = client.get(f"/api/projects/{pid}").json()
        assert detail["interactions"][0]["status"] == "interrupted"
        assert client.post(f"/api/projects/{pid}/interactions/{record['id']}/response", json={"response": {"answers": {}}}).status_code == 409


def test_secret_question_answer_reaches_native_without_plaintext_history(tmp_path):
    runner = AskingRunner(params={"questions": [{"id": "secret", "question": "Token", "isSecret": True}]})
    app = create_app(tmp_path, runner)
    with TestClient(app) as client:
        pid = create_project(client)
        client.post(f"/api/projects/{pid}/messages", json={"content": "Run"})
        detail = wait_detail(client, pid, lambda d: bool(d["interactions"]))
        iid = detail["interactions"][0]["id"]
        response = {"answers": {"secret": {"answers": ["test-sensitive-value"]}}}
        assert client.post(f"/api/projects/{pid}/interactions/{iid}/response", json={"response": response}).status_code == 200
        detail = wait_detail(client, pid, lambda d: d["project"]["status"] == "idle")
        assert runner.answers == [response]
        assert detail["interactions"][0]["response"]["answers"]["secret"]["answers"] == ["[redacted]"]
        assert "test-sensitive-value" not in str(app.state.store.list("interaction", pid))


@pytest.mark.parametrize("method,params,response", [
    ("item/commandExecution/requestApproval", {}, {"decision": "accept", "extra": "not-native"}),
    ("item/commandExecution/requestApproval", {"availableDecisions": ["decline"]}, {"decision": "accept"}),
    ("session/request_permission", {"options": [{"optionId": "one"}]}, {"outcome": {"outcome": "selected", "optionId": "invented"}}),
    ("session/request_permission", {}, {"outcome": {"outcome": "cancelled", "optionId": "one"}}),
    ("item/tool/requestUserInput", {"questions": [{"id": "q"}]}, {"answers": {"q": {"answers": "not-array"}}}),
])
def test_native_response_structure_is_validated(method, params, response):
    with pytest.raises(ValueError):
        validate_response(method, params, response)


@pytest.mark.parametrize("method,response", [
    ("execCommandApproval", {"decision": {"denied": {"rejection": "Please use the project workspace"}}}),
    ("item/commandExecution/requestApproval", {"decision": {"acceptWithExecpolicyAmendment": {"execpolicy_amendment": ["python"]}}}),
    ("item/commandExecution/requestApproval", {"decision": {"applyNetworkPolicyAmendment": {"network_policy_amendment": {"action": "allow", "host": "example.org"}}}}),
    ("item/permissions/requestApproval", {"permissions": {"network": {"enabled": True}}, "strictAutoReview": False}),
    ("mcpServer/elicitation/request", {"action": "decline"}),
])
def test_native_extended_response_envelopes_are_preserved(method, response):
    assert validate_response(method, {}, response) == response
