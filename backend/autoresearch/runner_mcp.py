"""Project execution with inspectable jobs that outlive agent turns.

RPC waits are bounded; commands have no implicit wall-clock timeout. A detached
platform supervisor retains each job until completion or an explicit stop.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
from pathlib import Path
import signal
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autoresearch.acp_transport import AcpError, Terminal, safe_error, start_terminal
from autoresearch.execution_limits import effective_command_timeout
from autoresearch.persistent_jobs import JobStore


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


def tool_definitions(writable: bool) -> list[dict]:
    wait = {"type": "number", "minimum": 0, "maximum": 30,
            "description": "How long this RPC waits; the job continues after this wait."}
    return [
        {"name": "execute", "annotations": {"readOnlyHint": not writable, "destructiveHint": writable, "openWorldHint": True},
         "description": "Start a command in the assigned project. Returns job_id and current output. Jobs continue across agent turns and service restarts while this host remains running. Use job_list to recover earlier jobs, job_status to inspect, and job_cancel to stop. No implicit duration cap. " + ("Writes use the project's configured execution environment." if writable else "All writes are blocked."),
         "inputSchema": {"type": "object", "properties": {
             "command": {"type": "string"}, "wait_seconds": wait,
             "timeout_seconds": {"type": "number", "exclusiveMinimum": 0, "description": "Optional explicit command deadline. Omit for no deadline unless an administrator set a cap."}},
             "required": ["command"], "additionalProperties": False}},
        {"name": "job_status", "annotations": {"readOnlyHint": True, "openWorldHint": False},
         "description": "Inspect a command from any turn in this project, optionally waiting up to 30 seconds. Full logs are retained: omit output_offset for the latest tail, or use byte offsets to read earlier pages.",
         "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}, "wait_seconds": wait,
             "output_offset": {"type": "integer", "minimum": 0}}, "required": ["job_id"], "additionalProperties": False}},
        {"name": "job_list", "annotations": {"readOnlyHint": True, "openWorldHint": False},
         "description": "List this project's current and previous command jobs, including commands, status and job IDs. Inspect existing jobs before resubmitting work after reconnecting.",
         "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
        {"name": "job_cancel", "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False},
         "description": "Cancel one owned command job and clean up its process group.",
         "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
    ]


class Executor:
    def __init__(self, root: Path, writable: bool = True):
        self.root, self.writable = root.resolve(), writable
        self.store = JobStore(self.root)

    async def call(self, name: str, args: dict) -> dict:
        if name not in {"execute", "job_status", "job_cancel", "job_list"}:
            raise AcpError("Unsupported executor tool")
        allowed = {"execute": {"command", "timeout_seconds", "wait_seconds"},
                   "job_status": {"job_id", "wait_seconds", "output_offset"},
                   "job_cancel": {"job_id"}, "job_list": set()}[name]
        if set(args) - allowed:
            raise AcpError("Unsupported executor parameters")
        wait = float(args.get("wait_seconds", 1 if name == "execute" else 0))
        if not 0 <= wait <= 30:
            raise AcpError("wait_seconds must be between 0 and 30")
        if name == "job_list":
            return self.store.listing()
        if name == "execute":
            command = args.get("command")
            if not isinstance(command, str) or not command.strip():
                raise AcpError("command must be a nonempty string")
            timeout = effective_command_timeout(args.get("timeout_seconds"))
            job_id = await self.store.start(command, self.writable, timeout)
        else:
            job_id = args.get("job_id")
            if name == "job_cancel":
                return await self.store.cancel(job_id)
        offset = args.get("output_offset")
        if offset is not None and (type(offset) is not int or offset < 0):
            raise AcpError("output_offset must be a nonnegative integer")
        return await self.store.snapshot(job_id, wait, offset)

    async def close(self):
        # Ending a conversation turn is not a request to stop an experiment.
        # Explicit user pause/cancel invokes cancel_project_jobs at engine level.
        pass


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
                                      "serverInfo": {"name": "autoresearch-executor", "version": "0.4.0"}}
            elif method == "tools/list":
                response["result"] = {"tools": tool_definitions(writable)}
            elif method == "tools/call":
                try:
                    output = await executor.call(params.get("name"), params.get("arguments") or {})
                    response["result"] = {"content": [{"type": "text", "text": json.dumps(output)}],
                                          "isError": output["status"] in {"failed", "timed_out", "cancelled", "interrupted"}}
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
