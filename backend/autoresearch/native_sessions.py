"""Own native app-server processes for the lifetime of a project service session.

This preserves native background work between conversation turns. It is not
process reattachment after service shutdown; callers explicitly close the pool
on shutdown and stop a project's processes when the user cancels that project.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Awaitable, Callable

from .runner import _AppServer, _subprocess_environment


Observer = Callable[[dict], Awaitable[None]]


@dataclass
class NativeSessionLease:
    key: tuple
    cwd: Path
    server: _AppServer
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    idle_stop: asyncio.Event = field(default_factory=asyncio.Event)
    idle_task: asyncio.Task | None = None
    observer: Observer | None = None
    closed: bool = False
    idle_error: Exception | None = None


class NativeSessionPool:
    def __init__(self):
        from .acp_sessions import AcpSessionPool
        self.entries: dict[tuple, NativeSessionLease] = {}
        self.closed = False
        self.acp = AcpSessionPool()

    async def acquire(self, binary: str, cwd: Path, request_timeout: float,
                      observer: Observer) -> NativeSessionLease:
        if self.closed:
            raise RuntimeError("Native session pool has shut down")
        cwd = cwd.resolve()
        # A credential/configuration environment change starts a new process;
        # the key never contains or exposes the environment's plaintext values.
        digest = hashlib.sha256(json.dumps(_subprocess_environment(), sort_keys=True,
                                           ensure_ascii=True).encode()).hexdigest()
        key = (str(cwd), str(binary), digest)
        entry = self.entries.get(key)
        if entry is None:
            entry = NativeSessionLease(key, cwd, _AppServer(binary, cwd, request_timeout))
            self.entries[key] = entry
        await entry.lock.acquire()
        if entry.closed:
            entry.lock.release()
            return await self.acquire(binary, cwd, request_timeout, observer)
        try:
            await self._stop_idle(entry)
            if entry.idle_error:
                raise RuntimeError("Could not record native background activity") from entry.idle_error
            if entry.server.failure or (entry.server.process and entry.server.process.returncode is not None):
                await entry.server.close()
                entry.server = _AppServer(binary, cwd, request_timeout)
            if entry.server.process is None:
                await entry.server.start()
            if entry.closed or self.closed:
                await entry.server.close()
                raise RuntimeError("Native session was stopped while starting")
            entry.observer = observer
            entry.server.request_timeout = request_timeout
            return entry
        except BaseException:
            await self._close(entry)
            if entry.lock.locked():
                entry.lock.release()
            raise

    async def release(self, entry: NativeSessionLease, *, keep_alive: bool) -> None:
        try:
            if keep_alive and not entry.closed and not self.closed and not entry.server.failure:
                entry.idle_stop = asyncio.Event()
                entry.idle_task = asyncio.create_task(self._drain_idle(entry))
            else:
                await self._close(entry)
        finally:
            if entry.lock.locked():
                entry.lock.release()

    async def _drain_idle(self, entry: NativeSessionLease) -> None:
        try:
            while not entry.idle_stop.is_set():
                event = asyncio.create_task(entry.server.events.get())
                stopped = asyncio.create_task(entry.idle_stop.wait())
                try:
                    done, _ = await asyncio.wait({event, stopped}, return_when=asyncio.FIRST_COMPLETED)
                    # Finish recording an event already received before handing
                    # the transport back to the next turn. Do not cancel a write.
                    if event in done and entry.observer:
                        await entry.observer(event.result())
                    if stopped in done:
                        return
                finally:
                    event.cancel()
                    stopped.cancel()
                    await asyncio.gather(event, stopped, return_exceptions=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            entry.idle_error = exc

    async def _stop_idle(self, entry: NativeSessionLease) -> None:
        entry.idle_stop.set()
        if entry.idle_task:
            await entry.idle_task
            entry.idle_task = None

    async def _close(self, entry: NativeSessionLease) -> None:
        if entry.closed:
            return
        entry.closed = True
        if self.entries.get(entry.key) is entry:
            self.entries.pop(entry.key, None)
        await self._stop_idle(entry)
        await entry.server.close()

    async def close_project(self, cwd: Path) -> None:
        root = cwd.resolve()
        await asyncio.gather(self.acp.close_project(root),
            *(self._close(entry) for entry in list(self.entries.values()) if entry.cwd == root))

    async def close_all(self) -> None:
        self.closed = True
        await asyncio.gather(self.acp.close_all(), *(self._close(entry) for entry in list(self.entries.values())))
