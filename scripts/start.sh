#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if [[ ! -x .venv/bin/python || ! -f frontend/dist/index.html ]]; then
  echo 'Run ./scripts/setup.sh first / 请先安装依赖并构建界面。'
  exit 1
fi

exec .venv/bin/python -m uvicorn autoresearch.app:app \
  --app-dir backend --host 127.0.0.1 --port "${AUTORESEARCH_PORT:-8000}"
