"""Real ordinary-user execution: networking, packages, parallelism and paths."""
import asyncio
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from autoresearch.acp_transport import start_terminal
from autoresearch.managed_executor import command, launcher_environment, preflight


@unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "Real local tests require an ordinary Unix user")
class ManagedExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="autoresearch-managed-real-")
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / "project"
        self.root.mkdir()
        self.environment = patch.dict(os.environ, {"AUTORESEARCH_EXECUTION_BACKEND": "managed"})
        self.environment.start()
        self.terminals = []

    async def asyncTearDown(self):
        for terminal in self.terminals:
            if terminal.process.returncode is None:
                await terminal.close()
        self.environment.stop()
        self.temp.cleanup()

    async def run_command(self, argv, *, cwd=None, env=(), timeout=30):
        terminal = await start_terminal({"command": argv[0], "args": argv[1:],
            "cwd": str(cwd or self.root), "env": [{"name": key, "value": value} for key, value in env]}, self.root)
        self.terminals.append(terminal)
        await asyncio.wait_for(terminal.process.wait(), timeout)
        await asyncio.wait_for(terminal.reader, timeout)
        return await terminal.output()

    async def test_actual_http_request_is_available(self):
        requests = []
        async def handle(reader, writer):
            requests.append(await reader.readuntil(b"\r\n\r\n"))
            body = b'{"measured":42}'
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode()
                         + b"\r\nConnection: close\r\n\r\n" + body)
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        try:
            port = server.sockets[0].getsockname()[1]
            source = ("import urllib.request; "
                      "opener=urllib.request.build_opener(urllib.request.ProxyHandler({})); "
                      f"print(opener.open('http://127.0.0.1:{port}/dataset',timeout=5).read().decode())")
            result = await self.run_command([sys.executable, "-c", source])
            self.assertEqual(result["exitStatus"]["exitCode"], 0, result)
            self.assertEqual(json.loads(result["output"]), {"measured": 42})
            self.assertIn(b"GET /dataset HTTP/1.1", requests[0])
        finally:
            server.close()
            await server.wait_closed()

    async def test_create_venv_and_install_local_wheel(self):
        # A valid tiny wheel exercises pip installation without network or a
        # package index. This is a real installation into the research venv.
        wheel = self.root / "ar_local_probe-0.1.0-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("ar_local_probe/__init__.py", "VALUE = 42\n")
            archive.writestr("ar_local_probe-0.1.0.dist-info/METADATA",
                             "Metadata-Version: 2.1\nName: ar-local-probe\nVersion: 0.1.0\n")
            archive.writestr("ar_local_probe-0.1.0.dist-info/WHEEL",
                             "Wheel-Version: 1.0\nGenerator: autoresearch-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
            archive.writestr("ar_local_probe-0.1.0.dist-info/RECORD", "")
        venv = self.root / "experiment-env"
        created = await self.run_command([sys.executable, "-m", "venv", str(venv)])
        self.assertEqual(created["exitStatus"]["exitCode"], 0, created)
        python = str(venv / "bin" / "python")
        installed = await self.run_command([python, "-m", "pip", "install", "--no-index", "--disable-pip-version-check", str(wheel)])
        self.assertEqual(installed["exitStatus"]["exitCode"], 0, installed)
        result = await self.run_command([python, "-c", "import ar_local_probe; print(ar_local_probe.VALUE)"])
        self.assertEqual(result["exitStatus"]["exitCode"], 0, result)
        self.assertEqual(result["output"].strip(), "42")

    async def test_multiprocessing_and_shared_memory_work(self):
        script = self.root / "parallel_probe.py"
        script.write_text("""import json
import multiprocessing as mp
from multiprocessing import shared_memory

def square(value):
    return value * value

if __name__ == '__main__':
    with mp.get_context('spawn').Pool(2) as workers:
        results = workers.map(square, range(5))
    memory = shared_memory.SharedMemory(create=True, size=16)
    try:
        memory.buf[:4] = b'data'
        other = shared_memory.SharedMemory(name=memory.name)
        try:
            value = bytes(other.buf[:4]).decode()
        finally:
            other.close()
    finally:
        memory.close()
        memory.unlink()
    print(json.dumps({'sum': sum(results), 'shared_memory': value}))
""")
        result = await self.run_command([sys.executable, str(script)])
        self.assertEqual(result["exitStatus"]["exitCode"], 0, result)
        self.assertEqual(json.loads(result["output"]), {"sum": 30, "shared_memory": "data"})

    async def test_explicit_environment_cwd_and_path_are_not_rewritten(self):
        outside = self.base / "shared-dataset"
        outside.mkdir()
        source = ("import json,os; from pathlib import Path; Path('result.txt').write_text('42'); "
                  "print(json.dumps({'cwd':os.getcwd(),'custom':os.getenv('AR_EXPERIMENT'),"
                  "'tokenizers':os.getenv('TOKENIZERS_PARALLELISM'),'path':os.getenv('PATH'),"
                  "'inherited_secret':os.getenv('OPENAI_API_KEY'),'explicit_secret':os.getenv('EXPERIMENT_TOKEN')}))")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "service-secret-must-not-inherit"}):
            result = await self.run_command([sys.executable, "-c", source], cwd=outside,
                env=[("AR_EXPERIMENT", "custom-value"), ("TOKENIZERS_PARALLELISM", "false"),
                     ("PATH", "/custom/research/bin:/usr/bin:/bin"), ("EXPERIMENT_TOKEN", "user-provided-value")])
        self.assertEqual(result["exitStatus"]["exitCode"], 0, result)
        value = json.loads(result["output"])
        self.assertEqual(value, {"cwd": str(outside), "custom": "custom-value", "tokenizers": "false",
            "path": "/custom/research/bin:/usr/bin:/bin", "inherited_secret": None,
            "explicit_secret": "user-provided-value"})
        self.assertEqual((outside / "result.txt").read_text(), "42")

    async def test_preflight_reports_actual_nonroot_execution(self):
        result = await preflight()
        self.assertTrue(result["ready"])
        self.assertEqual(result["uid"], os.getuid())
        self.assertTrue(result["socket_creation"])
        self.assertIn("ordinary OS user permissions", result["filesystem_boundary"])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("sandbox-exec"), "Explicit macOS legacy backend")
    async def test_explicit_legacy_backend_keeps_requested_filesystem_boundary(self):
        outside = self.base / "outside.txt"
        with patch.dict(os.environ, {"AUTORESEARCH_EXECUTION_BACKEND": "seatbelt"}):
            result = await self.run_command(["/bin/sh", "-c", "printf denied > " + shlex.quote(str(outside))])
        self.assertNotEqual(result["exitStatus"]["exitCode"], 0)
        self.assertFalse(outside.exists())


class LauncherEnvironmentTests(unittest.TestCase):
    def test_explicit_loader_values_are_not_in_privileged_environment_or_argv(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {}, clear=True):
            environment = launcher_environment({"LD_PRELOAD": "/experiment/library.so", "EXPERIMENT_KEY": "explicit-value"})
            self.assertNotIn("LD_PRELOAD", environment)
            self.assertEqual(json.loads(environment["AUTORESEARCH_COMMAND_ENV_JSON"])["EXPERIMENT_KEY"], "explicit-value")
            if os.geteuid() != 0:
                arguments = command(["/bin/true"], Path(temporary))
                self.assertNotIn("explicit-value", " ".join(arguments))
                self.assertIn("-I", arguments)
                self.assertIn("-S", arguments)
