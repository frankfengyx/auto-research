# Install with your agent / 让你使用的 Agent 帮忙安装

For the agent carrying out an installation request: complete setup, startup and verification; do not stop at printing commands. **Codex, Qwen Code, Kimi Code and WorkBuddy** can each act as the installation assistant. Unless the user chooses otherwise, configure the same agent's CLI for research. Install only the chosen runtime. Check the operating-system and execution requirements in [RUNTIMES.md](RUNTIMES.md); the launch scripts do not support native Windows.

本说明供执行安装任务的 agent 使用：完成安装、启动和验证，不要只提供命令。**Codex、Qwen Code、Kimi Code 和 WorkBuddy** 都可以作为安装助手；用户未另行选择时，默认配置同一种 agent 的 CLI 用于研究，只安装所选的一家。按[运行器指南](RUNTIMES.md)核对系统和执行要求；启动脚本暂不支持原生 Windows。

1. **Source and choice / 源码与选择**

   Use the supplied checkout, or clone `https://github.com/frankfengyx/auto-research` into a new directory. Read this guide, [RUNTIMES.md](RUNTIMES.md) and the launch scripts. Preserve existing files, uncommitted changes, data and tool settings. When updating, retain the existing data directory; do not replace project files, editable skills or memory with release templates. Use the user's stated agent choice; otherwise use the current installation assistant's agent family. If neither is known, ask which agent to use while completing independent app setup. Reuse the selected CLI when available. WorkBuddy's research runtime is the `codebuddy` CLI. Do not silently switch agent families or install all four.

   优先使用现有仓库，否则克隆到新目录。先读本说明、[运行器指南](RUNTIMES.md)和启动脚本，保留已有文件、未提交修改、研究数据和工具配置。更新时保留原数据目录，不用发布模板替换用户的项目文件、skills 或记忆。优先使用用户明确选择的 agent，否则默认使用当前安装助手对应的同一家；两者均无法确定时再询问，同时继续独立的应用安装。已有对应 CLI 时直接复用。WorkBuddy 的研究运行器使用 `codebuddy` CLI。不要擅自切换到另一家，也不要默认安装全部四家。

2. **Dependencies and sign-in / 依赖与登录**

   Check Python 3.11+, npm, and Node.js: 20+ builds the UI, Qwen Code needs 22+, Kimi Code needs 22.19+; 22.19+ is recommended across choices. Check the selected CLI against the versions in [RUNTIMES.md](RUNTIMES.md). Install missing dependencies with an existing package manager within granted permissions. Do not replace the running installer or overwrite global tools/configuration. For a separate CLI version, use a user-owned npm prefix and pass the selected executable's absolute path through its `AUTORESEARCH_*_BIN` variable. Ensure its supported Node version is also on the service's `PATH`.

   检查 Python 3.11+、npm 和 Node.js：构建界面需要 20+，Qwen Code 需要 22+，Kimi Code 需要 22.19+；建议统一使用 22.19+。所选 CLI 的兼容版本见运行器指南。缺依赖时使用本机已有包管理器，在已获权限内安装；确需提权再请求。不替换正在执行安装的工具，不覆盖全局工具或配置。需要独立 CLI 版本时放在用户自己的 npm prefix，通过对应 `AUTORESEARCH_*_BIN` 指定绝对路径，并确保服务的 `PATH` 中有兼容的 Node。

   Reuse the selected CLI's local login and model configuration. If sign-in is needed, the user completes it in their own terminal/browser. Never request passwords, tokens or copied credential files. Finish app setup while waiting, but report research execution as not ready.

   复用所选 CLI 的本机登录和模型配置。需要登录时由用户本人在终端/浏览器完成，不索取密码、token 或凭据文件。等待登录时可继续安装应用，但真实研究运行仍未就绪。

3. **Install and start / 安装与启动**

   Run `./scripts/setup.sh` from the repository root, then `./scripts/start.sh` in a persistent process session. Setup creates `.venv`, installs locked dependencies and builds the UI. Record your process/session and how to stop it. Reuse a verified running instance of this checkout; do not launch another backend against its data directory.

   在仓库根目录执行 `./scripts/setup.sh`，再在可持续运行的进程会话中执行 `./scripts/start.sh`。脚本创建 `.venv`、安装锁定依赖并构建界面。记录本次启动的进程/会话和停止方式；同一仓库已有可用实例时复用，不对同一数据目录重复启动后端。

   Keep localhost binding. If port 8000 is occupied, leave the existing process alone and choose another port, e.g. `AUTORESEARCH_PORT=8001 ./scripts/start.sh`. Pass runtime paths and any required `PATH` in this same launch. Do not invoke the application's research workflow, a paid smoke test, or another agent to recursively perform installation.

   保持本机监听。8000 端口被占用时不杀用户进程，改用空闲端口，例如 `AUTORESEARCH_PORT=8001 ./scripts/start.sh`。将 CLI 路径和所需 `PATH` 一并传给此次启动。不要通过应用内研究任务、付费 smoke 测试或另一个 agent 递归执行安装。

4. **Verify / 验证**

   Against the actual port, verify `GET /api/health` returns 200 and `ok: true`, and `GET /` serves the built UI. Inspect `GET /api/runtimes?refresh=true`: find the chosen agent's `installed`, `ready`, `error` and model catalog. These routes are defined in `backend/autoresearch/app.py`. Confirm the process remains alive; open the UI if browser tools are available. Verify the selected agent's local execution support as described in RUNTIMES.md; preserve native configuration by default. If native execution cannot start, follow the documented managed backend setup rather than silently changing permissions.

   使用实际端口检查：`GET /api/health` 返回 200 且 `ok: true`；`GET /` 返回构建后的界面；从 `GET /api/runtimes?refresh=true` 检查所选 agent 的 `installed`、`ready`、`error` 和模型目录。路由位于 `backend/autoresearch/app.py`。确认服务持续存活，有浏览器工具时打开界面。按运行器指南核对本地执行支持，不为绕过缺失沙箱启用无限制执行。

   These checks send no model request, though the upstream CLI may create installation or session metadata. `ready` means local setup checks passed, not that a model or experiment succeeded. Report failed checks and remaining sign-in/setup steps accurately.

   这些检查不发送模型请求，但上游 CLI 可能生成安装或会话元数据；`ready` 只表示本机配置检查通过，不表示模型调用或实验成功。检查失败或仍需登录、配置时如实说明。

5. **Hand over / 交付**

   Managed jobs may still run after stopping the web service; inspect jobs and use project stop when the user wants experiments stopped. Give the actual URL, install directory, chosen runtime/version, verification results, and stop/restart instructions. Explain that agent/model settings are selected when creating a project; later changes apply to the next conversation turn. Messages sent during an active turn are queued. Pause interrupts the turn; after pause or service restart, the user explicitly continues. The application preserves conversation and files, without automatically replaying work or taking over external training jobs. For a remote server, provide an SSH tunnel such as `ssh -L 8000:127.0.0.1:8000 user@server`, adjusting both ports as needed; the browser uses the tunnel's local port.

   停止网页服务后 managed jobs 可能仍在运行；用户要停止实验时，先核查任务并使用项目停止操作。告诉用户实际 URL、安装目录、所选 agent 和版本、检查结果及停止/重启方式。新建项目时选择 agent 和模型，后续修改在下一对话回合生效；运行中发送的消息会排队。暂停会中断当前回合，暂停或服务重启后由用户明确继续。应用保留聊天与文件，不自动重跑，也不自动接管外部训练作业。服务器使用 SSH 转发，例如 `ssh -L 8000:127.0.0.1:8000 user@server`，按需调整两端端口，浏览器访问本地转发端口。

   Point to the editable `skills/research/SKILL.md`, `memory/user.md` and `memory/agent.md` in the project file tree. They provide optional methods and selective long-term experience; they do not impose stage approvals. New projects have no application-imposed step count or default turn timeout. Users may set an optional time limit in project preferences.

   说明项目目录中的 `skills/research/SKILL.md`、`memory/user.md` 和 `memory/agent.md` 可以编辑，用于研究建议和少量长期经验，不构成阶段审批。新项目没有应用默认的步骤额度或回合时限，可在项目偏好中显式设置时限。
