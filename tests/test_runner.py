"""Protocol integration tests use a local fake CLI; no model or network calls."""

import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from autoresearch.runner import CodexRunner, infrastructure_failure
from autoresearch.activity import project_event


FAKE_CLI = r'''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
MODE = __MODE__
THREAD='thread-'+str(os.getpid())
LOG = Path(__LOG__)
if '--version' in sys.argv:
 print('codex-cli test-protocol-1'); sys.exit(0)
LOG.with_suffix('.pid').write_text(str(os.getpid()))
LOG.with_suffix('.env').write_text(json.dumps({key:os.environ.get(key) for key in [
 'CODEX_APP_TOOLS_PIPE_PATH','CODEX_INTERNAL_ORIGINATOR_OVERRIDE','CODEX_THREAD_ID',
 'CODEX_SESSION_ID','CODEX_TOOL_CALL_ID','CODEX_TASK_WORKSPACE_VERIFYING_IDENTITY',
 'CODEX_HOME','CODEX_SANDBOX','CODEX_PERMISSION_PROFILE','OPENAI_API_KEY','_']}))
def send(x): print(json.dumps(x),flush=True)
def event(method,params): send({'method':method,'params':params})
def finish(status='completed'):
 item={'id':'answer','type':'agentMessage','text':'{"decision":"go"}','phase':'final_answer'}
 event('item/completed',{'threadId':THREAD,'turnId':'turn-1','item':item})
 event('turn/completed',{'threadId':THREAD,'turn':{'id':'turn-1','items':[],'status':status}})
for line in sys.stdin:
 msg=json.loads(line)
 with LOG.open('a') as f: f.write(json.dumps(msg)+'\n')
 method=msg.get('method')
 if not method:
  if msg.get('id')==900: finish()
  continue
 if 'id' not in msg: continue
 rid=msg['id']
 if method=='initialize':
  if MODE=='handshake_hang': continue
  send({'id':rid,'result':{'userAgent':'test'}})
 elif method=='account/read':
  account=None if MODE=='signed_out' else {'type':'chatgpt','email':'private@example.test'}
  send({'id':rid,'result':{'account':account,'requiresOpenaiAuth':True}})
 elif method=='config/read':
  send({'id':rid,'result':{'config':{'mcp_servers':{'external':{}},'features':{'multi_agent':True},'plugins':{'example':{}}}}})
 elif method=='thread/start':
  if MODE=='rpc_error':
   send({'id':rid,'error':{'code':-32602,'message':'Invalid sandbox config'}})
  else: send({'id':rid,'result':{'thread':{'id':THREAD}}})
 elif method=='thread/resume':
  if MODE=='resume_missing':send({'id':rid,'error':{'code':-32600,'message':'thread not found'}})
  elif MODE=='resume_auth':send({'id':rid,'error':{'code':-32600,'message':'Authentication failed'}})
  else:
   THREAD=msg['params']['threadId']
   send({'id':rid,'result':{'thread':{'id':THREAD}}})
 elif method=='turn/start':
  if MODE=='eof': sys.exit(2)
  if MODE=='invalid_json': print('not json',flush=True); continue
  # Notifications deliberately arrive before the response to test buffering.
  event('item/agentMessage/delta',{'threadId':THREAD,'turnId':'turn-1','itemId':'answer','delta':'{"decision":'})
  send({'id':rid,'result':{'turn':{'id':'turn-1','items':[],'status':'inProgress'}}})
  if MODE in ('hang','ignore_interrupt'): continue
  if MODE=='approval':
   send({'id':900,'method':'item/commandExecution/requestApproval','params':{'command':'outside-project'}})
   event('turn/plan/updated',{'threadId':THREAD,'turnId':'turn-1','plan':[]}); continue
  if MODE=='user_input':
   send({'id':900,'method':'item/tool/requestUserInput','params':{'questions':[]}}); continue
  if MODE=='unknown_request':
   send({'id':900,'method':'example/unsupported','params':{}}); continue
  if MODE=='model_error':
   event('error',{'threadId':THREAD,'error':{'message':'Model unavailable'},'willRetry':False}); continue
  if MODE=='retry_then_success':
   event('error',{'threadId':THREAD,'turnId':'turn-1','error':{'message':'Connection interrupted'},'willRetry':True})
  if MODE=='error_unspecified':
   event('error',{'threadId':THREAD,'turnId':'turn-1','error':{'message':'Transient diagnostic'}})
  if MODE=='sandbox_failure':
   event('item/completed',{'threadId':THREAD,'turnId':'turn-1','item':{'type':'commandExecution','status':'failed','aggregatedOutput':'bwrap: No permissions to create a new namespace'}})
  if MODE=='mcp_approval_failure':
   event('item/completed',{'threadId':THREAD,'turnId':'turn-1','item':{'type':'mcpToolCall','status':'failed','error':{'message':'MCP tool call requires approval, but approval policy is never'}}})
  if MODE in ('sandbox_failure','mcp_approval_failure'):
   event('item/completed',{'threadId':THREAD,'turnId':'turn-1','item':{'id':'recovery-tool','type':'mcpToolCall','status':'completed','result':{'content':[{'type':'text','text':'Alternative tool completed successfully'}]}}})
  if MODE=='retry':
   print(json.dumps({'target':'codex_core::responses_retry','fields':{'retries':1,'max_retries':5,'sampling_error':'request timed out','secret':'must-not-leak'}}),file=sys.stderr,flush=True)
   continue
  event('item/started',{'threadId':THREAD,'turnId':'turn-1','item':{'type':'reasoning','id':'r','text':'internal'}})
  event('item/completed',{'threadId':THREAD,'turnId':'turn-1','item':{'type':'agentMessage','id':'comment','text':'Working...','phase':'commentary'}})
  event('thread/tokenUsage/updated',{'threadId':THREAD,'tokenUsage':{'total':{'totalTokens':10}}})
  finish()
 elif method=='turn/interrupt':
  if MODE=='ignore_interrupt': continue
  send({'id':rid,'result':{}}); finish('interrupted')
'''


class RunnerProtocolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="autoresearch-runner-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.events = []
        self.cancel = asyncio.Event()

    def runner(self, mode="success", **kwargs):
        self.log = self.root / (mode + ".jsonl")
        executable = self.root / ("codex-" + mode)
        executable.write_text(FAKE_CLI.replace("__MODE__", repr(mode)).replace("__LOG__", repr(str(self.log))))
        executable.chmod(0o700)
        return CodexRunner(binary=str(executable), request_timeout=1,
                           interrupt_grace_seconds=0.1, **kwargs)

    async def event(self, event):
        self.events.append(event)

    def requests(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def assert_reaped(self):
        pid = int(self.log.with_suffix(".pid").read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    async def test_streaming_final_text_schema_and_native_permissions(self):
        schema = {"type": "object", "properties": {"decision": {"type": "string"}},
                  "required": ["decision"], "additionalProperties": False}
        result = await self.runner().run(self.root, "Research this", self.event,
                                         self.cancel, output_schema=schema)
        self.assertIsNone(result.error)
        self.assertEqual(result.text, '{"decision":"go"}')
        self.assertTrue(result.thread_id.startswith("thread-"))
        self.assertEqual(result.turn_id, "turn-1")
        self.assertIn("assistant_delta", [x["type"] for x in self.events])
        self.assertIn("usage", [x["type"] for x in self.events])
        self.assertNotIn("internal", json.dumps(self.events))
        requests = {m.get("method"): m.get("params") for m in self.requests()}
        self.assertIn("initialized", requests)
        thread = requests["thread/start"]
        self.assertNotIn("approvalPolicy", thread)
        self.assertNotIn("sandbox", thread)
        # Native skills, project instructions, MCP and web defaults are inherited.
        self.assertEqual(thread["config"], {})
        turn = requests["turn/start"]
        self.assertEqual(turn["outputSchema"], schema)
        self.assertNotIn("effort", turn)
        self.assertNotIn("sandboxPolicy", turn)
        self.assertNotIn("approvalPolicy", turn)
        self.assert_reaped()

    async def test_no_session_id_starts_new_threads_and_roles_keep_workspace_capabilities(self):
        runner = self.runner()
        a = await runner.run(self.root, "Write", self.event, self.cancel)
        b = await runner.run(self.root, "Review", self.event, self.cancel, role="reviewer")
        self.assertNotEqual(a.thread_id, b.thread_id)
        requests = self.requests()
        self.assertEqual(len([x for x in requests if x.get("method") == "thread/start"]), 2)
        self.assertFalse(any(x.get("method") in {"thread/resume", "thread/fork"} for x in requests))
        last = [x for x in requests if x.get("method") == "turn/start"][-1]
        self.assertNotIn("sandboxPolicy", last["params"])
        threads = [x for x in requests if x.get("method") == "thread/start"]
        self.assertNotIn("web_search", threads[-1]["params"]["config"])

    async def test_existing_session_resumes_without_replaying_or_starting_a_new_thread(self):
        result = await self.runner().run(self.root, "Continue", self.event, self.cancel, thread_id="persisted-thread")
        self.assertIsNone(result.error)
        self.assertEqual(result.thread_id, "persisted-thread")
        self.assertEqual(result.session_continuity, "resumed")
        methods = [m.get("method") for m in self.requests()]
        self.assertIn("thread/resume", methods)
        self.assertNotIn("thread/start", methods)
        resume = next(m["params"] for m in self.requests() if m.get("method") == "thread/resume")
        self.assertTrue(resume["excludeTurns"])
        turn = next(m["params"] for m in self.requests() if m.get("method") == "turn/start")
        self.assertNotIn("outputSchema", turn)
        self.assertEqual(self.events[0]["type"], "session")

    async def test_only_explicit_missing_session_recreates(self):
        missing = await self.runner("resume_missing").run(self.root, "Continue", self.event, self.cancel, thread_id="old")
        self.assertIsNone(missing.error)
        self.assertEqual(missing.session_continuity, "recreated")
        self.assertTrue(any(m.get("method") == "thread/start" for m in self.requests()))
        failed = await self.runner("resume_auth").run(self.root, "Continue", self.event, self.cancel, thread_id="old")
        self.assertIn("Authentication", failed.error)
        self.assertFalse(any(m.get("method") in {"thread/start", "turn/start"} for m in self.requests()))

    def test_no_implicit_turn_timeout(self):
        self.assertIsNone(self.runner().timeout_seconds)

    async def test_status_never_starts_a_thread_or_exposes_account_identity(self):
        status = await self.runner().status()
        self.assertTrue(status["installed"])
        self.assertTrue(status["ready"])
        self.assertFalse(status["model_verified"])
        self.assertNotIn("private@example.test", json.dumps(status))
        self.assertFalse(any(x.get("method") in {"thread/start", "turn/start"} for x in self.requests()))
        self.assert_reaped()

    async def test_signed_out_status(self):
        status = await self.runner("signed_out").status()
        self.assertTrue(status["available"])
        self.assertFalse(status["ready"])
        self.assertIn("sign-in", status["error"])

    async def test_missing_binary(self):
        runner = CodexRunner(binary=str(self.root / "missing"))
        self.assertFalse((await runner.status())["installed"])
        result = await runner.run(self.root, "x", self.event, self.cancel)
        self.assertIsNotNone(result.error)

    async def test_cancel_interrupts_and_reaps_owned_process(self):
        runner = self.runner("hang")
        started = asyncio.Event()
        async def callback(event):
            await self.event(event)
            if event["type"] == "started": started.set()
        task = asyncio.create_task(runner.run(self.root, "x", callback, self.cancel))
        await asyncio.wait_for(started.wait(), 2)
        self.cancel.set()
        result = await asyncio.wait_for(task, 2)
        self.assertEqual(result.error, "cancelled")
        self.assertTrue(any(x.get("method") == "turn/interrupt" for x in self.requests()))
        self.assert_reaped()

    async def test_timeout_forces_cleanup_when_interrupt_is_ignored(self):
        result = await self.runner("ignore_interrupt", timeout_seconds=1).run(
            self.root, "x", self.event, self.cancel)
        self.assertEqual(result.error, "timeout")
        self.assertTrue(any(x.get("method") == "turn/interrupt" for x in self.requests()))
        self.assert_reaped()

    async def test_transport_failures_cannot_be_reported_as_success(self):
        for mode in ("eof", "invalid_json", "rpc_error"):
            with self.subTest(mode=mode):
                result = await self.runner(mode).run(self.root, "x", self.event, self.cancel)
                self.assertIsNotNone(result.error)
                self.assert_reaped()

    async def test_unhandled_interactions_are_visible_and_do_not_cancel_recovery(self):
        for mode, expected in (("approval", {"decision": "decline"}),
                               ("user_input", {"answers": {}}), ("unknown_request", None)):
            with self.subTest(mode=mode):
                result = await self.runner(mode).run(self.root, "x", self.event, self.cancel)
                self.assertIsNone(result.error)
                warning = [e for e in self.events if e["method"] == "runner/interactionUnavailable"][-1]
                self.assertTrue(warning["payload"]["requires_user_input"])
                self.assertEqual(warning["type"], "warning")
                if mode == "approval":
                    self.assertEqual(warning["payload"]["request"]["command"], "outside-project")
                replies = [x for x in self.requests() if x.get("id") == 900]
                self.assertEqual(len(replies), 1)
                if expected is not None:
                    self.assertEqual(replies[0]["result"], expected)
                else:
                    self.assertEqual(replies[0]["error"]["code"], -32601)
                self.assert_reaped()

    async def test_cancellation_during_handshake(self):
        task = asyncio.create_task(self.runner("handshake_hang").run(
            self.root, "x", self.event, self.cancel))
        for _ in range(100):
            if self.log.exists():
                break
            await asyncio.sleep(0.02)
        self.assertTrue(self.log.exists())
        self.cancel.set()
        result = await asyncio.wait_for(task, 1)
        self.assertEqual(result.error, "cancelled")
        self.assert_reaped()

    async def test_native_approval_waits_for_user_without_blocking_notifications(self):
        waiting = asyncio.Event()
        answer = asyncio.get_running_loop().create_future()
        async def callback(event):
            await self.event(event)
            if event["type"] == "interaction_request":
                waiting.set()
                return await answer
        task = asyncio.create_task(self.runner("approval").run(self.root, "x", callback, self.cancel))
        await asyncio.wait_for(waiting.wait(), 2)
        for _ in range(50):
            if any(e["method"] == "turn/plan/updated" for e in self.events):
                break
            await asyncio.sleep(.01)
        self.assertFalse(task.done())
        self.assertTrue(any(e["method"] == "turn/plan/updated" for e in self.events))
        self.assertFalse(any(m.get("id") == 900 for m in self.requests()))
        answer.set_result({"decision": "accept"})
        result = await asyncio.wait_for(task, 3)
        self.assertIsNone(result.error)
        self.assertEqual(next(m["result"] for m in self.requests() if m.get("id") == 900), {"decision": "accept"})

    async def test_cancel_releases_pending_user_input(self):
        waiting = asyncio.Event()
        answer = asyncio.get_running_loop().create_future()
        async def callback(event):
            if event["type"] == "interaction_request":
                waiting.set()
                return await answer
        task = asyncio.create_task(self.runner("user_input").run(self.root, "x", callback, self.cancel))
        await asyncio.wait_for(waiting.wait(), 2)
        self.cancel.set()
        result = await asyncio.wait_for(task, 3)
        self.assertEqual(result.error, "cancelled")
        self.assertTrue(answer.cancelled())
        self.assert_reaped()

    async def test_callback_failure_terminates_model_work(self):
        async def broken(event):
            raise RuntimeError("database unavailable")
        result = await self.runner("hang").run(self.root, "x", broken, self.cancel)
        self.assertEqual(result.error, "database unavailable")
        self.assert_reaped()

    async def test_pre_cancelled_request_never_launches_process(self):
        runner = self.runner()
        self.cancel.set()
        result = await runner.run(self.root, "x", self.event, self.cancel)
        self.assertEqual(result.error, "cancelled")
        self.assertFalse(self.log.exists())

    async def test_terminal_model_error_does_not_wait_for_turn_completion(self):
        result = await self.runner("model_error").run(self.root, "x", self.event, self.cancel)
        self.assertEqual(result.error, "Model unavailable")
        event = next(e for e in self.events if e["method"] == "error")
        self.assertEqual(event["type"], "error")
        self.assertEqual(project_event(event, self.root)["status"], "failed")
        self.assert_reaped()

    async def test_native_retry_preserves_diagnostic_without_showing_execution_failed(self):
        result = await self.runner("retry_then_success").run(self.root, "x", self.event, self.cancel)
        self.assertIsNone(result.error)
        event = next(e for e in self.events if e["method"] == "error")
        self.assertEqual(event["type"], "retrying")
        self.assertEqual(event["payload"]["error"]["message"], "Connection interrupted")
        self.assertTrue(event["payload"]["willRetry"])
        self.assertEqual(project_event(event, self.root)["status"], "running")
        self.assertFalse(any(e["type"] == "error" for e in self.events))
        self.assertIn("completed", [e["type"] for e in self.events])
        self.assert_reaped()

    async def test_unspecified_native_error_is_a_warning_until_a_terminal_result(self):
        result = await self.runner("error_unspecified").run(self.root, "x", self.event, self.cancel)
        self.assertIsNone(result.error)
        event = next(e for e in self.events if e["method"] == "error")
        self.assertEqual(event["type"], "warning")
        self.assertEqual(event["payload"]["error"]["message"], "Transient diagnostic")
        self.assertFalse(any(e["type"] == "error" for e in self.events))

    async def test_retry_diagnostics_preserve_cause_without_raw_stderr(self):
        result = await self.runner("retry", timeout_seconds=1.5).run(
            self.root, "x", self.event, self.cancel)
        self.assertEqual(result.error, "timeout: Codex model request timed out")
        self.assertIn("retrying", [x["type"] for x in self.events])
        self.assertNotIn("must-not-leak", json.dumps(self.events))
        self.assert_reaped()

    async def test_per_task_no_web_and_effort_override(self):
        result = await self.runner(reasoning_effort="low").run(
            self.root, "x", self.event, self.cancel, role="lead", allow_web=False)
        self.assertIsNone(result.error)
        requests = {m.get("method"): m.get("params") for m in self.requests()}
        self.assertEqual(requests["thread/start"]["config"]["web_search"], "disabled")
        self.assertEqual(requests["turn/start"]["effort"], "low")

    async def test_single_sandbox_tool_failure_allows_native_recovery(self):
        result = await self.runner("sandbox_failure").run(self.root, "x", self.event, self.cancel)
        self.assertIsNone(result.error)
        self.assertEqual(result.text, '{"decision":"go"}')
        failed = [e for e in self.events if e.get("payload", {}).get("item", {}).get("status") == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["payload"]["item"]["type"], "commandExecution")
        recovered = [e for e in self.events if e.get("payload", {}).get("item", {}).get("id") == "recovery-tool"]
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0]["payload"]["item"]["status"], "completed")
        self.assertIn("completed", [e["type"] for e in self.events])
        warnings = [e for e in self.events if e["type"] == "warning"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["payload"]["message"], "Local tool failed; agent may attempt another available method.")
        self.assertNotIn("error", [e["type"] for e in self.events])

    async def test_single_mcp_approval_failure_preserves_error_and_allows_another_tool(self):
        result = await self.runner("mcp_approval_failure").run(self.root, "x", self.event, self.cancel)
        self.assertIsNone(result.error)
        failed = [e for e in self.events if e.get("payload", {}).get("item", {}).get("status") == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertIn("requires approval", failed[0]["payload"]["item"]["error"]["message"])
        self.assertTrue(any(e.get("payload", {}).get("item", {}).get("id") == "recovery-tool" for e in self.events))
        self.assertIn("warning", [e["type"] for e in self.events])
        self.assertIn("completed", [e["type"] for e in self.events])
        self.assert_reaped()

    def test_reading_old_failure_logs_does_not_fail_a_new_run(self):
        old_error = "bwrap: No permissions to create a new namespace"
        for item in (
            {"type": "commandExecution", "status": "completed", "exitCode": 0,
             "aggregatedOutput": old_error},
            {"type": "mcpToolCall", "status": "completed",
             "result": {"content": [{"type": "text", "text": old_error}]}},
            {"type": "commandExecution", "status": "failed", "exitCode": 1,
             "command": "grep '" + old_error + "' logs.txt", "aggregatedOutput": ""},
        ):
            with self.subTest(item=item):
                self.assertFalse(infrastructure_failure(item))
        self.assertTrue(infrastructure_failure({"type": "mcpToolCall", "status": "failed",
            "result": {"content": [{"type": "text", "text": "Sandbox blocked: Landlock is unavailable"}]}}))

    async def test_managed_execution_keeps_native_readonly_policy(self):
        with patch.dict(os.environ, {"AUTORESEARCH_EXECUTION_BACKEND": "landlock"}), \
             patch("autoresearch.runner.execution_preflight", new_callable=AsyncMock, return_value={}) as probe:
            result = await self.runner().run(self.root, "x", self.event, self.cancel, role="worker")
        self.assertIsNone(result.error)
        probe.assert_awaited_once()
        requests = {m.get("method"): m.get("params") for m in self.requests()}
        thread = requests["thread/start"]
        self.assertEqual(thread["sandbox"], "read-only")
        self.assertFalse(thread["config"]["features.shell_tool"])
        self.assertNotIn("features", thread["config"])
        self.assertNotIn("mcp_servers", thread["config"])
        self.assertTrue(thread["config"]["mcp_servers.autoresearch"]["required"])
        self.assertEqual(thread["config"]["mcp_servers.autoresearch"]["tools"],
                         {name: {"approval_mode": "approve"} for name in ("execute", "job_status", "job_cancel", "job_list")})
        self.assertEqual(thread["config"]["mcp_servers.autoresearch"]["enabled_tools"], ["execute", "job_status", "job_cancel", "job_list"])
        self.assertEqual(thread["config"]["mcp_servers.autoresearch"]["args"][-1], "write")
        self.assertEqual(requests["turn/start"]["sandboxPolicy"]["type"], "readOnly")

    async def test_gpu_capability_reaches_agent_and_activity_without_exposing_credentials(self):
        execution = {"ready": True, "network": True, "gpu": True, "gpu_details": {
            "mode": "auto", "physical_present": True, "devices": ["/dev/nvidia4"],
            "driver": {"available": True, "device_count": 1},
            "framework": {"python": "/usr/local/bin/python3", "status": "available",
                          "cuda_available": True, "compute_ok": True}}}
        environment = {"AUTORESEARCH_EXECUTION_BACKEND": "landlock",
                       "AUTORESEARCH_SANDBOX_GPU": "auto", "CUDA_VISIBLE_DEVICES": "0",
                       "LD_LIBRARY_PATH": "/usr/local/nvidia/lib64",
                       "OPENAI_API_KEY": "fake-do-not-forward"}
        with patch.dict(os.environ, environment), patch("autoresearch.runner.execution_preflight",
                new_callable=AsyncMock, return_value=execution):
            result = await self.runner().run(self.root, "Use GPU", self.event, self.cancel)
        self.assertIsNone(result.error)
        thread = next(m["params"] for m in self.requests() if m.get("method") == "thread/start")
        self.assertIn(json.dumps(execution["gpu_details"]), thread["developerInstructions"])
        self.assertNotIn("GPU device access are unavailable", thread["developerInstructions"])
        self.assertIn("network capability measured in this executor: true", thread["developerInstructions"])
        self.assertNotIn("Command networking is unavailable", thread["developerInstructions"])
        child_env = thread["config"]["mcp_servers.autoresearch"]["env"]
        self.assertEqual(child_env["CUDA_VISIBLE_DEVICES"], "0")
        self.assertEqual(child_env["LD_LIBRARY_PATH"], environment["LD_LIBRARY_PATH"])
        self.assertEqual(child_env["AUTORESEARCH_SANDBOX_GPU"], "auto")
        self.assertNotIn("OPENAI_API_KEY", child_env)
        self.assertEqual(next(e["payload"]["execution"] for e in self.events if e["type"] == "started"), execution)

    async def test_missing_gpu_framework_preserves_cpu_readiness(self):
        execution = {"ready": True, "gpu": True, "gpu_details": {
            "physical_present": True, "driver": {"available": True, "device_count": 1},
            "framework": {"status": "not_installed", "cuda_available": False, "compute_ok": False}}}
        with patch.dict(os.environ, {"AUTORESEARCH_EXECUTION_BACKEND": "landlock"}), \
             patch("autoresearch.runner.execution_preflight", new_callable=AsyncMock, return_value=execution):
            status = await self.runner().status()
        self.assertTrue(status["ready"])
        self.assertEqual(status["execution"], execution)

    async def test_failed_execution_probe_is_not_ready(self):
        with patch.dict(os.environ, {"AUTORESEARCH_EXECUTION_BACKEND": "landlock"}), \
             patch("autoresearch.runner.execution_preflight", new_callable=AsyncMock,
                   side_effect=RuntimeError("Execution sandbox unavailable")):
            status = await self.runner().status()
        self.assertTrue(status["logged_in"])
        self.assertFalse(status["ready"])
        self.assertIn("sandbox unavailable", status["error"])

    async def test_host_chat_bridge_is_not_inherited_and_auth_sandbox_are_preserved(self):
        removed = {key: "host-only" for key in (
            "CODEX_APP_TOOLS_PIPE_PATH", "CODEX_INTERNAL_ORIGINATOR_OVERRIDE",
            "CODEX_THREAD_ID", "CODEX_SESSION_ID", "CODEX_TOOL_CALL_ID",
            "CODEX_TASK_WORKSPACE_VERIFYING_IDENTITY")}
        # Python preserves invalid POSIX environment bytes via surrogateescape;
        # Codex's Rust environment iterator otherwise panics on this shell value.
        removed["_"] = "/project/invalid-\udc83\udcb1/.venv/bin/python"
        preserved = {"CODEX_HOME": str(self.root / "test-codex-home"),
                     "CODEX_SANDBOX": "test-sandbox-marker",
                     "CODEX_PERMISSION_PROFILE": "test-profile",
                     "OPENAI_API_KEY": "fake-test-key-not-a-credential"}
        with patch.dict(os.environ, {**removed, **preserved}):
            result = await self.runner().run(self.root, "x", self.event, self.cancel)
            self.assertIsNone(result.error)
            child = json.loads(self.log.with_suffix(".env").read_text())
            self.assertTrue(all(child[key] is None for key in removed))
            self.assertEqual({key: child[key] for key in preserved}, preserved)
            self.assertEqual({key: os.environ[key] for key in removed}, removed)


if __name__ == "__main__":
    unittest.main()
