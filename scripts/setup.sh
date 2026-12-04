#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

command -v python3 >/dev/null || { echo 'Python 3.11+ is required / 请先安装 Python 3.11+'; exit 1; }
command -v node >/dev/null || { echo 'Node.js 20+ is required / 请先安装 Node.js 20+'; exit 1; }
command -v npm >/dev/null || { echo 'npm is required / 请先安装 npm'; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ is required"'
node -e 'if (Number(process.versions.node.split(".")[0]) < 20) { console.error("Node.js 20+ is required"); process.exit(1) }'

if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install -r backend/requirements.lock
cd frontend
if [[ -f package-lock.json ]]; then
  npm ci --registry=https://registry.npmjs.org
else
  npm install --registry=https://registry.npmjs.org
fi
npm run build
echo 'Ready. Run ./scripts/start.sh from the project folder / 安装完成，请回到项目目录启动。'
