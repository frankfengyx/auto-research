"""Real local subprocess/ACP/sandbox checks; no model requests or user accounts."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from autoresearch.acp_transport import (AcpClient, AcpRunner, check_foreground,
    safe_error, sandbox_backend, start_terminal, write_workspace_text)
from autoresearch.external_runners import KimiRunner, QwenRunner


FAKE = r'''#!__PYTHON__
import json,os,subprocess,sys
from pathlib import Path
MODE=__MODE__
ROOT=Path(__ROOT__)
LOG=ROOT/'protocol.jsonl'
selected='provider/default'; effort='medium'
def send(value): print(json.dumps({'jsonrpc':'2.0',**value}),flush=True)
def options(): return [
 {'id':'model','category':'model','currentValue':selected,'options':[
  {'value':'provider/default','name':'Default'},{'value':'provider/alternate','name':'Alternate'}]},
 {'id':'thinking','category':'thought_level','currentValue':effort,'options':[
  {'value':'low','name':'Low'},{'value':'medium','name':'Medium'},{'value':'high','name':'High'}]},
 {'id':'mode','category':'mode','currentValue':'default','options':[{'value':'default','name':'Manual'}]}]
def finish():
 text='plain invalid response' if MODE=='invalid' else '{"answer":"ok"}'
 send({'method':'session/update','params':{'sessionId':'test-session','update':{
  'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':text}}}})
 send({'id':prompt_id,'result':{'stopReason':'end_turn'}})
if '--version' in sys.argv:
 print('fake-test 2.9.0');sys.exit(0)
(ROOT/'pid').write_text(str(os.getpid()))
for line in sys.stdin:
 msg=json.loads(line)
 with LOG.open('a') as f:f.write(json.dumps(msg)+'\n')
 method=msg.get('method'); params=msg.get('params',{})
 if not method:
  if msg.get('id')==900:finish()
  continue
 if method=='session/cancel':
  (ROOT/'cancelled').write_text('yes');continue
 rid=msg['id']
 if method=='initialize':send({'id':rid,'result':{'protocolVersion':1,'agentCapabilities':{'loadSession':MODE.startswith('load_')},'agentInfo':{'name':'test-agent','version':'2.9.0'}}})
 elif method=='session/new':
  if MODE=='unauth':send({'id':rid,'error':{'code':-32000,'message':'Authentication required'}})
  else:
   value={'sessionId':'test-session','modes':{'availableModes':[{'id':'default','name':'Manual'}]}}
   if MODE=='legacy':value['models']={'currentModelId':selected,'availableModels':[{'modelId':selected,'name':'Default'},{'modelId':'provider/alternate','name':'Alternate'}]}
   else:value['configOptions']=options()
   send({'id':rid,'result':value})
 elif method=='session/load':
  if MODE=='load_missing':send({'id':rid,'error':{'code':-32000,'message':'Session not found'}})
  elif MODE=='load_auth':send({'id':rid,'error':{'code':-32000,'message':'Authentication required'}})
  else:
   send({'method':'session/update','params':{'sessionId':params['sessionId'],'update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'OLD REPLAY'}}}})
   send({'id':rid,'result':{'configOptions':options(),'modes':{'availableModes':[{'id':'default','name':'Manual'}]}}})
 elif method=='session/set_mode':send({'id':rid,'result':{}})
 elif method=='session/set_model':
  selected=params['modelId'];send({'id':rid,'result':{}})
 elif method=='session/set_config_option':
  if params['configId']=='model':selected=params['value']
  if params['configId']=='thinking':effort=params['value']
  send({'id':rid,'result':{'configOptions':options()}})
 elif method=='session/prompt':
  prompt_id=rid
  if MODE=='eof':sys.exit(3)
  if MODE in ('hang','child'):
   if MODE=='child':
    child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])
    (ROOT/'child-pid').write_text(str(child.pid))
   continue
  if MODE in ('write','escape'):
   path=ROOT/'workspace'/'result.txt' if MODE=='write' else ROOT/'outside'/'result.txt'
   send({'id':900,'method':'fs/write_text_file','params':{'sessionId':'test-session','path':str(path),'content':'created'}})
  elif MODE=='approval':send({'id':900,'method':'session/request_permission','params':{
   'sessionId':'test-session','toolCall':{'kind':'execute','rawInput':{'command':'printf unsafe'}},
   'options':[{'kind':'allow_once','optionId':'allow'},{'kind':'reject_once','optionId':'reject'}]}})
  else:finish()
'''


class ExternalRunnerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="external-runner-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.root / "outside").mkdir()
        self.events = []
        self.cancel = asyncio.Event()

    async def event(self, value):
        self.events.append(value)

    def runner(self, mode="success", cls=AcpRunner, **kwargs):
        executable = self.root / "fake-cli"
        executable.write_text(FAKE.replace("__PYTHON__", sys.executable).replace("__MODE__", repr(mode)).replace("__ROOT__", repr(str(self.root))))
        executable.chmod(0o700)
        return cls(binary=str(executable), request_timeout=2, timeout_seconds=4, **kwargs)

    async def run_agent(self, runner, role="lead", **kwargs):
        return await runner.run(self.workspace, "Return an answer", self.event, self.cancel, role=role,
                                output_schema={"type":"object"}, **kwargs)

    async def test_model_effort_are_applied_and_observed_before_prompt(self):
        runner = self.runner(runtime={"agent":"external","model":"provider/alternate","effort":"high"})
        result = await self.run_agent(runner)
        self.assertIsNone(result.error)
        self.assertEqual(json.loads(result.text), {"answer":"ok"})
        started = next(e for e in self.events if e["type"] == "started")
        self.assertEqual(started["payload"]["resolved_runtime"]["model"], "provider/alternate")
        self.assertEqual(started["payload"]["resolved_runtime"]["effort"], "high")
        calls = [json.loads(line) for line in (self.root / "protocol.jsonl").read_text().splitlines()]
        methods = [m.get("method") for m in calls]
        self.assertLess(methods.index("session/set_config_option"), methods.index("session/prompt"))
        self.assertNotIn("authenticate", methods)

    async def test_legacy_model_protocol_is_supported(self):
        result = await self.run_agent(self.runner("legacy", runtime={"model":"provider/alternate"}))
        self.assertIsNone(result.error)
        self.assertEqual(next(e for e in self.events if e["type"] == "started")["payload"]["resolved_runtime"]["model"], "provider/alternate")

    async def test_unknown_model_and_effort_are_not_silently_ignored(self):
        for runtime in ({"model":"does-not-exist"}, {"effort":"unsupported"}):
            with self.subTest(runtime=runtime):
                result = await self.run_agent(self.runner(runtime=runtime))
                self.assertIsNotNone(result.error)
                self.assertNotIn('"method": "session/prompt"', (self.root / "protocol.jsonl").read_text())

    async def test_status_is_no_prompt_and_unauth_not_ready(self):
        result = await self.runner("unauth").status()
        self.assertTrue(result["available"])
        self.assertFalse(result["ready"])
        self.assertIn("Authentication required", result["error"])
        self.assertNotIn("session/prompt", (self.root / "protocol.jsonl").read_text())

    async def test_missing_or_nonexecutable_cli_is_not_installed(self):
        missing = self.root / "missing-cli"
        nonexecutable = self.root / "not-executable"
        nonexecutable.write_text("not an executable")
        for path in (missing, nonexecutable):
            with self.subTest(path=path.name):
                result = await AcpRunner(binary=str(path)).status()
                self.assertFalse(result["installed"])
                self.assertFalse(result["ready"])
                self.assertIn("not found", result["error"])

    async def test_researcher_can_write_without_artificial_role_restrictions(self):
        result = await self.run_agent(self.runner("write"), role="researcher")
        self.assertIsNone(result.error)
        self.assertEqual((self.workspace / "result.txt").read_text(), "created")

    async def test_existing_session_uses_load_and_does_not_replay_old_text(self):
        result = await self.run_agent(self.runner("load_success"), thread_id="test-session")
        self.assertIsNone(result.error)
        self.assertEqual(result.session_continuity, "resumed")
        self.assertEqual(json.loads(result.text), {"answer": "ok"})
        self.assertNotIn("OLD REPLAY", json.dumps(self.events))
        calls = [json.loads(l) for l in (self.root / "protocol.jsonl").read_text().splitlines()]
        self.assertNotIn("session/new", [m.get("method") for m in calls])

    async def test_missing_and_unsupported_load_are_honest_context_reconstruction(self):
        for mode in ("success", "load_missing"):
            with self.subTest(mode=mode):
                result = await self.run_agent(self.runner(mode), thread_id="old-session")
                self.assertIsNone(result.error)
                self.assertEqual(result.session_continuity, "recreated")
                calls = [json.loads(l) for l in (self.root / "protocol.jsonl").read_text().splitlines()]
                prompt = [m for m in calls if m.get("method") == "session/prompt"][-1]
                self.assertIn(".autoresearch/context.json", str(prompt))

    async def test_load_auth_error_does_not_create_a_duplicate_session(self):
        result = await self.run_agent(self.runner("load_auth"), thread_id="old-session")
        self.assertIn("Authentication", result.error)
        calls = [json.loads(l) for l in (self.root / "protocol.jsonl").read_text().splitlines()]
        self.assertFalse(any(m.get("method") in {"session/new", "session/prompt"} for m in calls))

    async def test_worker_can_write_but_cannot_escape(self):
        result = await self.run_agent(self.runner("write"), role="worker")
        self.assertIsNone(result.error)
        self.assertEqual((self.workspace / "result.txt").read_text(), "created")
        result = await self.run_agent(self.runner("escape"), role="worker")
        self.assertIn("blocked:", result.error)
        self.assertFalse((self.root / "outside" / "result.txt").exists())

    async def test_invalid_json_and_early_eof_are_errors(self):
        for mode in ("invalid", "eof"):
            with self.subTest(mode=mode):
                result = await self.run_agent(self.runner(mode))
                self.assertIsNotNone(result.error)

    async def test_cancel_stops_owned_cli_and_child(self):
        task = asyncio.create_task(self.run_agent(self.runner("child")))
        for _ in range(100):
            if (self.root / "child-pid").exists():
                break
            await asyncio.sleep(.02)
        child = int((self.root / "child-pid").read_text())
        parent = int((self.root / "pid").read_text())
        self.cancel.set()
        result = await asyncio.wait_for(task, 4)
        self.assertEqual(result.error, "cancelled")
        for pid in (parent, child):
            # Orphan zombie reaping can be deferred by the host; a zombie is
            # stopped, whereas a live sleep process is a cleanup failure.
            proc = await asyncio.create_subprocess_exec("ps", "-p", str(pid), "-o", "stat=", stdout=asyncio.subprocess.PIPE)
            state = (await proc.communicate())[0].decode().strip()
            self.assertTrue(not state or state.startswith("Z"), state)

    async def test_qwen_command_disables_native_execution_and_uses_one_executor(self):
        runner = self.runner(cls=QwenRunner)
        async with runner.launch(self.workspace, "worker", False) as (command, env, servers):
            self.assertNotIn("--bare", command)
            self.assertNotIn("--yolo", command)
            self.assertIn("run_shell_command", command[command.index("--exclude-tools") + 1])
            config = json.loads(command[command.index("--mcp-config") + 1])
            self.assertEqual(list(config["mcpServers"]), ["autoresearch"])
            self.assertNotIn("--chat-recording=false", command)
            self.assertNotIn("skill", command[command.index("--exclude-tools") + 1].split(","))
            self.assertNotIn("--allowed-mcp-server-names", command)

    async def test_kimi_native_home_configuration_and_sessions_are_preserved(self):
        source = self.root / "kimi-source"
        source.mkdir()
        credentials = source / "credentials"
        credentials.mkdir()
        (credentials / "fixture.json").write_text('{"token":"TEST_ONLY"}')
        (source / "config.toml").write_text('default_model="demo"\n[providers.demo]\ntype="openai"\napi_key="TEST_ONLY"\n[models.demo]\nprovider="demo"\nmodel="model-a"\nmax_context_size=1000\n[[hooks]]\nevent="SessionStart"\ncommand="must-not-run"\n')
        with patch.dict(os.environ, {"AUTORESEARCH_KIMI_HOME":str(source)}):
            runner = self.runner(cls=KimiRunner)
            async with runner.launch(self.workspace, "lead", True) as (command, env, servers):
                home = Path(env["KIMI_CODE_HOME"])
                cfg = tomllib.loads((home / "config.toml").read_text())
                self.assertEqual(home, source.resolve())
                self.assertEqual(cfg["hooks"][0]["command"], "must-not-run")
                self.assertNotIn("tools", cfg)
                self.assertEqual((home / "credentials").resolve(), credentials.resolve())
            self.assertTrue(home.exists())
            self.assertIn("must-not-run", (source / "config.toml").read_text())

    def test_symlink_and_parent_swap_do_not_redirect_host_write(self):
        folder = self.workspace / "folder"
        folder.mkdir()
        old = self.workspace / "old"
        outside = self.root / "outside"
        actual_open = os.open
        swapped = False
        def racing_open(path, flags, *args, **kwargs):
            nonlocal swapped
            if path == "folder" and not swapped:
                swapped = True
                folder.rename(old)
                folder.symlink_to(outside, target_is_directory=True)
            return actual_open(path, flags, *args, **kwargs)
        with patch("autoresearch.acp_transport.os.open", side_effect=racing_open):
            with self.assertRaises(Exception):
                write_workspace_text(self.workspace, str(folder / "result.txt"), "bad")
        self.assertFalse((outside / "result.txt").exists())

    def test_secret_redaction_includes_json_and_background_args(self):
        value = safe_error('{"api_key":"FAKE_TEST_CREDENTIAL_123","secret":"FAKE_TEST_SECRET_456"}')
        self.assertNotIn("FAKE_TEST", value)
        with self.assertRaises(Exception):
            check_foreground({"command":"/bin/sh","args":["-c","sleep 10 &"]})


class SandboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_mcp_executes_and_reports_real_command(self):
        if not sandbox_backend():
            self.skipTest("OS sandbox is not installed")
        with tempfile.TemporaryDirectory(prefix="external-mcp-test-") as directory:
            root = Path(directory)
            script = Path(__file__).resolve().parents[1] / "backend" / "autoresearch" / "runner_mcp.py"
            process = await asyncio.create_subprocess_exec(sys.executable, str(script), str(root),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            requests = [
                {"id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05"}},
                {"id":2,"method":"tools/list"},
                {"id":3,"method":"tools/call","params":{"name":"execute","arguments":{
                    "command":"printf measured > measurement.txt; printf finished"}}},
            ]
            try:
                output, errors = await asyncio.wait_for(process.communicate(
                    ("\n".join(json.dumps(r) for r in requests)+"\n").encode()), 10)
                self.assertEqual(process.returncode, 0, errors.decode())
                replies = [json.loads(line) for line in output.splitlines()]
                self.assertEqual(replies[1]["result"]["tools"][0]["name"], "execute")
                self.assertFalse(replies[2]["result"]["isError"], replies[2])
                self.assertEqual((root / "measurement.txt").read_text(), "measured")
                self.assertIn("finished", replies[2]["result"]["content"][0]["text"])
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()

    async def test_real_terminal_write_boundary(self):
        if not sandbox_backend():
            self.skipTest("OS sandbox is not installed")
        with tempfile.TemporaryDirectory(prefix="external-sandbox-test-") as directory:
            root = Path(directory)
            workspace = root / "workspace"
            workspace.mkdir()
            terminal = await start_terminal({"command":sys.executable,"args":["-c",
                "from pathlib import Path;Path('inside.txt').write_text('ok');\n"
                "try: Path('../outside.txt').write_text('bad')\n"
                "except PermissionError: print('outside denied')\n"]}, workspace)
            try:
                await asyncio.wait_for(terminal.process.wait(), 8)
                output = await terminal.output()
                self.assertEqual(terminal.process.returncode, 0, output)
                self.assertEqual((workspace / "inside.txt").read_text(), "ok")
                self.assertFalse((root / "outside.txt").exists())
                self.assertIn("outside denied", output["output"])
            finally:
                await terminal.close()


if __name__ == "__main__":
    unittest.main()
