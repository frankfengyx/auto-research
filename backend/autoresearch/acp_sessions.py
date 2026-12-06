"""Project-scoped lifetime for ACP agents and their delegated terminals."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path


@dataclass
class AcpSessionLease:
    key: tuple
    cwd: Path
    client: object
    launch_context: object
    servers: list
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    sessions: dict = field(default_factory=dict)
    closed: bool = False


class AcpSessionPool:
    def __init__(self):
        self.entries = {}
        self.closed = False

    async def acquire(self, runner, cwd: Path, role: str, allow_web: bool, on_event):
        if self.closed:
            raise RuntimeError("ACP session pool has shut down")
        launch = runner.launch(cwd, role, allow_web)
        command, env, servers = await launch.__aenter__()
        digest = hashlib.sha256(json.dumps([command, env, servers], sort_keys=True).encode()).hexdigest()
        key = (str(cwd.resolve()), runner.agent_id, digest)
        entry = self.entries.get(key)
        if entry is None:
            client = runner.client_class(command, cwd, env, role, on_event,
                                         runner.request_timeout, runner.terminal_delegation)
            entry = AcpSessionLease(key, cwd.resolve(), client, launch, servers)
            self.entries[key] = entry
        else:
            await launch.__aexit__(None, None, None)
        await entry.lock.acquire()
        if entry.closed:
            entry.lock.release()
            return await self.acquire(runner, cwd, role, allow_web, on_event)
        try:
            client = entry.client
            if client.failure or (client.process and client.process.returncode is not None):
                await client.close()
                client = runner.client_class(command, cwd, env, role, on_event,
                                             runner.request_timeout, runner.terminal_delegation)
                entry.client = client
                entry.sessions.clear()
            if client.process is None:
                await client.start()
            if entry.closed or self.closed:
                await client.close()
                raise RuntimeError("ACP session was stopped while starting")
            client.role, client.on_event = role, on_event
            client.request_timeout = runner.request_timeout
            client.text.clear()
            client.answer.clear()
            return entry
        except BaseException:
            await self._close(entry)
            if entry.lock.locked():
                entry.lock.release()
            raise

    async def release(self, entry, *, keep_alive: bool):
        try:
            entry.client.turn_active = False
            if not keep_alive or self.closed or entry.client.failure:
                await self._close(entry)
        finally:
            if entry.lock.locked():
                entry.lock.release()

    async def _close(self, entry):
        if entry.closed:
            return
        entry.closed = True
        if self.entries.get(entry.key) is entry:
            self.entries.pop(entry.key, None)
        try:
            await entry.client.close()
        finally:
            await entry.launch_context.__aexit__(None, None, None)

    async def close_project(self, cwd: Path):
        await asyncio.gather(*(self._close(entry) for entry in list(self.entries.values())
                               if entry.cwd == cwd.resolve()))

    async def close_all(self):
        self.closed = True
        await asyncio.gather(*(self._close(entry) for entry in list(self.entries.values())))
