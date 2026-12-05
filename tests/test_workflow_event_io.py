"""Slow local persistence / burst-event regression; no model or FUSE needed."""
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import tempfile

import httpx

from autoresearch.app import create_app
from autoresearch.workflow import object_schema, STRING


class BurstRunner:
    def __init__(self, count=120):
        self.count = count
        self.started = asyncio.Event()
        self.finished = False

    async def run(self, *, on_event, **kwargs):
        self.started.set()
        await asyncio.sleep(0)
        for sequence in range(self.count):
            await on_event({"type": "assistant_delta", "thread_id": "burst-thread", "sequence": sequence,
                            "delta": "fixture"})
        self.finished = True
        return SimpleNamespace(text='{"summary":"fixture complete"}', thread_id="burst-thread", error=None)


@contextmanager
def slow_event_writes(delay=.006, entered=None, release=None):
    original = Path.open
    class SlowFile:
        def __init__(self, stream): self.stream = stream
        def __enter__(self): self.stream.__enter__(); return self
        def __exit__(self, *args): return self.stream.__exit__(*args)
        def write(self, text):
            if entered is not None:
                entered.set()
                if not release.wait(3): raise TimeoutError("test persistence was not released")
            time.sleep(delay)
            return self.stream.write(text)
    def open_file(path, *args, **kwargs):
        stream = original(path, *args, **kwargs)
        return SlowFile(stream) if path.suffix == ".jsonl" and args and args[0] == "a" else stream
    with patch.object(Path, "open", open_file):
        yield


class WorkflowEventIOTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="autoresearch-event-io-")
        self.addCleanup(self.temporary.cleanup)

    async def setup_project(self, runner):
        app = create_app(Path(self.temporary.name), runner)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://testserver")
        self.addAsyncCleanup(client.aclose)
        response = await client.post("/api/projects", json={"name": "event IO fixture"})
        self.assertEqual(response.status_code, 201)
        pid = response.json()["id"]
        engine = app.state.engine
        engine.cancels[pid] = asyncio.Event()
        return app, client, engine, pid

    async def test_event_burst_keeps_health_responsive_and_logs_complete_in_order(self):
        runner = BurstRunner()
        app, client, engine, pid = await self.setup_project(runner)
        original_update = app.state.store.update
        thread_updates = []
        def delayed_update(ident, **changes):
            if set(changes) == {"thread_id"}:
                thread_updates.append(changes["thread_id"])
                time.sleep(.004)
            return original_update(ident, **changes)
        delays = []
        health_checks_during_stream = 0
        async def heartbeat():
            nonlocal health_checks_during_stream
            await runner.started.wait()
            while not runner.finished:
                before = time.monotonic()
                await asyncio.sleep(.005)
                response = await client.get("/api/health")
                self.assertEqual(response.status_code, 200)
                delays.append(time.monotonic() - before)
                if not runner.finished:
                    health_checks_during_stream += 1
        with slow_event_writes(), patch.object(app.state.store, "update", delayed_update):
            health = asyncio.create_task(heartbeat())
            run, _ = await engine.run(pid, "lead", "intake", "fixture", object_schema({"summary": STRING}))
            await health
        lines = app.state.store.safe_path(pid, f"logs/{run['id']}.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(line)["sequence"] for line in lines], list(range(runner.count)))
        evidence = {"events": len(lines), "maximum_heartbeat_seconds": round(max(delays), 4),
                    "health_checks_during_stream": health_checks_during_stream,
                    "thread_id_updates": len(thread_updates)}
        print("EVENT_IO_EVIDENCE " + json.dumps(evidence), flush=True)
        self.assertLess(max(delays), .15, evidence)
        self.assertGreater(health_checks_during_stream, 10, evidence)
        self.assertEqual(thread_updates, ["burst-thread"])

    async def test_cancellation_drains_current_write_before_finalizing_and_cannot_write_late(self):
        runner = BurstRunner(count=1)
        app, _, engine, pid = await self.setup_project(runner)
        entered, release = threading.Event(), threading.Event()
        original_update = app.state.store.update
        writes = []
        def record_update(ident, **changes):
            writes.append((ident, dict(changes)))
            return original_update(ident, **changes)
        task = None
        with slow_event_writes(delay=0, entered=entered, release=release), \
             patch.object(app.state.store, "update", record_update):
            try:
                task = asyncio.create_task(engine.run(pid, "lead", "intake", "fixture", object_schema({"summary": STRING})))
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                task.cancel()
                await asyncio.sleep(.03)
                self.assertFalse(task.done(), "cancellation must wait for the in-flight persistence operation")
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 3)
                run = app.state.store.list("run", pid)[0]
                self.assertEqual(run["status"], "cancelled")
                self.assertEqual(run["thread_id"], "burst-thread")
                final_write_count = len(writes)
                app.state.store.update(run["id"], summary="post-cancellation marker")
                await asyncio.sleep(.05)
                self.assertEqual(len(writes), final_write_count + 1, "no persistence continues after cancellation returns")
                self.assertEqual(app.state.store.get(run["id"])["summary"], "post-cancellation marker")
                lines = app.state.store.safe_path(pid, f"logs/{run['id']}.jsonl").read_text().splitlines()
                self.assertEqual([json.loads(line)["sequence"] for line in lines], [0])
            finally:
                release.set()
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def test_persistence_failure_fails_run_without_background_writes(self):
        runner = BurstRunner(count=3)
        app, _, engine, pid = await self.setup_project(runner)
        original = Path.open
        def fail_log(path, *args, **kwargs):
            if path.suffix == ".jsonl" and args and args[0] == "a":
                raise OSError("fixture log storage unavailable")
            return original(path, *args, **kwargs)
        with patch.object(Path, "open", fail_log):
            with self.assertRaisesRegex(OSError, "fixture log storage unavailable"):
                await engine.run(pid, "lead", "intake", "fixture", object_schema({"summary": STRING}))
        run = app.state.store.list("run", pid)[0]
        self.assertEqual(run["status"], "failed")
        self.assertIn("fixture log storage unavailable", run["error"])
        self.assertFalse(runner.finished)


if __name__ == "__main__":
    unittest.main()
