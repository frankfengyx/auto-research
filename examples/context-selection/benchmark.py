"""A tiny synthetic integration fixture, not a research benchmark.

Run: python benchmark.py [--selector path/to/selector.py]
A selector module exports select(task: dict, budget: int) -> list[str].
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import time

TASKS = [
    {"query": "fix retry delay in HTTP client", "files": ["README.md", "package.json", "src/ui.ts", "src/http/retry.py", "src/http/client.py"], "required": ["src/http/retry.py", "src/http/client.py"]},
    {"query": "correct user permission validation", "files": ["src/styles.css", "src/users/auth.py", "src/users/permissions.py", "README.md", "scripts/build.sh"], "required": ["src/users/auth.py", "src/users/permissions.py"]},
    {"query": "fix CSV date parsing", "files": ["docs/start.md", "src/ui.ts", "src/csv/reader.py", "src/csv/dates.py", "LICENSE"], "required": ["src/csv/reader.py", "src/csv/dates.py"]},
    {"query": "handle cache invalidation after write", "files": ["src/cache/store.py", "src/db/write.py", "README.md", "src/colors.ts", "docs/deploy.md"], "required": ["src/cache/store.py", "src/db/write.py"]},
    {"query": "fix search ranking weights", "files": ["tests/smoke.py", "src/search/rank.py", "src/search/weights.py", "docs/start.md", "package.json"], "required": ["src/search/rank.py", "src/search/weights.py"]},
    {"query": "resolve timezone in event scheduler", "files": ["src/app.py", "README.md", "src/events/scheduler.py", "src/events/timezone.py", "src/theme.css"], "required": ["src/events/scheduler.py", "src/events/timezone.py"]},
]


def baseline(task: dict, budget: int) -> list[str]:
    return task["files"][:budget]


def evaluate(selector, budget: int = 2) -> dict:
    outcomes = []
    started = time.perf_counter()
    for index, task in enumerate(TASKS):
        # Gold labels are deliberately not available to the selector.
        selected = selector({"query": task["query"], "files": list(task["files"])}, budget)
        if not isinstance(selected, list) or any(not isinstance(item, str) for item in selected):
            raise ValueError("selector must return a list of file paths")
        if len(selected) > budget or len(set(selected)) != len(selected):
            raise ValueError("selection exceeds budget or contains duplicates")
        if any(path not in task["files"] for path in selected):
            raise ValueError("selection contains unknown file paths")
        required = set(task["required"])
        outcomes.append({"task": index, "selected": selected,
                         "recall": len(required.intersection(selected)) / len(required),
                         "all_required_found": required.issubset(selected)})
    return {"fixture": "synthetic-context-selection-v1", "research_evidence": False,
            "budget_files": budget, "n_tasks": len(outcomes),
            "mean_recall": sum(row["recall"] for row in outcomes) / len(outcomes),
            "all_required_rate": sum(row["all_required_found"] for row in outcomes) / len(outcomes),
            "elapsed_seconds": time.perf_counter() - started, "outcomes": outcomes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selector", type=Path)
    parser.add_argument("--budget", type=int, default=2)
    args = parser.parse_args()
    if not 1 <= args.budget <= 5:
        parser.error("budget must be between 1 and 5")
    selector = baseline
    if args.selector:
        spec = importlib.util.spec_from_file_location("candidate", args.selector.resolve())
        if not spec or not spec.loader:
            parser.error("cannot load selector")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        selector = module.select
    print(json.dumps(evaluate(selector, args.budget), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
