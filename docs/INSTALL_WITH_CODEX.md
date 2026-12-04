# Install with Codex / 让 Codex 帮你安装

For the Codex agent carrying out an installation request. Complete setup, start the service, and verify it; do not stop at printing commands. macOS is tested; Linux is a trial target. Native Windows is not supported by these scripts.

本说明供接受安装请求的 Codex 执行。请完成安装、启动和验证，不要只提供命令。macOS 已验证，Linux 可试用；这些脚本不支持原生 Windows。

1. **Get the source / 获取源码**

   Use the checkout the user supplied, or clone `https://github.com/frankfengyx/auto-research` into a new directory. Read this guide and the launch scripts before running them. Preserve existing files, uncommitted changes, research data and tool settings; do not reset or overwrite an existing directory.

   优先使用用户提供的现有仓库，否则将 `https://github.com/frankfengyx/auto-research` 克隆到新目录。先阅读本说明和启动脚本，保留已有文件、未提交修改、研究数据和工具配置，不重置或覆盖现有目录。

2. **Check prerequisites / 检查依赖与登录**

   Check `python3 --version` (3.11+), `node --version` (20+), `npm --version`, and `codex --version`. The public compatibility target is `@openai/codex@0.174.0`. Use the machine's existing package manager to install missing prerequisites within the granted permissions; request elevated permission only when needed. Do not replace the running Codex or overwrite a user's global installation/configuration. If a separate Codex version is needed, install it under a separate user-owned npm prefix and pass its absolute executable path as `AUTORESEARCH_CODEX_BIN` when starting the service.

   检查 Python 3.11+、Node.js 20+、npm 和 Codex 版本，公开兼容目标为 `@openai/codex@0.174.0`。缺依赖时优先使用本机已有包管理器，在已获权限范围内安装；确需提权再请求。不替换正在运行的 Codex，不覆盖用户的全局工具或配置；需要单独版本时安装到独立的用户 npm prefix，并在启动时通过 `AUTORESEARCH_CODEX_BIN` 传入其可执行文件绝对路径。

   Reuse an existing Codex login. If sign-in is required, let the user complete `codex login` with the selected executable in their own terminal/browser. Never request passwords, tokens or copied credential files. You can finish installing the app while awaiting sign-in, but report that research execution is not ready yet.

   复用已有登录；需要登录时，由用户本人在终端/浏览器完成所选 Codex 的 `login`。不要索取密码、token 或凭据文件。等待登录期间可完成应用安装，但要明确真实研究运行尚未就绪。

3. **Install and start / 安装与启动**

   From the repository root, run `./scripts/setup.sh`; it creates `.venv`, installs locked dependencies and builds the UI. Then run `./scripts/start.sh` in a persistent terminal/process session. It listens on `127.0.0.1:8000`. Record the process/session you started and how to stop it. If a verified instance of this checkout already runs, reuse it rather than launching a second backend against the same data directory.

   在仓库根目录执行 `./scripts/setup.sh`，由脚本创建 `.venv`、安装锁定依赖并构建界面；然后在可持续运行的终端/进程会话中执行 `./scripts/start.sh`。默认监听 `127.0.0.1:8000`。记录本次启动的进程/会话及停止方式；若已确认同一仓库的实例在运行，复用它，不对同一数据目录重复启动后端。

   If the port belongs to another process, leave it alone and choose a free port, for example `AUTORESEARCH_PORT=8001 ./scripts/start.sh`. Keep localhost binding. Use the chosen Codex path and other required environment variables in this same launch. Do not invoke the app's research workflow, a paid smoke test, or another agent to recursively run this installation.

   端口被其他进程占用时不要杀进程，选择空闲端口，例如 `AUTORESEARCH_PORT=8001 ./scripts/start.sh`；保持本机监听，将所选 Codex 路径等环境变量一并传给此次启动。不要通过应用内研究任务、付费 smoke 测试或另一个 agent 递归执行安装。

4. **Verify the running service / 验证实际运行**

   Use HTTP requests against the chosen port: `GET /api/health` must return HTTP 200 with `ok: true`; `GET /` must serve the built UI; inspect `GET /api/status` and its `codex.ready`/`error` fields. These routes are defined in `backend/autoresearch/app.py`. Check that the process remains alive after startup; if browser tools are available, open the UI too. Status checks do not call a model, and a successful login check does not prove a research task succeeded. Report any failing check and its cause instead of claiming installation is complete.

   用所选端口发起 HTTP 请求：`GET /api/health` 应返回 200 且 `ok: true`；`GET /` 应返回构建后的界面；检查 `GET /api/status` 的 `codex.ready` 和 `error`。实际路由位于 `backend/autoresearch/app.py`。确认服务启动后持续存活；有浏览器工具时再打开界面。状态检查不调用模型，登录正常也不等于研究任务验证通过。检查失败时说明原因，不宣称安装完成。

5. **Hand over / 交付访问方式**

   Give the actual local URL, install directory, observed versions/check results, and the stop/restart command or session. For a remote server, keep localhost binding and give an SSH tunnel, such as `ssh -L 8000:127.0.0.1:8000 user@server`; adjust local and server ports as needed. The browser uses the tunnel's local port. State any remaining user action, such as sign-in.

   告诉用户实际本地 URL、安装目录、已检查的版本和结果，以及停止/重启命令或会话。服务器部署仍保持本机监听，提供 SSH 转发，例如 `ssh -L 8000:127.0.0.1:8000 user@server`，按需调整本地与服务器端口；浏览器访问转发的本地端口。明确尚需用户完成的操作，例如登录。
