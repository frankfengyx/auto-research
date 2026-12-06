"""Owned long-running command jobs, real local sandbox commands, no models."""
import asyncio
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from autoresearch.acp_transport import sandbox_backend
from autoresearch.execution_limits import effective_command_timeout
from autoresearch.runner_mcp import Executor, launch, tool_definitions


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
        self.assertEqual({t["name"] for t in tool_definitions(True)}, {"execute", "job_status", "job_cancel"})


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
            self.skipTest("Requires a real supported command sandbox")
        self.temp = tempfile.TemporaryDirectory(prefix="autoresearch-jobs-")
        self.root = Path(self.temp.name)
        self.executor = Executor(self.root)
        self.clean_env = patch.dict(os.environ, {}, clear=False)
        self.clean_env.start()
        os.environ.pop("AUTORESEARCH_COMMAND_TIMEOUT_SECONDS", None)

    async def asyncTearDown(self):
        if hasattr(self, "executor"):
            await self.executor.close()
            self.clean_env.stop()
            self.temp.cleanup()

    async def test_running_job_yields_then_completes_with_actual_evidence(self):
        started = await self.executor.call("execute", {"command": "sleep 0.2; printf measured > result.txt; printf done", "wait_seconds": 0})
        self.assertEqual(started["status"], "running")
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
        self.assertEqual(active["status"], "running")
        self.assertIsNone(self.executor.jobs[b["job_id"]].terminal.process.returncode)
        await self.executor.close()
        self.assertIsNotNone(self.executor.jobs[b["job_id"]].terminal.process.returncode)

    async def test_explicit_deadline_and_nonzero_exit_are_not_success(self):
        deadline = await self.executor.call("execute", {"command": "sleep 30", "timeout_seconds": .1, "wait_seconds": 3})
        self.assertEqual(deadline["status"], "timed_out")
        failed = await self.executor.call("execute", {"command": "exit 7", "wait_seconds": 3})
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["exitStatus"]["exitCode"], 7)
