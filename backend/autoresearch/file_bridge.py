"""ACP text file operations, executed as the same OS identity as commands."""
from __future__ import annotations

import itertools
import json
from pathlib import Path
import sys


def main():
    request = json.load(sys.stdin)
    path = Path(request["path"])
    if request["operation"] == "read":
        start = max(0, int(request.get("line", 1)) - 1)
        end = start + max(0, int(request["limit"])) if request.get("limit") is not None else None
        with path.open(encoding="utf-8") as stream:
            content = "".join(itertools.islice(stream, start, end))
        result = {"content": content}
    elif request["operation"] == "write":
        if not isinstance(request.get("content"), str):
            raise TypeError("File content must be text")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(request["content"], encoding="utf-8")
        result = {}
    else:
        raise ValueError("Unknown file operation")
    json.dump(result, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        json.dump({"error": str(exc), "error_type": type(exc).__name__}, sys.stdout)
        sys.exit(1)
