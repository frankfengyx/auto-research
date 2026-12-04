# Development

Python/FastAPI/SQLite backend, React/TypeScript/Vite frontend, Codex app-server runner.

```bash
./scripts/setup.sh
.venv/bin/python -m pip install -r backend/requirements-dev.txt
./scripts/dev.sh
```

Development UI: http://127.0.0.1:5173. API: http://127.0.0.1:8000.

## Checks

```bash
.venv/bin/python -m pytest
cd frontend
npm run build
npm run test:e2e
```

Browser checks need the development servers running. They use local Chrome on macOS, `CHROME_BIN` if specified, or Playwright Chromium (`npx playwright install chromium`). They do not call a model. Unit and workflow tests use explicit fixtures, not scientific results.

To opt into a real Codex call: `.venv/bin/python tests/live_codex_smoke.py --run-live` from the repository root. This consumes Codex usage and writes its synthetic baseline evidence under `test-results/`.

## Source package

```bash
python3 scripts/package.py
```

This creates a source ZIP and SHA-256 file in `dist/`, using an explicit file allowlist. It excludes research notes, reference repositories, accounts, local configuration, run data, installed dependencies and build caches. Users build the UI with `setup.sh` after extracting it.

## Runtime boundaries

SQLite is canonical. Project checkpoints are derived files. Model sessions are fresh; review snapshots contain the relevant references and evidence. Codex may still load its global AGENTS instructions; fresh sessions do not imply complete filesystem read isolation.

The runner limits workers to local execution, disables external app connectors and leaves scheduling to the backend. Detached compute jobs and multi-user hosting are out of scope. Launch a single backend process for a data directory; do not run multiple uvicorn workers against it.
