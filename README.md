# Auto Research

English · [简体中文](README.zh-CN.md)

A local, conversation-first research workspace powered by Codex. Discuss ideas in the center, organize research outputs on the left, and inspect sources and evidence on the right.

**Early preview:** for trying small, bounded research tasks on your own machine.

## Install with Codex

Give Codex this prompt:

```text
Install and start Auto Research from https://github.com/frankfengyx/auto-research on this machine. Follow docs/INSTALL_WITH_CODEX.md, preserve my existing files and tool configuration, verify the running UI and health endpoints, and give me the local URL. Leave any Codex sign-in to me.
```

Codex can handle setup and startup using [the installation guide](docs/INSTALL_WITH_CODEX.md). Sign-in or a system permission may still need your action.

## Quick start

Requirements: Python **3.11+**, Node.js **20+**, and a Codex account. macOS has been tested; Linux is a trial target. Native Windows is not supported by the launch scripts.

Clone or download this repository, open its folder in a terminal, then run:

```bash
npm install -g @openai/codex@0.174.0
codex login
./scripts/setup.sh
./scripts/start.sh
```

If Codex is already installed and signed in, skip the first two commands. Version `0.174.0` is the public compatibility target; use `codex --version` to check yours.

Open **http://127.0.0.1:8000**. Create a project, add references, and describe your task. Use the top-left **中文 / EN** button to change the interface language. The demo is optional and never calls a model.

## What you can try

- Planning, small local experiments, independent review, and evidence-linked reports in separate Codex sessions.
- Collaborative decisions or autonomous progress within a time and step budget.
- Pause, cancel, and return to the same project with its records preserved.

For a tiny no-GPU example, upload `examples/context-selection/benchmark.py` and follow [the sample prompt](examples/context-selection/quickstart.txt). It is a synthetic workflow check, not a real research benchmark. Real tasks use your Codex allowance.

## Configuration

No application API key setup is required; the app uses your local Codex login.

| Optional environment variable | Purpose |
|---|---|
| `AUTORESEARCH_CODEX_BIN` | Codex executable if it is not on your PATH |
| `AUTORESEARCH_MODEL` | Override the model configured in Codex |
| `AUTORESEARCH_REASONING_EFFORT` | Reasoning effort; default `medium` |
| `AUTORESEARCH_DATA_DIR` | Data directory; default `./data` |
| `AUTORESEARCH_PORT` | Server port; default `8000` |

The default budget is 20 minutes and 8 agent steps per request batch. Local data stays in `data/`, which is excluded from the source release. The service listens on localhost; for a server, use `ssh -L 8000:127.0.0.1:8000 user@server`.

This preview is single-user and does not manage detached training jobs, GPU clusters, or cross-project memory. Restarting the app preserves research records but does not resume a training process automatically.

[Development and tests](docs/DEVELOPMENT.md) · [MIT license](LICENSE)
