"""Vendor policy and ACP interoperability checks; no account or model calls."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from autoresearch.workbuddy_runner import AcpError, WorkBuddyClient, WorkBuddyRunner


FAKE_CLI = '''#!/usr/bin/env python3
import json,sys
def send(value): print(json.dumps(dict(jsonrpc="2.0", **value)),flush=True)
model="model-a"
def options():
 return [{"id":"model","category":"model","type":"select","currentValue":model,
          "options":[{"value":"model-a","name":"A"},{"value":"model-b","name":"B"}]}]
args=sys.argv[1:]
assert "--acp" in args and "--strict-mcp-config" not in args
assert "--dangerously-skip-permissions" not in args and "-y" not in args
assert args[args.index("--permission-mode")+1]=="default"
assert "--no-session-persistence" not in args
for line in sys.stdin:
 m=json.loads(line); method=m.get("method"); params=m.get("params",{}); result={}
 if method=="initialize": result={"protocolVersion":1,"agentInfo":{"name":"fixture","version":"test"}}
 elif method=="session/new":
  result={"sessionId":"new-workbuddy-session","configOptions":options(),
          "modes":{"currentModeId":"default","availableModes":[{"id":"default","name":"Default"}]}}
 elif method=="session/set_config_option":
  assert params["configId"]=="model" and params["value"]=="model-b"
  model=params["value"]; result={"configOptions":options()}
 elif method=="session/set_mode": assert params["modeId"]=="default"
 elif method=="session/prompt":
  assert model=="model-b"
  send({"method":"session/update","params":{"sessionId":"new-workbuddy-session",
        "update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"{\\"answer\\":\\"ok\\"}"}}}})
  result={"stopReason":"end_turn"}
 if "id" in m: send({"id":m["id"],"result":result})
'''


class WorkBuddyTests(unittest.IsolatedAsyncioTestCase):
    async def test_shell_expression_reaches_shared_sandbox_and_preserves_argv(self):
        async def record(event): pass
        client = WorkBuddyClient([], Path("."), {}, "worker", record)
        with patch("autoresearch.acp_transport.AcpClient._handle_request", new_callable=AsyncMock) as base:
            await client._handle_request({"id": 1, "method": "terminal/create",
                                          "params": {"command": "printf hello > result.txt"}})
            self.assertEqual(base.call_args.args[0]["params"],
                             {"command": "/bin/sh", "args": ["-c", "printf hello > result.txt"]})
            request = {"id": 2, "method": "terminal/create",
                       "params": {"command": "python3", "args": ["experiment.py"]}}
            await client._handle_request(request)
            self.assertEqual(base.call_args.args[0], request)

    async def test_unknown_provider_is_rejected_before_prompt(self):
        runner = WorkBuddyRunner(runtime={"agent": "workbuddy", "provider": "unverified"})
        with self.assertRaisesRegex(AcpError, "provider override"):
            await runner.configure_session(None, {}, "worker")

    def test_fetch_obeys_explicit_setting_for_all_roles(self):
        runner = WorkBuddyRunner(binary="codebuddy")
        async def record(event): pass
        for role, allow_web, expected in (("lead", True, True), ("reviewer", False, False),
                                          ("worker", True, True)):
            client = WorkBuddyClient(runner.cli_command(Path("."), role, allow_web),
                                     Path("."), {"AUTORESEARCH_ALLOW_WEB":"1" if allow_web else "0"}, role, record)
            self.assertEqual(client.permission({"toolCall": {"kind": "fetch"}}), expected)

    def test_native_capabilities_and_session_storage_preserved_without_permission_bypass(self):
        runner = WorkBuddyRunner(binary="codebuddy")
        for role in ("researcher", "lead", "worker", "reviewer"):
            command = runner.cli_command(Path("."), role, True)
            for flag in ("--dangerously-skip-permissions", "--tools", "--no-session-persistence", "--strict-mcp-config", "--settings"):
                self.assertNotIn(flag, command)
            self.assertEqual(command[command.index("--permission-mode") + 1], "default")

    def test_auth_and_native_settings_preserved_without_inherited_permission_bypass(self):
        with patch.dict(os.environ, {"CODEBUDDY_API_KEY": "test-only-credential",
                                     "CODEBUDDY_IS_SANDBOX": "1", "CODEBUDDY_PLUGIN_DIRS": "untrusted"}):
            env = WorkBuddyRunner().child_environment()
        self.assertEqual(env["CODEBUDDY_API_KEY"], "test-only-credential")
        self.assertNotIn("CODEBUDDY_IS_SANDBOX", env)
        self.assertEqual(env["CODEBUDDY_PLUGIN_DIRS"], "untrusted")
        self.assertNotIn("CODEBUDDY_CODE_DISABLE_BACKGROUND_TASKS", env)
        self.assertNotIn("CODEBUDDY_DISABLE_AUTO_MEMORY", env)

    async def test_directory_and_confirmed_model_drive_separate_session(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            binary = root / "codebuddy-fixture"
            binary.write_text(FAKE_CLI)
            binary.chmod(0o755)
            runner = WorkBuddyRunner(binary=str(binary), runtime={"agent": "workbuddy", "model": "model-b"}, request_timeout=2)
            status = await runner.status()
            self.assertTrue(status["ready"], status)
            self.assertEqual(status["default_model"], "model-a")
            self.assertFalse(status["model_verified"])
            events = []
            async def record(event): events.append(event)
            result = await runner.run(root, "Return the requested object", record, asyncio.Event(),
                                      role="reviewer", output_schema={"type": "object"})
            self.assertIsNone(result.error, result.error)
            self.assertEqual(json.loads(result.text), {"answer": "ok"})
            started = next(event for event in events if event["type"] == "started")
            self.assertEqual(started["payload"]["resolved_runtime"]["model"], "model-b")
            self.assertEqual(started["thread_id"], "new-workbuddy-session")
