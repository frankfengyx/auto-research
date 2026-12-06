"""Public activity projection: protocol fixtures, no accounts or model calls."""
import asyncio
import json
from pathlib import Path
import shlex
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import httpx

from autoresearch.activity import ActivityProjection, READ_BYTES, SNAPSHOT_VERSION, project_event
from autoresearch.app import create_app
from autoresearch.store import now
from autoresearch.persistent_jobs import JobStore


def event(item, complete=True):
    return {"at": "2026-12-06T00:00:00+00:00", "type": "activity",
            "method": "item/completed" if complete else "item/started", "payload": {"item": item}}


class ActivityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="activity-api-")
        self.addCleanup(self.temp.cleanup)
        self.app = create_app(Path(self.temp.name))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(self.app), base_url="http://testserver")
        self.addAsyncCleanup(self.client.aclose)
        self.pid = (await self.client.post("/api/projects", json={"name": "Activity fixture"})).json()["id"]
        self.store = self.app.state.store
        self.projector = self.app.state.engine.activity
        self.rid = "run_activity_fixture"
        self.store.put("run", {"id": self.rid, "project_id": self.pid, "role": "worker", "stage": "pilot",
            "status": "running", "created_at": now(), "finished_at": None})
        self.root = self.store.project_dir(self.pid)
        self.log = self.store.safe_path(self.pid, f"logs/{self.rid}.jsonl")
        self.log.parent.mkdir(exist_ok=True)
        self.url = f"/api/projects/{self.pid}/runs/{self.rid}/activity"

    def write(self, events):
        self.log.write_text("".join(json.dumps(e) + "\n" for e in events))

    async def response(self):
        result = await self.client.get(self.url)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    async def test_live_upsert_status_and_no_raw_output_or_error_word_false_positive(self):
        start = event({"type": "mcpToolCall", "id": "call-1", "server": "autoresearch", "tool": "execute",
                       "status": "inProgress", "arguments": {"command": "cat prior.log"}}, False)
        complete = event({**start["payload"]["item"], "status": "completed", "result": {"content": [
            {"type": "text", "text": json.dumps({"output": "bwrap: no permissions PRIVATE_OUTPUT", "exitStatus": {"exitCode": 0}})}]}})
        for index, record in enumerate((start, complete)):
            self.projector.publish(self.pid, self.rid, record, index + 1)
        data = await self.response()
        self.assertEqual(data["source"], "live")
        command = data["items"][1]
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(command["status"], "completed")
        self.assertEqual(command["label"], "Read file")
        self.assertEqual(command["exit_code"], 0)
        self.assertIn("started_at", command)
        self.assertIn("finished_at", command)
        self.assertNotIn("PRIVATE_OUTPUT", json.dumps(data))

    async def test_long_command_rpc_completion_does_not_claim_job_completed(self):
        start = event({"type": "mcpToolCall", "id": "launch", "server": "autoresearch", "tool": "execute",
                       "arguments": {"command": "python3 experiment.py"}}, False)
        def receipt(ident, tool, status, code=None):
            return event({"type": "mcpToolCall", "id": ident, "server": "autoresearch", "tool": tool,
                          "result": {"content": [{"type": "text", "text": json.dumps({"job_id": "job_example",
                            "status": status, "exitStatus": {"exitCode": code}})}]}})
        for item in (start, receipt("launch", "execute", "running")):
            self.projector.publish(self.pid, self.rid, item, 1)
        data = await self.response()
        assert len(data["items"]) == 2
        assert data["items"][1]["status"] == "running"
        self.projector.publish(self.pid, self.rid, receipt("poll", "job_status", "completed", 0), 2)
        data = await self.response()
        assert len(data["items"]) == 2
        assert data["items"][1]["status"] == "completed"
        assert data["items"][1]["command"] == "python3 experiment.py"

    async def test_completed_turn_keeps_live_managed_job_and_refreshes_until_completion(self):
        jobs = JobStore(self.root)
        script = "import time; time.sleep(1); print('real local job result')"
        command = f"{shlex.quote(sys.executable)} -c {shlex.quote(script)}"
        job_id = await jobs.start(command, True, None)
        try:
            record = event({"type": "mcpToolCall", "id": "launch", "server": "autoresearch", "tool": "execute",
                            "arguments": {"command": command}, "result": {"content": [{"type": "text", "text": json.dumps({
                                "job_id": job_id, "status": "running"})}]}})
            self.write([record])
            self.store.update(self.rid, status="completed", finished_at=now())
            first = await self.response()
            item = next(item for item in first["items"] if item["id"] == "job:" + job_id)
            assert first["items"][0]["status"] == "completed"
            assert item["status"] == "running" and "finished_at" not in item
            terminal = await jobs.snapshot(job_id, 5)
            assert terminal["status"] == "completed" and "real local job result" in terminal["output"]
            second = await self.response()
            item = next(item for item in second["items"] if item["id"] == "job:" + job_id)
            assert item["status"] == "completed" and item["exit_code"] == 0
            assert item["status_source"] == "managed_job_registry"
            assert json.loads(self.log.read_text())["payload"]["item"]["result"]["content"][0]["text"] == record["payload"]["item"]["result"]["content"][0]["text"]
            snapshot = json.loads(self.store.safe_path(self.pid, f"logs/{self.rid}-activity.json").read_text())
            assert next(item for item in snapshot["items"] if item["id"] == "job:" + job_id)["status"] == "running"
        finally:
            await jobs.cancel(job_id)

    async def test_unknown_managed_job_is_not_reported_as_success(self):
        job_id = "job_" + "f" * 32
        self.write([event({"type": "mcpToolCall", "id": "launch", "server": "autoresearch", "tool": "execute",
                          "result": {"content": [{"type": "text", "text": json.dumps({"job_id": job_id, "status": "completed"})}]}})])
        self.store.update(self.rid, status="completed", finished_at=now())
        data = await self.response()
        item = next(item for item in data["items"] if item["id"] == "job:" + job_id)
        assert item["status"] == "interrupted" and "could not be confirmed" in item["detail"]
        assert "exit_code" not in item

    async def test_lost_supervisor_clears_old_exit_claim_without_editing_history(self):
        job_id = "job_" + "a" * 32
        self.write([event({"type": "mcpToolCall", "id": "launch", "server": "autoresearch", "tool": "execute",
                          "result": {"content": [{"type": "text", "text": json.dumps({"job_id": job_id,
                            "status": "completed", "exitStatus": {"exitCode": 0}})}]}})])
        self.store.update(self.rid, status="completed", finished_at=now())
        unknown = {"status": "interrupted", "exit_code": None, "error": "Supervisor missing; outcome unknown"}
        with patch("autoresearch.persistent_jobs.JobStore.read", return_value=unknown):
            data = await self.response()
        item = next(item for item in data["items"] if item["id"] == "job:" + job_id)
        assert item["status"] == "interrupted" and "outcome unknown" in item["detail"]
        assert "exit_code" not in item and "finished_at" not in item
        saved = json.loads(self.log.read_text())["payload"]["item"]["result"]["content"][0]["text"]
        assert json.loads(saved)["status"] == "completed"

    async def test_hidden_reasoning_final_json_deltas_and_credentials_are_not_public(self):
        secret = "TEST_CREDENTIAL_123"
        command = f'OPENAI_API_KEY="{secret}" python3 {self.root}/workspace/test.py --password {secret} /root/private/file https://user:{secret}@example.com/test?token={secret}'
        records = [
            event({"type": "reasoning", "id": "r", "summary": ["HIDDEN_THOUGHT"]}),
            event({"type": "agentMessage", "id": "f", "phase": "final_answer", "text": '{"summary":"RAW_FINAL_JSON"}'}),
            event({"type": "agentMessage", "id": "missing", "text": "MISSING_PHASE"}),
            event({"type": "agentMessage", "id": "j", "phase": "commentary", "text": '{"summary":"COMMENTARY_JSON"}'}),
            {"type": "assistant_delta", "delta": "RAW_DELTA"},
            {"type": "completed", "method": "turn/completed", "payload": {"turn": {"items": [{"type": "reasoning", "text": "HIDDEN_TURN"}]}}},
            event({"type": "agentMessage", "id": "c", "phase": "commentary", "text": "Checking available files."}),
            event({"type": "commandExecution", "id": "cmd", "command": command, "exitCode": 0}),
        ]
        self.write(records)
        text = json.dumps(await self.response())
        for hidden in ("HIDDEN_THOUGHT", "RAW_FINAL_JSON", "MISSING_PHASE", "COMMENTARY_JSON", "RAW_DELTA", "HIDDEN_TURN", secret, "/root/private", str(self.root)):
            self.assertNotIn(hidden, text)
        self.assertIn("Checking available files", text)
        self.assertIn("project/workspace/test.py", text)
        self.assertIn("https://example.com/test", text)

    async def test_cross_project_missing_run_and_missing_log(self):
        other = (await self.client.post("/api/projects", json={"name": "Other"})).json()["id"]
        self.assertEqual((await self.client.get(f"/api/projects/{other}/runs/{self.rid}/activity")).status_code, 404)
        self.assertEqual((await self.client.get(f"/api/projects/{self.pid}/runs/missing/activity")).status_code, 404)
        self.assertEqual((await self.response())["items"], [])
        self.assertEqual((await self.response())["source"], "empty")

    async def test_terminal_state_never_marks_missing_tool_receipt_completed(self):
        self.write([event({"type": "commandExecution", "id": "unfinished", "command": "python3 job.py"}, False)])
        for status, expected in (("cancelled", "cancelled"), ("interrupted", "interrupted"), ("failed", "interrupted"), ("completed", "interrupted")):
            with self.subTest(status=status):
                self.store.update(self.rid, status=status, finished_at=now())
                data = await self.response()
                self.assertEqual(data["items"][0]["status"], status)
                self.assertEqual(data["items"][1]["status"], expected)

    async def test_snapshot_bounds_and_tokens_do_not_write_snapshot(self):
        with patch("autoresearch.activity.atomic_text", wraps=__import__("autoresearch.activity", fromlist=["atomic_text"]).atomic_text) as write:
            for index in range(1000):
                self.projector.publish(self.pid, self.rid, {"type": "assistant_delta", "delta": "secret"}, index)
            self.assertEqual(write.call_count, 0)
            for index in range(85):
                self.projector.publish(self.pid, self.rid, event({"type": "commandExecution", "id": str(index), "command": "x" * 2000, "exitCode": 0}), index)
        data = await self.response()
        self.assertLessEqual(len(data["items"]), 64)
        self.assertLess(len(json.dumps(data, ensure_ascii=False).encode()), 64 * 1024)
        self.assertTrue(data["truncated"])

    async def test_history_is_incremental_bounded_cached_and_off_event_loop(self):
        records = [event({"type": "commandExecution", "id": "first", "command": "echo first", "exitCode": 0})]
        records += [{"type": "assistant_delta", "delta": "x" * 3000} for _ in range(400)]
        records += [event({"type": "commandExecution", "id": "last", "command": "echo last", "exitCode": 0})]
        self.write(records)
        original = Path.open
        reads = []
        loop_thread = threading.get_ident()
        class SlowRead:
            def __init__(self, stream): self.stream = stream
            def __enter__(self): return self
            def __exit__(self, *args): self.stream.close()
            def seek(self, *args): return self.stream.seek(*args)
            def read(self, size=-1):
                reads.append((size, threading.get_ident()))
                time.sleep(.1)
                return self.stream.read(size)
        def opened(path, *args, **kwargs):
            stream = original(path, *args, **kwargs)
            return SlowRead(stream) if path == self.log and args and args[0] == "rb" else stream
        with patch.object(Path, "open", opened):
            request = asyncio.create_task(self.client.get(self.url))
            await asyncio.sleep(.03)
            self.assertFalse(request.done())
            self.assertEqual((await self.client.get("/api/health")).status_code, 200)
            data = (await request).json()
            self.assertTrue(data["catching_up"])
            for _ in range(5):
                data = await self.response()
                if not data["catching_up"]: break
            self.assertIn("echo last", json.dumps(data))
            previous_reads = len(reads)
            await self.response()
            self.assertEqual(len(reads), previous_reads)
        self.assertTrue(all(size == READ_BYTES and thread != loop_thread for size, thread in reads))
        # A restarted projection resumes from the stored byte cursor.
        fresh = ActivityProjection(self.store)
        with patch.object(Path, "open", opened):
            previous_reads = len(reads)
            fresh.get(self.pid, self.rid)
            self.assertEqual(len(reads), previous_reads)

    async def test_acp_search_is_not_claimed_as_web_and_thoughts_are_hidden(self):
        events = [
            {"type": "activity", "method": "session/update", "payload": {"sessionUpdate": "tool_call", "toolCallId": "a", "kind": "search", "title": "Search local sources", "status": "in_progress"}},
            {"type": "activity", "method": "session/update", "payload": {"sessionUpdate": "tool_call_update", "toolCallId": "a", "status": "completed"}},
            {"type": "activity", "method": "session/update", "payload": {"sessionUpdate": "tool_call", "toolCallId": "b", "kind": "think", "title": "PRIVATE_THOUGHT"}},
            {"type": "activity", "method": "session/update", "payload": {"sessionUpdate": "tool_call_update", "toolCallId": "b", "status": "completed", "title": "PRIVATE_THOUGHT_UPDATE"}},
        ]
        self.write(events)
        data = await self.response()
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["items"][1]["kind"], "tool")
        self.assertEqual(data["items"][1]["status"], "completed")
        self.assertEqual(data["items"][1]["label"], "Search local sources")
        self.assertNotIn("PRIVATE_THOUGHT", json.dumps(data))

    async def test_recovered_partial_tail_and_oversized_line_do_not_poll_forever(self):
        self.store.update(self.rid, status="interrupted", finished_at=now())
        self.log.write_bytes(b'{"type":"assistant_delta","delta":"' + b'x' * (READ_BYTES + 50) + b'"}\n' +
                             (json.dumps(event({"type": "commandExecution", "id": "safe", "command": "echo safe", "exitCode": 0})) + '\n').encode() +
                             b'{"unfinished":')
        for _ in range(5):
            data = await self.response()
            if not data["catching_up"]: break
        self.assertFalse(data["catching_up"])
        self.assertTrue(data["truncated"])
        self.assertIn("echo safe", json.dumps(data))
        self.assertNotIn("unfinished", json.dumps(data))

    async def test_retry_completion_and_acp_partial_updates_keep_truthful_status_and_kind(self):
        self.write([
            {"type": "retrying", "payload": {"retry": 2}},
            {"type": "activity", "method": "session/update", "payload": {"sessionUpdate": "tool_call", "toolCallId": "file", "kind": "read", "title": "Reading report", "status": "in_progress"}},
            {"type": "activity", "method": "session/update", "payload": {"sessionUpdate": "tool_call_update", "toolCallId": "file", "title": "Read report", "status": "completed"}},
            {"type": "retrying", "payload": {"retry": 3}},
            {"type": "assistant_delta", "delta": "hidden final response"},
        ])
        self.store.update(self.rid, status="completed", finished_at=now())
        data = await self.response()
        retry = next(i for i in data["items"] if i["kind"] == "retry")
        self.assertEqual(retry["status"], "completed")
        file = next(i for i in data["items"] if i["label"] == "Read report")
        self.assertEqual(file["kind"], "file")
        self.assertEqual(file["status"], "completed")

    async def test_old_retry_error_logs_rebuild_stale_projection_without_changing_evidence(self):
        self.write([
            {"type": "error", "method": "error", "payload": {"willRetry": True, "retry": 2}},
            event({"type": "commandExecution", "id": "recovered", "command": "echo recovered", "exitCode": 0}),
        ])
        original = self.log.read_bytes()
        self.store.update(self.rid, status="completed", finished_at=now())
        previous_run = self.store.get(self.rid, "run")
        snapshot = self.store.safe_path(self.pid, f"logs/{self.rid}-activity.json")
        snapshot.write_text(json.dumps({"version": 1, "cursor": len(original), "truncated": False,
            "updated_at": now(), "skip_line": False,
            "items": [{"id": "run-error", "kind": "stage", "status": "failed", "label": "Execution error"}]}))
        data = await self.response()
        assert data["source"] == "history" and not data["catching_up"]
        assert not any(item["status"] == "failed" for item in data["items"])
        assert next(item for item in data["items"] if item["kind"] == "retry")["status"] == "completed"
        assert json.loads(snapshot.read_text())["version"] == SNAPSHOT_VERSION
        assert self.log.read_bytes() == original
        assert self.store.get(self.rid, "run") == previous_run

    async def test_only_explicit_will_retry_errors_are_projected_as_retries(self):
        for flag, kind, status in [(True, "retry", "running"), (False, "stage", "failed"),
                                   (None, "stage", "failed"), ("true", "stage", "failed")]:
            item = project_event({"type": "error", "payload": {"willRetry": flag}}, self.root)
            assert item["kind"] == kind and item["status"] == status


if __name__ == "__main__":
    unittest.main()
