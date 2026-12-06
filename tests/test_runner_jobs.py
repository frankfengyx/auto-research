"""Owned long-running command jobs, real local processes, no models."""
import asyncio
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from autoresearch.acp_transport import sandbox_backend
from autoresearch.execution_limits import effective_command_timeout
from autoresearch.runner_mcp import Executor, launch, tool_definitions
from autoresearch.persistent_jobs import JobStore, OUTPUT_PAGE, cancel_project_jobs


class ExplicitBudgetTests(unittest.TestCase):
    def test_no_default_deadline_and_admin_cap_is_explicit(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(effective_command_timeout(None))
            self.assertEqual(effective_command_timeout(7200), 7200)
        with patch.dict(os.environ, {"AUTORESEARCH_COMMAND_TIMEOUT_SECONDS": "60"}):
            self.assertEqual(effective_command_timeout(None), 60)
            self.assertEqual(effective_command_timeout(120), 60)
            self.assertEqual(effective_command_timeout(12), 12)
        with patch.dict(os.environ, {"AUTORESEARCH_COMMAND_TIMEOUT_SECONDS": "NaN"}):
            with self.assertRaises(ValueError):
                effective_command_timeout(None)

    def test_rpc_wait_is_distinct_from_job_deadline(self):
        execute = tool_definitions(True)[0]["inputSchema"]["properties"]
        self.assertEqual(execute["wait_seconds"]["maximum"], 30)
        self.assertNotIn("maximum", execute["timeout_seconds"])
        self.assertEqual({t["name"] for t in tool_definitions(True)}, {"execute", "job_status", "job_list", "job_cancel"})


class ExecutorEnvironmentTests(unittest.IsolatedAsyncioTestCase):
    async def test_gpu_library_and_device_settings_survive_executor_launch_but_credentials_do_not(self):
        environment = {"AUTORESEARCH_EXECUTION_BACKEND": "landlock", "PATH": "/configured/bin:/usr/bin",
                       "LD_LIBRARY_PATH": "/configured/cuda/lib64", "CUDA_VISIBLE_DEVICES": "GPU-visible",
                       "NVIDIA_VISIBLE_DEVICES": "GPU-visible", "OPENAI_API_KEY": "fake-do-not-forward"}
        with patch.dict(os.environ, environment), \
             patch("autoresearch.linux_sandbox.sandbox_command", return_value=["sandbox", "command"]), \
             patch("autoresearch.runner_mcp.asyncio.create_subprocess_exec", new_callable=AsyncMock) as create, \
             patch("autoresearch.runner_mcp.Terminal"):
            await launch("python3 check.py", Path("/project"), True)
        env = create.call_args.kwargs["env"]
        for key in ("PATH", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES"):
            self.assertEqual(env[key], environment[key])
        self.assertEqual(env["HOME"], "/project")
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertTrue(create.call_args.kwargs["start_new_session"])


class ManagedJobsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if not sandbox_backend():
            self.skipTest("Requires a supported command execution backend")
        self.temp = tempfile.TemporaryDirectory(prefix="autoresearch-jobs-")
        self.root = Path(self.temp.name) / "project"
        self.root.mkdir()
        self.clean_env = patch.dict(os.environ, {}, clear=False)
        self.clean_env.start()
        os.environ.pop("AUTORESEARCH_COMMAND_TIMEOUT_SECONDS", None)
        os.environ["AUTORESEARCH_JOB_STATE_DIR"] = str(Path(self.temp.name) / "jobs")
        self.executor = Executor(self.root)

    async def asyncTearDown(self):
        if hasattr(self, "executor"):
            await cancel_project_jobs(self.root)
            self.clean_env.stop()
            self.temp.cleanup()

    async def test_running_job_yields_then_completes_with_actual_evidence(self):
        started = await self.executor.call("execute", {"command": "sleep 0.2; printf measured > result.txt; printf done", "wait_seconds": 0})
        self.assertIn(started["status"], {"running", "starting"})
        self.assertIsNone(started["timeout_seconds"])
        final = await self.executor.call("job_status", {"job_id": started["job_id"], "wait_seconds": 3})
        self.assertEqual(final["status"], "completed", final)
        self.assertEqual(final["exitStatus"]["exitCode"], 0)
        self.assertIn("done", final["output"])
        self.assertEqual((self.root / "result.txt").read_text(), "measured")

    async def test_multiple_jobs_and_cancel_only_the_owned_selected_job(self):
        a = await self.executor.call("execute", {"command": "sleep 30", "wait_seconds": 0})
        b = await self.executor.call("execute", {"command": "sleep 30", "wait_seconds": 0})
        stopped = await self.executor.call("job_cancel", {"job_id": a["job_id"]})
        self.assertEqual(stopped["status"], "cancelled")
        active = await self.executor.call("job_status", {"job_id": b["job_id"]})
        self.assertIn(active["status"], {"running", "starting"})
        await self.executor.close()
        replacement = Executor(self.root)
        self.assertIn((await replacement.call("job_status", {"job_id": b["job_id"]}))["status"], {"running", "starting"})
        stopped = await cancel_project_jobs(self.root)
        self.assertEqual([(j["job_id"], j["status"]) for j in stopped], [(b["job_id"], "cancelled")])

    async def test_explicit_deadline_and_nonzero_exit_are_not_success(self):
        deadline = await self.executor.call("execute", {"command": "sleep 30", "timeout_seconds": .1, "wait_seconds": 3})
        self.assertEqual(deadline["status"], "timed_out")
        failed = await self.executor.call("execute", {"command": "exit 7", "wait_seconds": 3})
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["exitStatus"]["exitCode"], 7)

    async def test_normal_turn_close_and_new_turn_preserve_command_and_evidence(self):
        first = await self.executor.call("execute", {"command": "sleep .3; printf measured > result.txt; printf preserved", "wait_seconds": 0})
        await self.executor.close()
        replacement = Executor(self.root)
        listed = await replacement.call("job_list", {})
        self.assertEqual([job["job_id"] for job in listed["jobs"]], [first["job_id"]])
        final = await replacement.call("job_status", {"job_id": first["job_id"], "wait_seconds": 5})
        self.assertEqual(final["status"], "completed", final)
        self.assertEqual(final["output"], "preserved")
        self.assertEqual((self.root / "result.txt").read_text(), "measured")

    async def test_actual_mcp_exit_and_reconnection_do_not_stop_submitted_job(self):
        import autoresearch.runner_mcp as module
        processes = []

        async def client():
            process = await asyncio.create_subprocess_exec(sys.executable, "-I", module.__file__, str(self.root),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            processes.append(process)
            return process

        async def call(process, name, arguments):
            process.stdin.write((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": name, "arguments": arguments}}) + "\n").encode())
            await process.stdin.drain()
            response = json.loads(await asyncio.wait_for(process.stdout.readline(), 8))
            self.assertFalse(response["result"]["isError"], response)
            return json.loads(response["result"]["content"][0]["text"])

        try:
            first_client = await client()
            first = await call(first_client, "execute", {"command": "sleep 1; printf once >> result.txt; printf survives", "wait_seconds": 0})
            first_client.stdin.close()
            await asyncio.wait_for(first_client.wait(), 3)
            second_client = await client()
            listed = await call(second_client, "job_list", {})
            self.assertEqual([j["job_id"] for j in listed["jobs"]], [first["job_id"]])
            # Service shutdown normally terminates its MCP transport. That is
            # distinct from the user explicitly stopping a research job.
            second_client.terminate()
            await asyncio.wait_for(second_client.wait(), 3)
            third_client = await client()
            result = await call(third_client, "job_status", {"job_id": first["job_id"], "wait_seconds": 5})
            self.assertEqual(result["status"], "completed", result)
            self.assertEqual(result["output"], "survives")
            self.assertEqual((self.root / "result.txt").read_text(), "once")
        finally:
            for process in processes:
                if process.returncode is None:
                    process.stdin.close()
                await asyncio.wait_for(process.wait(), 3)

    async def test_full_logs_remain_available_beyond_rpc_tail(self):
        code = "import sys; sys.stdout.write('BEGIN' + 'x' * (2 * 1024 * 1024) + 'END')"
        started = await self.executor.call("execute", {"command": f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}", "wait_seconds": 5})
        self.assertEqual(started["status"], "completed", started["status"])
        self.assertTrue(started["truncated"])
        self.assertTrue(started["output"].endswith("END"))
        self.assertEqual(started["output_bytes"], 2 * OUTPUT_PAGE + 8)
        first = await Executor(self.root).call("job_status", {"job_id": started["job_id"], "output_offset": 0})
        self.assertTrue(first["output"].startswith("BEGIN"))
        self.assertEqual(first["next_output_offset"], OUTPUT_PAGE)
        self.assertEqual((self.executor.store.path(started["job_id"]) / "output.log").stat().st_size, 2 * OUTPUT_PAGE + 8)

    async def test_child_output_is_not_killed_when_shell_exits_normally(self):
        started = await self.executor.call("execute", {"command": "(sleep .2; printf child > child.txt; printf finished) &", "wait_seconds": 5})
        self.assertEqual(started["status"], "completed", started)
        self.assertEqual(started["output"], "finished")
        self.assertEqual((self.root / "child.txt").read_text(), "child")

    async def test_cancel_from_another_turn_stops_the_command_group(self):
        started = await self.executor.call("execute", {"command": "sleep 30 & child=$!; printf '%s' $child > child.pid; wait; printf should-not-exist > result.txt", "wait_seconds": 0})
        for _ in range(100):
            if (self.root / "child.pid").exists():
                break
            await asyncio.sleep(.02)
        child_pid = int((self.root / "child.pid").read_text())
        await self.executor.close()
        result = await Executor(self.root).call("job_cancel", {"job_id": started["job_id"]})
        self.assertEqual(result["status"], "cancelled", result)
        self.assertNotEqual(result["exitStatus"]["exitCode"], 0)
        self.assertFalse((self.root / "result.txt").exists())
        from autoresearch.persistent_jobs import _identity
        self.assertIsNone(_identity(child_pid), "Cancelled command left its sleep child running")

    async def test_project_cannot_query_another_projects_job_state(self):
        started = await self.executor.call("execute", {"command": "printf done", "wait_seconds": 5})
        second = Path(self.temp.name) / "second-project"
        second.mkdir()
        with self.assertRaisesRegex(ValueError, "Unknown job_id"):
            await Executor(second).call("job_status", {"job_id": started["job_id"]})


class JobIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def test_macos_running_to_sleeping_is_same_process_identity(self):
        from autoresearch.persistent_jobs import _identity
        with patch("autoresearch.persistent_jobs.sys.platform", "darwin"), \
             patch("autoresearch.persistent_jobs.subprocess.run") as ps:
            ps.return_value.returncode = 0
            ps.return_value.stdout = "Sun Dec  6 18:00:01 2026 Rs\n"
            running = _identity(1234)
            ps.return_value.stdout = "Sun Dec  6 18:00:01 2026 Ss\n"
            self.assertEqual(_identity(1234), running)
            ps.return_value.stdout = "Sun Dec  6 18:00:02 2026 Ss\n"
            self.assertNotEqual(_identity(1234), running)
            ps.return_value.stdout = "Sun Dec  6 18:00:01 2026 Z\n"
            self.assertIsNone(_identity(1234))

    async def test_stale_or_reused_pid_is_unknown_and_never_signalled(self):
        with tempfile.TemporaryDirectory(prefix="autoresearch-stale-job-") as temporary:
            root = Path(temporary) / "project"
            root.mkdir()
            with patch.dict(os.environ, {"AUTORESEARCH_JOB_STATE_DIR": str(Path(temporary) / "jobs")}):
                store = JobStore(root)
                job_id = "job_" + "a" * 32
                directory = store.directory / job_id
                directory.mkdir()
                (directory / "status.json").write_text(json.dumps({"job_id": job_id,
                    "project_root": str(root.resolve()), "status": "running", "supervisor_pid": os.getpid(),
                    "supervisor_identity": "previous-host-or-process-incarnation", "pid": os.getpid()}))
                with patch("os.kill") as kill, patch("os.killpg") as killpg:
                    result = await store.cancel(job_id)
                    self.assertEqual(result["status"], "interrupted")
                    self.assertIn("unknown", result["error"])
                    self.assertEqual((await cancel_project_jobs(root))[0]["status"], "interrupted")
                    kill.assert_not_called()
                    killpg.assert_not_called()
                self.assertFalse((directory / "cancel.request").exists())

    async def test_control_directory_cannot_be_placed_inside_agent_workspace(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.dict(os.environ, {"AUTORESEARCH_JOB_STATE_DIR": str(root / "control")}):
                with self.assertRaisesRegex(ValueError, "outside the project"):
                    JobStore(root)
