# Auto Research

English · [简体中文](README.zh-CN.md)

A local, conversation-first research workspace.

**Early preview:** for small, bounded research tasks on your own machine. Choose **Codex, Qwen Code, Kimi Code, or WorkBuddy** as the agent.

## Install with your agent

Paste this prompt into the agent you already use: **Codex, Qwen Code, Kimi Code, or WorkBuddy/CodeBuddy**. Replace the bracketed choice with that agent's name:

```text
Install and start Auto Research from https://github.com/frankfengyx/auto-research on this machine. I am using [Codex / Qwen Code / Kimi Code / WorkBuddy]; configure the same agent for research, reusing its CLI if available and installing it only if needed. Follow docs/INSTALL_WITH_AGENT.md, preserve my existing files and tool configuration, verify the UI and health endpoints, and give me the local URL. Leave account sign-in to me.
```

Your agent follows [the installation guide](docs/INSTALL_WITH_AGENT.md) to set up and start the app. Complete any required account sign-in yourself. You can select another configured agent later in the app.

## Quick start

Requirements: Python **3.11+**, npm, and one supported CLI with an account configured locally. **Node.js 22.19+ is recommended** for all four choices; the UI alone requires Node.js 20+. macOS has been tested; Linux is a trial target. Native Windows is not supported by the launch scripts.

1. Install and sign in to **one** agent using [the runtime guide](docs/RUNTIMES.md). Existing installations can be reused.
2. Clone or download this repository, open its folder in a terminal, and run:

   ```bash
   ./scripts/setup.sh
   ./scripts/start.sh
   ```

3. Open **http://127.0.0.1:8000**. Create a project, select an agent and model, add references, and describe your task. Use **中文 / EN** to change the interface language. The optional demo never calls a model.

## What you can try

- Planning, small local experiments, independent review, and evidence-linked reports in separate agent sessions.
- Collaborative decisions or autonomous progress within a time and step budget.
- Agent and model settings saved per project. Changes during a run apply to the **next round**; run history records the model actually reported by the agent.
- Pause, cancel, and return to the same project with its records preserved.

Model choices come from the selected CLI's detected configuration or model catalog. Reasoning effort appears only where supported. Qwen Code currently uses local/uploaded materials without WebSearch. You do not need to install every agent or configure a separate application API key.

For a tiny no-GPU example, upload `examples/context-selection/benchmark.py` and follow [the sample prompt](examples/context-selection/quickstart.txt). It is a synthetic workflow check, not a research benchmark. Real tasks use the selected agent's account allowance. The three new agent integrations have no real-account model-call validation yet.

## Configuration

The default budget is 20 minutes and 8 agent steps per request batch. Local data stays in `data/`, which is excluded from the source release.

| Optional environment variable | Purpose |
|---|---|
| `AUTORESEARCH_DATA_DIR` | Data directory; default `./data` |
| `AUTORESEARCH_PORT` | Server port; default `8000` |

For CLI paths, supported versions, and local execution requirements, see [Runtime setup](docs/RUNTIMES.md).

The service listens on localhost; for a server, use `ssh -L 8000:127.0.0.1:8000 user@server`. This preview is single-user and does not manage detached training jobs, GPU clusters, or cross-project memory. Restarting preserves research records but does not resume a training process automatically.

[Development and tests](docs/DEVELOPMENT.md) · [MIT license](LICENSE)
