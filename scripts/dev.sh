#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if [[ ! -x .venv/bin/python || ! -d frontend/node_modules ]]; then
  echo 'Run ./scripts/setup.sh first / 请先安装依赖。'
  exit 1
fi

exec .venv/bin/python scripts/dev.py
