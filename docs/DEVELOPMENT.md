# Development

Python/FastAPI/SQLite backend, React/TypeScript/Vite frontend. Codex uses app-server stdio; Qwen Code, Kimi Code and WorkBuddy use ACP adapters. Install and authenticate only one research agent; see [runtime versions and setup](RUNTIMES.md). Python 3.11+ is required, and Node.js 22.19+ is recommended (UI build: 20+).

```bash
./scripts/setup.sh
.venv/bin/python -m pip install -r backend/requirements-dev.txt
./scripts/dev.sh
```

Development UI: http://127.0.0.1:5173. API: http://127.0.0.1:8000. The launcher stops the processes it starts when you exit. Keep one backend process per data directory.

`GET /api/runtimes` exposes detected agents and model catalogs; `?refresh=true` bypasses the discovery cache without sending a model request. Upstream CLIs may still create installation or session metadata during probing. Projects store preferred `runtime` settings. A batch fixes `batch_runtime`; changing preferences via `PATCH /api/projects/{id}/runtime` affects the next round, without resetting budgets or pending decisions. Runs retain requested and actually reported settings separately.

## Checks

```bash
.venv/bin/python -m pytest
cd frontend
npm run build
npm run test:e2e
```

Browser checks need the development servers running. They use local Chrome on macOS, `CHROME_BIN` if specified, or Playwright Chromium (`npx playwright install chromium`). They do not call a model: runtime-selection checks intercept their APIs, while demo and reference checks use a test service. Use a separate data directory for browser QA. Unit, protocol and workflow tests use explicit fixtures, not scientific results. Check the current output rather than relying on a fixed test count.

To opt into a real Codex call: `.venv/bin/python tests/live_codex_smoke.py --run-live` from the repository root. This consumes Codex usage and writes its synthetic baseline evidence under `test-results/`. Codex catalog discovery has been checked against a real CLI; the new Qwen Code, Kimi Code and WorkBuddy runners have no real-account model-call validation; protocol or catalog checks alone do not establish that a model call will succeed.

## Source package

```bash
python3 scripts/package.py
```

This creates a source ZIP and SHA-256 file in `dist/`, using an explicit file allowlist. It excludes research notes, reference repositories, accounts, local configuration, run data, installed dependencies and build caches. Users build the UI with `setup.sh` after extracting it.

## Runtime boundaries

SQLite is canonical. Project checkpoints are derived files. Model sessions are fresh; review snapshots contain the relevant references and evidence. Codex may still load its global AGENTS instructions; fresh sessions do not imply complete filesystem read isolation.

Scheduling stays in the backend. Codex uses its native permission controls. The other adapters route local commands through a platform-controlled sandbox: macOS `sandbox-exec` or usable Linux `bwrap`, scoped workspace writes and no command network access. Model-service requests remain outside that command sandbox. A missing sandbox blocks experiments; it must not trigger unrestricted fallback. These controls are not complete filesystem read isolation, and Linux research execution is not yet verified end to end.

Tool capabilities differ by agent. Qwen Code runs with `--bare` and reports `capabilities.web=false`; this integration has no WebSearch and uses uploaded/local research materials. WorkBuddy integration runs the `codebuddy` CLI, not the desktop application. Detached compute jobs and multi-user hosting remain out of scope. Do not run multiple uvicorn workers against one data directory.
