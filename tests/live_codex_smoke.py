"""Explicit, opt-in live test. Not collected by pytest; consumes Codex usage."""
import argparse
import asyncio
import json
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from autoresearch.runner import CodexRunner
from autoresearch.workflow import WORKER_SCHEMA


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", action="store_true", required=True)
    args = parser.parse_args()
    folder = ROOT / "test-results" / f"live-codex-{int(time.time())}"
    folder.mkdir(parents=True)
    shutil.copyfile(ROOT / "examples/context-selection/benchmark.py", folder / "benchmark.py")

    async def event(item):
        if item.get("type") in {"retrying", "error", "started", "completed"}:
            print(json.dumps({"event": item["type"], "method": item.get("method")}), flush=True)

    result = await CodexRunner(timeout_seconds=180, reasoning_effort="low").run(
        cwd=folder, role="worker", cancel_event=asyncio.Event(), on_event=event,
        output_schema=WORKER_SCHEMA,
        prompt="""这是平台的真实执行连通性验证，不是科研结论。请只在当前目录执行以下一条命令：
python3 benchmark.py > baseline.json
不要修改benchmark.py，不联网，不安装依赖，不调用其他agent，不做额外实验。
读取baseline.json确认输出，然后按要求JSON schema返回中文summary/content，
evidence只包含baseline.json，成功时outcome为completed；失败如实报告。
这是6条合成样例，不能声称真实coding agent能力提升。""",
    )
    summary = {"error": result.error, "text": result.text, "thread_created": bool(result.thread_id)}
    (folder / "verification.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    if result.error:
        raise RuntimeError(result.error)
    metrics = json.loads((folder / "baseline.json").read_text())
    assert metrics["fixture"] == "synthetic-context-selection-v1"
    assert metrics["n_tasks"] == 6 and abs(metrics["mean_recall"] - 1 / 3) < 1e-12
    summary["verified_metrics"] = metrics
    (folder / "verification.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps({"ok": True, "evidence": str(folder / "baseline.json"), "mean_recall": metrics["mean_recall"]}))


if __name__ == "__main__":
    asyncio.run(main())
