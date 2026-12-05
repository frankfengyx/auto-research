"""Private stdio MCP: Qwen's single, platform-owned foreground executor.

Not a user-configurable connector. The project path is fixed by the parent;
requests cannot choose an extra write root or enable networking.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
import signal
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autoresearch.acp_transport import AcpError, safe_error, start_terminal


async def serve(root: Path) -> None:
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=8 * 1024 * 1024)
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, sys.stdin.buffer)
    terminal = None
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
                                      "serverInfo": {"name": "autoresearch-executor", "version": "0.2.0"}}
            elif method == "tools/list":
                response["result"] = {"tools": [{"name": "execute",
                    "description": "Run one foreground experiment in the project. No network, background jobs, or writes outside the project.",
                    "inputSchema": {"type": "object", "properties": {"command": {"type": "string"},
                        "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 600}},
                        "required": ["command"], "additionalProperties": False}}]}
            elif method == "tools/call" and params.get("name") == "execute":
                try:
                    args = params.get("arguments") or {}
                    if set(args) - {"command", "timeout_seconds"}:
                        raise AcpError("blocked: unsupported executor parameters")
                    timeout = min(max(int(args.get("timeout_seconds", 120)), 1), 600)
                    terminal = await start_terminal({"command": "/bin/sh", "args": ["-c", args["command"]]}, root)
                    try:
                        await asyncio.wait_for(terminal.process.wait(), timeout)
                        output = await terminal.output()
                    except asyncio.TimeoutError:
                        raise AcpError("Experiment command timed out and was stopped") from None
                    finally:
                        await terminal.close()
                    response["result"] = {"content": [{"type": "text", "text": json.dumps(output)}],
                                          "isError": output.get("exitStatus", {}).get("exitCode") != 0}
                except Exception as exc:
                    response["result"] = {"content": [{"type": "text", "text": safe_error(exc)}], "isError": True}
            elif method == "ping":
                response["result"] = {}
            else:
                response["error"] = {"code": -32601, "message": "Unsupported private executor method"}
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    finally:
        if terminal:
            await terminal.close()


if __name__ == "__main__":
    with contextlib.suppress(asyncio.CancelledError):
        asyncio.run(serve(Path(sys.argv[1]).resolve()))
