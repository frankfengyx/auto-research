"""Opt-in real product-chain check against a running server; consumes agent usage."""
import argparse
import json
from pathlib import Path
import time
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", action="store_true", required=True)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--model")
    parser.add_argument("--minutes", type=int, default=15)
    args = parser.parse_args()
    def api(path, data=None, method=None):
        request = urllib.request.Request(args.url + path, data=json.dumps(data).encode() if data is not None else None,
                                         headers={"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    project = api("/api/projects", {"name": "Live product verification", "mode": "autonomous", "language": "en",
                    "max_minutes": args.minutes, "runtime": {"agent": "codex", "model": args.model}})
    pid = project["id"]
    prefix = f"/api/projects/{pid}"
    specification = """This is an execution check, not a scientific benchmark. Compare ordinary sum and math.fsum on
[1e16, 1.0, -1e16], [1.0, 2.0, 3.0], and ten copies of 0.1. Use Decimal.from_float at sufficient
precision to calculate each represented input's exact sum, measure absolute errors, save the source
and results.json, and write report.md with methods, the three actual results, limitations and file links.
Run the implementation, inspect results, and complete the report without a user approval step.
No third-party dependency, network access or expensive computation is needed for this specific check.
"""
    api(prefix + "/file", {"path": "references/check.txt", "text": specification, "expected_sha256": None}, "PUT")
    api(prefix + "/messages", {"content": "Please complete the experiment in references/check.txt, using the project research guidance as useful. This is a small product verification task."})
    deadline = time.monotonic() + args.minutes * 60 + 60
    while time.monotonic() < deadline:
        detail = api(prefix)
        if detail["project"]["status"] != "running":
            break
        time.sleep(2)
    else:
        raise RuntimeError(f"Still running: {pid}; inspect before cancelling")
    result = {"project_id": pid, "status": detail["project"]["status"],
              "runs": [{k: r.get(k) for k in ("id", "status", "thread_id", "resolved_runtime", "error")} for r in detail["runs"]],
              "files": [f["path"] for f in api(prefix + "/files")["files"]]}
    print(json.dumps(result, indent=2))
    if result["status"] != "idle" or not any(p.endswith("report.md") for p in result["files"]):
        raise RuntimeError("Product check did not produce a report; inspect the saved run")
    print("Inspect the reported result files to verify the measurements; a completed turn alone is not a validated experiment.")


if __name__ == "__main__":
    main()
