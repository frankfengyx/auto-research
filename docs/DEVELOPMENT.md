# Development

Python/FastAPI/SQLite backend, React/TypeScript/Vite frontend. Codex uses app-server stdio; Qwen Code, Kimi Code and WorkBuddy use ACP adapters. Install and authenticate one research agent; see [runtime versions and setup](RUNTIMES.md). Python 3.11+ is required, and Node.js 22.19+ is recommended (UI build: 20+).

```bash
./scripts/setup.sh
.venv/bin/python -m pip install -r backend/requirements-dev.txt
./scripts/dev.sh
```

Development UI: http://127.0.0.1:5173. API: http://127.0.0.1:8000. The launcher stops the processes it starts when you exit. Keep one backend process per data directory; do not use multiple uvicorn workers against it.

## Responsibility boundaries

`workflow.py` manages conversation turns, queued messages, runtime selection, cancellation and saved context. It does not prescribe research stages, scientific approval, fixed agent roles or structured model responses. The agent determines how to investigate the user's goal and may use its native planning, skills and subagents. Collaborative/autonomous mode is guidance about user involvement, not a backend gate.

Each project retains a native session ID per runtime. Codex resumes its thread; ACP uses session loading where the runtime supports it. An unsupported or missing session can be recreated using `.autoresearch/context.json`, `.autoresearch/conversation.md` and the actual project files. A session error is not a reason to silently discard context; authentication and network errors remain errors. The run records whether continuity was resumed or recreated. This is conversation continuity, not automatic recovery of an external training process.

`GET /api/runtimes` exposes detected agents and model catalogs; `?refresh=true` bypasses the discovery cache without sending a model request. Upstream CLIs may create installation or session metadata. Projects store preferred `runtime` settings. `PATCH /api/projects/{id}/runtime` affects the next turn; an active turn retains its chosen configuration. Runs retain requested and actually reported settings separately.

New projects default to autonomous guidance without a fixed step budget or turn timeout. `max_minutes` is an optional per-turn limit, selected explicitly in project settings. Settings changes apply to subsequent turns. Messages arriving during a turn are queued. Pause/cancel interrupts the active turn; server startup preserves interrupted records and waits for an explicit continuation. The application does not replay an uncertain experiment automatically.

## Files and memory

The agent's working directory is `data/projects/<id>/`. SQLite stores project/message/run metadata; ordinary files hold research content. Existing references, artifacts, logs, and prior failures are preserved when upgrading. `checkpoint.json` remains a readable summary, not the only source of research evidence.

```text
data/research.sqlite3
data/projects/<id>/references/          uploaded originals
data/projects/<id>/skills/research/     editable starter SKILL.md
data/projects/<id>/memory/user.md       user-maintained experience
data/projects/<id>/memory/agent.md      selective durable lessons
data/projects/<id>/RESEARCH.md          optional project note
data/projects/<id>/.autoresearch/       conversation/context for continuity
data/projects/<id>/logs/                runtime events
data/projects/<id>/artifacts/           existing registered outputs
data/projects/<id>/workspace/           existing experiment files
data/history/<id>/                     text versions outside agent cwd
```

`WorkspaceService` initializes the starter files once. User edits or deletion do not trigger replacement. The starter skill recommends useful research methods and selective memory, with no mandatory sequence, format, number of memories or quality gate. These files can be edited in the UI; memory is a pointer to durable lessons and evidence, not a replacement for original data.

The file API lists actual project files, skips internal/dependency directories and refuses symlink traversal. Editable UTF-8 text is limited to 2 MiB. Saves use an expected SHA-256 to detect conflicts; a missing hash means create-only. UI saves retain text versions; before/after-turn capture also records changes to skills, memory and `RESEARCH.md`. It does not copy every large experiment output into history. Use project-relative Markdown links such as `[Results](workspace/results.json)` to open files in the side viewer.

## Checks

```bash
.venv/bin/python -m pytest
cd frontend
npm run build
npm run test:e2e
```

Browser checks need a test service running and a separate data directory. They use local Chrome on macOS, `CHROME_BIN` if specified, or Playwright Chromium (`npx playwright install chromium`). Unit, protocol and workflow tests use explicit fixtures and do not establish scientific results. Check current test output rather than a fixed test count.

To opt into a real Codex call against a running service: `.venv/bin/python tests/live_codex_smoke.py --run-live` from the repository root. This consumes account usage, creates a small project, and prints its project/run/file identifiers for inspection. Verify the actual saved measurements and report; a completed turn alone is not a validated experiment. Qwen Code, Kimi Code and WorkBuddy have protocol tests, but no real-account model-call validation in this release.

## Execution and packaging

Native session configuration and tool capabilities vary by runtime. The application retains supported native tools and skills; delegated commands normally use ordinary OS permissions. Explicit managed compatibility execution is available when native execution cannot start; legacy restrictive backends remain opt-in. See [RUNTIMES.md](RUNTIMES.md) for exact capabilities, long-command handling and operating-system requirements.

The service is single-user and listens on localhost. For remote use, forward its port over SSH. Closing a browser does not stop research, service shutdown closes native transports but durable managed jobs can keep running while the host remains alive. Files and conversation survive; continuing requires checking actual process state, not assuming a training job survived.

```bash
python3 scripts/package.py --list
python3 scripts/package.py
```

The packager checks an explicit allowlist for symlinks, personal paths and recognizable credentials, then creates a source ZIP and SHA-256 file in `dist/`. Research notes, reference repositories, accounts, run data, installed dependencies and build caches are excluded. Users build the UI with `setup.sh` after extraction.
