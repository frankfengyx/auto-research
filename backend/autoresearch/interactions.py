"""Forward native agent questions and approvals without inventing workflow gates."""
from __future__ import annotations

import asyncio
from copy import deepcopy

from .store import Store, now, uid


APPROVALS = {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}
LEGACY_APPROVALS = {"execCommandApproval", "applyPatchApproval"}
SUPPORTED_METHODS = APPROVALS | LEGACY_APPROVALS | {
    "item/tool/requestUserInput", "item/permissions/requestApproval",
    "mcpServer/elicitation/request", "session/request_permission",
}


def _keys(value, allowed, required=()):
    if not isinstance(value, dict) or set(value) - set(allowed) or not set(required) <= set(value):
        raise ValueError("Invalid native response structure")


def _strings(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _decision(method: str, params: dict, value) -> None:
    advertised = params.get("availableDecisions")
    if advertised:
        if value not in advertised:
            raise ValueError("Decision was not offered by the native agent")
        return
    choices = {"accept", "acceptForSession", "decline", "cancel"} if method in APPROVALS else {
        "approved", "approved_for_session", "approved_mcp_policy_amendment", "timed_out", "abort"}
    if isinstance(value, str) and value in choices:
        return
    if method == "item/fileChange/requestApproval" or not isinstance(value, dict) or len(value) != 1:
        raise ValueError("Invalid native approval decision")
    key, body = next(iter(value.items()))
    if method in LEGACY_APPROVALS and key == "denied":
        _keys(body, {"rejection"}, {"rejection"})
        if not isinstance(body["rejection"], str):
            raise ValueError("Native rejection must be text")
        return
    exec_key = "approved_execpolicy_amendment" if method in LEGACY_APPROVALS else "acceptWithExecpolicyAmendment"
    network_key = "network_policy_amendment" if method in LEGACY_APPROVALS else "applyNetworkPolicyAmendment"
    if key == exec_key:
        argument = "proposed_execpolicy_amendment" if method in LEGACY_APPROVALS else "execpolicy_amendment"
        _keys(body, {argument}, {argument})
        if not _strings(body[argument]):
            raise ValueError("Native command policy must be an array of strings")
    elif key == network_key:
        _keys(body, {"network_policy_amendment"}, {"network_policy_amendment"})
        rule = body["network_policy_amendment"]
        _keys(rule, {"action", "host"}, {"action", "host"})
        if rule["action"] not in ("allow", "deny") or not isinstance(rule["host"], str):
            raise ValueError("Invalid native network policy amendment")
    else:
        raise ValueError("Invalid native approval decision")


def validate_response(method: str, params: dict, response: dict) -> dict:
    """Accept only the native method's response envelope; native validates content."""
    if method in APPROVALS | LEGACY_APPROVALS:
        _keys(response, {"decision"}, {"decision"})
        _decision(method, params, response["decision"])
    elif method == "item/tool/requestUserInput":
        _keys(response, {"answers"}, {"answers"})
        answers = response["answers"]
        questions = {q["id"]: q for q in params.get("questions", []) if isinstance(q, dict) and isinstance(q.get("id"), str)}
        if not isinstance(answers, dict) or set(answers) - questions.keys():
            raise ValueError("Answers must refer to the native question IDs")
        for answer in answers.values():
            _keys(answer, {"answers"}, {"answers"})
            if not _strings(answer["answers"]):
                raise ValueError("Native answers must be arrays of strings")
    elif method == "session/request_permission":
        _keys(response, {"outcome"}, {"outcome"})
        outcome = response["outcome"]
        _keys(outcome, {"outcome", "optionId"}, {"outcome"})
        if outcome["outcome"] == "cancelled":
            if "optionId" in outcome:
                raise ValueError("A cancelled permission request cannot select an option")
        elif outcome["outcome"] == "selected":
            options = {option.get("optionId") for option in params.get("options", []) if isinstance(option, dict)}
            if not isinstance(outcome.get("optionId"), str) or outcome["optionId"] not in options:
                raise ValueError("Permission option was not offered by the native agent")
        else:
            raise ValueError("Invalid native permission outcome")
    elif method == "mcpServer/elicitation/request":
        _keys(response, {"action", "content", "_meta"}, {"action"})
        if response["action"] not in ("accept", "decline", "cancel"):
            raise ValueError("Invalid elicitation action")
    elif method == "item/permissions/requestApproval":
        _keys(response, {"permissions", "scope", "strictAutoReview"}, {"permissions"})
        if not isinstance(response["permissions"], dict) or response.get("scope", "turn") not in ("turn", "session"):
            raise ValueError("Invalid native permission grant")
        if response.get("strictAutoReview") is not None and not isinstance(response["strictAutoReview"], bool):
            raise ValueError("Native strictAutoReview must be a boolean")
        _keys(response["permissions"], {"fileSystem", "network"})
        for key, permission in response["permissions"].items():
            if permission is not None and not isinstance(permission, dict):
                raise ValueError("Native permission profiles must be objects")
    else:
        raise ValueError(f"Unsupported native interaction method: {method}")
    return deepcopy(response)


class InteractionBroker:
    def __init__(self, store: Store):
        self.store = store
        self.pending: dict[str, tuple[str, asyncio.Future]] = {}

    def recover(self) -> None:
        for record in self.store.list("interaction"):
            if record["status"] == "pending":
                self.store.update(record["id"], status="interrupted", resolved_at=now(),
                                  reason="The native session ended before this request was answered")

    async def request(self, pid: str, run_id: str, agent: str, event: dict) -> dict:
        method, params = event.get("method"), event.get("params") or {}
        if method not in SUPPORTED_METHODS or not isinstance(params, dict):
            raise ValueError("Unsupported native interaction request")
        ident = uid("interaction")
        future = asyncio.get_running_loop().create_future()
        self.store.put("interaction", {"id": ident, "project_id": pid, "run_id": run_id,
            "agent": agent, "request_id": str(event.get("request_id", "")), "method": method,
            "params": deepcopy(params), "status": "pending", "created_at": now()})
        self.pending[ident] = (pid, future)
        self.store.event(pid, "interaction_requested", "Native agent requested user input",
                         run_id=run_id, interaction_id=ident, method=method)
        try:
            return await future
        finally:
            self.pending.pop(ident, None)
            if self.store.get(ident, "interaction")["status"] == "pending":
                self.store.update(ident, status="cancelled", resolved_at=now(),
                                  reason="The native request closed before an answer was submitted")

    def respond(self, pid: str, ident: str, response: dict) -> dict:
        record = self.store.get(ident, "interaction")
        if record["project_id"] != pid:
            raise KeyError(ident)
        pending = self.pending.get(ident)
        if record["status"] != "pending" or not pending or pending[1].done():
            raise RuntimeError("This native request is no longer awaiting an answer")
        validated = validate_response(record["method"], record["params"], response)
        saved = deepcopy(validated)
        if record["method"] == "item/tool/requestUserInput":
            for question in record["params"].get("questions", []):
                if question.get("isSecret") and question.get("id") in saved["answers"]:
                    saved["answers"][question["id"]] = {"answers": ["[redacted]"]}
        elif record["method"] == "mcpServer/elicitation/request" and isinstance(saved.get("content"), dict):
            properties = (record["params"].get("requestedSchema") or {}).get("properties") or {}
            for key, schema in properties.items():
                if isinstance(schema, dict) and (schema.get("writeOnly") or schema.get("format") == "password") and key in saved["content"]:
                    saved["content"][key] = "[redacted]"
        result = self.store.update(ident, status="answered", response=saved, resolved_at=now())
        self.store.event(pid, "interaction_answered", "User answered the native agent request",
                         run_id=record["run_id"], interaction_id=ident)
        pending[1].set_result(validated)
        return result

    def cancel_project(self, pid: str, status: str = "cancelled") -> None:
        for ident, (project_id, future) in list(self.pending.items()):
            if project_id == pid and not future.done():
                self.store.update(ident, status=status, resolved_at=now(),
                                  reason="The native session was interrupted")
                future.cancel()

    def cancel_all(self, status: str = "interrupted") -> None:
        for pid in {pid for pid, _ in self.pending.values()}:
            self.cancel_project(pid, status)
