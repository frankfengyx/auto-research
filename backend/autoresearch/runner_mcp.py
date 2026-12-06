"""Project-confined MCP execution with owned, inspectable long-running jobs.

RPC waits are bounded; jobs have no implicit wall-clock timeout. They live only
while this MCP process is alive and are cleaned up on disconnect/cancellation.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
from pathlib import Path
import signal
import sys
import uuid
from dataclasses import dataclass

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autoresearch.acp_transport import AcpError, Terminal, safe_error, start_terminal
from autoresearch.execution_limits import effective_command_timeout


async def launch(command: str, root: Path, writable: bool):
    if os.environ.get("AUTORESEARCH_EXECUTION_BACKEND") != "landlock":
        if not writable:
            raise AcpError("Read-only executor requires the configured Landlock backend")
        return await start_terminal({"command": "/bin/sh", "args": ["-c", command]}, root)
    from autoresearch.linux_sandbox import SAFE_ENV, sandbox_command
    args = sandbox_command(["/bin/sh", "-c", command], root, writable=writable)
    environment = {key: value for key, value in os.environ.items() if key in SAFE_ENV}
    environment.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    environment.setdefault("LANG", "C.UTF-8")
    environment.update(HOME=str(root), TMPDIR=str(root), PYTHONDONTWRITEBYTECODE="1")
    process = await asyncio.create_subprocess_exec(*args, cwd=str(root), env=environment,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT, start_new_session=True)
    return Terminal(process)


@dataclass
class Job:
    terminal: Terminal
    timeout: float | None
    task: asyncio.Task | None = None
    status: str = "running"

    async def supervise(self):
        try:
            await asyncio.wait_for(self.terminal.process.wait(), self.timeout)
            self.status = "completed" if self.terminal.process.returncode == 0 else "failed"
        except asyncio.TimeoutError:
            self.status = "timed_out"
        finally:
            # Reap owned descendants even if the shell leader has already exited.
            await self.terminal.close()

    async def snapshot(self, job_id: str, wait_seconds: float = 0) -> dict:
        if self.task and not self.task.done() and wait_seconds:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.shield(self.task), wait_seconds)
        if self.task and self.task.done() and not self.task.cancelled():
            self.task.result()  # Do not hide cleanup failures.
        return {"job_id": job_id, "status": self.status, "timeout_seconds": self.timeout,
                **await self.terminal.output()}

    async def cancel(self):
        if self.status == "running":
            self.status = "cancelled"
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await self.terminal.close()


def tool_definitions(writable: bool) -> list[dict]:
    wait = {"type": "number", "minimum": 0, "maximum": 30,
            "description": "How long this RPC waits; the job continues after this wait."}
    return [
        {"name": "execute", "annotations": {"readOnlyHint": not writable, "destructiveHint": writable, "openWorldHint": False},
         "description": "Start a command in the assigned project. Returns job_id and current output. Long jobs continue; inspect with job_status, stop with job_cancel. No implicit duration cap. No shell network. Jobs are owned by this runner and do not survive its shutdown. " + ("Writes are limited to this project." if writable else "All writes are blocked."),
         "inputSchema": {"type": "object", "properties": {
             "command": {"type": "string"}, "wait_seconds": wait,
             "timeout_seconds": {"type": "number", "exclusiveMinimum": 0, "description": "Optional explicit command deadline. Omit for no deadline unless an administrator set a cap."}},
             "required": ["command"], "additionalProperties": False}},
        {"name": "job_status", "annotations": {"readOnlyHint": True, "openWorldHint": False},
         "description": "Inspect an owned command job, optionally waiting up to 30 seconds. Output is the latest bounded tail; preserve evidence in project files for long experiments.",
         "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}, "wait_seconds": wait}, "required": ["job_id"], "additionalProperties": False}},
        {"name": "job_cancel", "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False},
         "description": "Cancel one owned command job and clean up its process group.",
         "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
    ]


class Executor:
    def __init__(self, root: Path, writable: bool = True):
        self.root, self.writable = root.resolve(), writable
        self.jobs: dict[str, Job] = {}

    async def call(self, name: str, args: dict) -> dict:
        if name not in {"execute", "job_status", "job_cancel"}:
            raise AcpError("Unsupported executor tool")
        allowed = {"command", "timeout_seconds", "wait_seconds"} if name == "execute" else {"job_id", "wait_seconds"} if name == "job_status" else {"job_id"}
        if set(args) - allowed:
            raise AcpError("Unsupported executor parameters")
        wait = float(args.get("wait_seconds", 1 if name == "execute" else 0))
        if not 0 <= wait <= 30:
            raise AcpError("wait_seconds must be between 0 and 30")
        if name == "execute":
            command = args.get("command")
            if not isinstance(command, str) or not command.strip():
                raise AcpError("command must be a nonempty string")
            timeout = effective_command_timeout(args.get("timeout_seconds"))
            terminal = await launch(command, self.root, self.writable)
            job_id = "job_" + uuid.uuid4().hex[:16]
            job = self.jobs[job_id] = Job(terminal, timeout)
            job.task = asyncio.create_task(job.supervise())
        else:
            job_id = args.get("job_id")
            if job_id not in self.jobs:
                raise AcpError("Unknown job_id; only jobs from this runner process can be inspected")
            job = self.jobs[job_id]
            if name == "job_cancel":
                await job.cancel()
        return await job.snapshot(job_id, wait)

    async def close(self):
        for job in self.jobs.values():
            await job.cancel()


async def serve(root: Path, writable: bool = True) -> None:
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=8 * 1024 * 1024)
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, sys.stdin.buffer)
    executor = Executor(root, writable)
    task = asyncio.current_task()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, task.cancel)
    try:
        while line := await reader.readline():
            message = json.loads(line)
            if "id" not in message:
                continue
            method, params = message.get("method"), message.get("params") or {}
            response = {"jsonrpc": "2.0", "id": message["id"]}
            if method == "initialize":
                response["result"] = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                                      "serverInfo": {"name": "autoresearch-executor", "version": "0.3.1"}}
            elif method == "tools/list":
                response["result"] = {"tools": tool_definitions(writable)}
            elif method == "tools/call":
                try:
                    output = await executor.call(params.get("name"), params.get("arguments") or {})
                    response["result"] = {"content": [{"type": "text", "text": json.dumps(output)}],
                                          "isError": output["status"] in {"failed", "timed_out", "cancelled"}}
                except Exception as exc:
                    response["result"] = {"content": [{"type": "text", "text": safe_error(exc)}], "isError": True}
            elif method == "ping":
                response["result"] = {}
            else:
                response["error"] = {"code": -32601, "message": "Unsupported private executor method"}
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    finally:
        await executor.close()


if __name__ == "__main__":
    with contextlib.suppress(asyncio.CancelledError):
        asyncio.run(serve(Path(sys.argv[1]).resolve(), len(sys.argv) < 3 or sys.argv[2] == "write"))
