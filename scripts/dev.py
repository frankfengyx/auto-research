"""Run both local development servers and clean up their process groups."""
from __future__ import annotations

import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    processes: list[subprocess.Popen] = []
    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    try:
        processes.append(subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "autoresearch.app:app",
             "--app-dir", "backend", "--host", "127.0.0.1", "--port", "8000"],
            cwd=ROOT, start_new_session=True,
        ))
        processes.append(subprocess.Popen(
            ["npm", "run", "dev", "--", "--host", "127.0.0.1"],
            cwd=ROOT / "frontend", start_new_session=True,
        ))
        while not stopping and all(p.poll() is None for p in processes):
            time.sleep(0.2)
        return next((p.returncode for p in processes if p.returncode), 0)
    finally:
        for process in processes:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + 5
        for process in processes:
            try:
                process.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
