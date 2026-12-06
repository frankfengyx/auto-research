# Auto Research

English · [简体中文](README.zh-CN.md)

A local, conversation-first research workspace. Work with **Codex, Qwen Code, Kimi Code, or WorkBuddy** in a continuing conversation, with research files beside the chat.

## Install with your agent

Paste this prompt into the agent you already use: **Codex, Qwen Code, Kimi Code, or WorkBuddy/CodeBuddy**. Replace the bracketed choice with that agent's name:

```text
Install and start Auto Research from https://github.com/frankfengyx/auto-research on this machine. I am using [Codex / Qwen Code / Kimi Code / WorkBuddy]; configure the same agent for research, reusing its CLI if available and installing it only if needed. Follow docs/INSTALL_WITH_AGENT.md, preserve my existing files and tool configuration, verify the UI and health endpoints, and give me the local URL. Leave account sign-in to me.
```

Your agent follows [the installation guide](docs/INSTALL_WITH_AGENT.md) to set up and start the app. Complete any required account sign-in yourself. You can select another configured agent later in the app.

## Quick start

Requirements: Python **3.11+**, npm, and one supported CLI with an account configured locally. **Node.js 22.19+ is recommended** for all four choices; the UI alone requires Node.js 20+. Execution support depends on the operating system and runtime; see [the runtime guide](docs/RUNTIMES.md). Native Windows is not supported by the launch scripts.

1. Install and sign in to **one** agent using [the runtime guide](docs/RUNTIMES.md). Existing installations can be reused.
2. Clone or download this repository, open its folder in a terminal, and run:

   ```bash
   ./scripts/setup.sh
   ./scripts/start.sh
   ```

3. Open **http://127.0.0.1:8000**. Create a project, select an agent and model, add references, and describe your task. Use **中文 / EN** to change the interface language. The optional demo never calls a model.

## Working on research

The agent chooses methods, tools, experiments and useful checks from your goal. There is no required sequence of research stages, review approval, or output schema. Autonomous mode asks it to continue the requested work; collaborative mode asks it to involve you according to your preferences. Explicit instructions and scope limits still apply.

The center remains a conversation. Open files from the left to inspect them on the right; editable text files can be saved with conflict detection and version history. The file tree reflects actual project files, including code, results and existing materials.

- `skills/research/SKILL.md` is an editable starting point for research methods. You can change or remove it.
- `memory/user.md` holds your own experience and preferences; `memory/agent.md` is for occasional, durable lessons with useful evidence paths. Routine progress does not need to become memory.
- `RESEARCH.md` is an optional project note. Existing references, outputs and failed attempts stay available.

New messages sent during a run queue for the next turn. Agent/model changes also apply to the next turn. Native sessions are reused where supported; when a new session is needed, the agent receives paths to the saved conversation and project records. Native questions and permission requests appear in the conversation. Pause/stop closes owned agent processes and managed experiments. Managed jobs survive ordinary turn completion and web-service restart; after interruption, explicitly continue when ready and inspect existing jobs before repeating work.

Model choices come from the selected CLI's detected configuration or model catalog; reasoning effort appears only where supported. Runtime tools and session support differ—see [Runtime setup](docs/RUNTIMES.md). You do not need to install every agent or configure a separate application API key.

For a tiny no-GPU example, upload `examples/context-selection/benchmark.py` and follow [the sample prompt](examples/context-selection/quickstart.txt). It is a synthetic execution check, not a research benchmark. Real tasks use the selected agent's account allowance. Qwen Code, Kimi Code and WorkBuddy integrations have protocol tests but have not yet been validated with real-account model calls.

## Configuration

New projects have no application-imposed step count or default turn time limit. An optional time limit can be set in project preferences; it applies to subsequent turns. Projects, conversation and file history stay in `data/`, excluded from the source release; root-managed job control and identity state may live elsewhere as described in the runtime guide. Updating the application preserves existing projects and their records.

| Optional environment variable | Purpose |
|---|---|
| `AUTORESEARCH_DATA_DIR` | Data directory; default `./data` |
| `AUTORESEARCH_PORT` | Server port; default `8000` |

For CLI paths, supported versions, and local execution requirements, see [Runtime setup](docs/RUNTIMES.md).

The service is single-user and listens on localhost; for a server, use `ssh -L 8000:127.0.0.1:8000 user@server`. Managed jobs can outlive the web service; machine restart still needs explicit inspection and recovery. The app is not a cluster scheduler.

[Development and tests](docs/DEVELOPMENT.md) · [MIT license](LICENSE)
