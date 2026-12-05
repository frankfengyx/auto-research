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
assert "--acp" in args and "--strict-mcp-config" in args
assert "--dangerously-skip-permissions" not in args and "-y" not in args
assert args[args.index("--permission-mode")+1]=="default"
assert json.loads(args[args.index("--settings")+1])["disableAllHooks"] is True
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

    def test_fetch_is_limited_to_enabled_research_roles(self):
        runner = WorkBuddyRunner(binary="codebuddy")
        async def record(event): pass
        for role, allow_web, expected in (("lead", True, True), ("reviewer", False, False),
                                          ("worker", True, False)):
            client = WorkBuddyClient(runner.cli_command(Path("."), role, allow_web),
                                     Path("."), {}, role, record)
            self.assertEqual(client.permission({"toolCall": {"kind": "fetch"}}), expected)

    def test_role_tool_allowlists_and_no_permission_bypass(self):
        runner = WorkBuddyRunner(binary="codebuddy")
        lead = runner.cli_command(Path("."), "lead", True)
        worker = runner.cli_command(Path("."), "worker", False)
        reviewer = runner.cli_command(Path("."), "reviewer", False)
        def toolset(command):
            return set(command[command.index("--tools") + 1].split(","))
        self.assertEqual(toolset(lead), {"Read", "Glob", "Grep", "WebSearch", "WebFetch"})
        self.assertEqual(toolset(worker), {"Read", "Glob", "Grep", "Edit", "Write", "Bash"})
        self.assertEqual(toolset(reviewer), {"Read", "Glob", "Grep"})
        for command in (lead, worker, reviewer):
            self.assertNotIn("--dangerously-skip-permissions", command)
            self.assertEqual(command[command.index("--setting-sources") + 1], "user")
            self.assertEqual(json.loads(command[command.index("--mcp-config") + 1]), {"mcpServers": {}})

    def test_auth_environment_preserved_without_inherited_bypass_or_plugins(self):
        with patch.dict(os.environ, {"CODEBUDDY_API_KEY": "test-only-credential",
                                     "CODEBUDDY_IS_SANDBOX": "1", "CODEBUDDY_PLUGIN_DIRS": "untrusted"}):
            env = WorkBuddyRunner().child_environment()
        self.assertEqual(env["CODEBUDDY_API_KEY"], "test-only-credential")
        self.assertNotIn("CODEBUDDY_IS_SANDBOX", env)
        self.assertNotIn("CODEBUDDY_PLUGIN_DIRS", env)
        self.assertEqual(env["CODEBUDDY_CODE_DISABLE_BACKGROUND_TASKS"], "1")
        self.assertEqual(env["CODEBUDDY_DISABLE_AUTO_MEMORY"], "1")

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
