# 开发与运行说明

后端使用 Python、FastAPI 和 SQLite，前端使用 React、TypeScript 和 Vite。Codex 通过 app-server stdio 接入，Qwen Code、Kimi Code 和 WorkBuddy 通过 ACP 适配器接入。只需安装并登录其中一家，兼容版本见 [RUNTIMES.md](RUNTIMES.md)。需要 Python 3.11+，建议 Node.js 22.19+；仅构建界面需要 Node.js 20+。

```bash
./scripts/setup.sh
.venv/bin/python -m pip install -r backend/requirements-dev.txt
./scripts/dev.sh
```

开发界面为 http://127.0.0.1:5173，API 为 http://127.0.0.1:8000。退出开发脚本时会清理其启动的进程。同一数据目录只运行一个后端进程，不使用多个 uvicorn worker。普通使用可运行 `./scripts/start.sh`，直接访问 8000 端口。

## 职责边界

`workflow.py` 管理对话回合、消息排队、运行器选择、中断和背景保存，不规定科研阶段、评审批准、固定角色或模型输出格式。Agent 决定如何研究用户目标，可以使用自己的规划、skills 和子 agent。协作或自主模式是参与方式的建议，不是后端关卡。

每个项目按运行器保存原生会话 ID。Codex 恢复原 thread；ACP 在运行器支持时加载原 session。会话不支持加载或已不存在时，可借助 `.autoresearch/context.json`、`.autoresearch/conversation.md` 和实际文件建立新会话。认证或网络错误仍按错误处理，不偷偷丢弃原会话重新开始。运行记录区分恢复和重建；这不等于自动恢复外部训练进程。

`GET /api/runtimes` 返回实际检测到的 agent 与模型目录；`?refresh=true` 刷新缓存，不发送模型请求，但上游 CLI 可能生成安装或会话元数据。项目保存偏好的 `runtime`，通过 `PATCH /api/projects/{id}/runtime` 修改后对下一回合生效；当前回合保持已选择的配置。运行记录分别保存请求配置与运行器实际报告的配置。

新项目默认使用自主建议，没有固定步骤额度或回合时限。`max_minutes` 是用户可显式设置的单回合时限，设置修改在后续回合生效。运行中发送的消息排到下一回合；暂停或取消会中断当前回合。服务重启保留中断记录，等待用户明确继续，不自动重跑状态不明的实验。

## 文件与记忆

Agent 的工作目录为 `data/projects/<id>/`。SQLite 保存项目、消息和运行元信息，普通文件保存研究内容。升级保留已有资料、产物、日志和失败记录；`checkpoint.json` 继续作为可读摘要，不是唯一证据来源。

```text
data/research.sqlite3
data/projects/<id>/references/          上传原件
data/projects/<id>/skills/research/     可编辑的初始 SKILL.md
data/projects/<id>/memory/user.md       用户维护的经验
data/projects/<id>/memory/agent.md      少量长期经验
data/projects/<id>/RESEARCH.md          可选项目说明
data/projects/<id>/.autoresearch/       接续用的聊天和背景
data/projects/<id>/logs/                运行事件
data/projects/<id>/artifacts/           既有注册产物
data/projects/<id>/workspace/           既有实验文件
data/history/<id>/                     agent 工作目录外的文本版本
```

`WorkspaceService` 只初始化一次默认文件。用户修改或删除后不会强制恢复。初始 skill 提供研究方法和选择性记忆建议，没有必经顺序、固定格式、记忆条数或质量门槛。用户可在界面编辑这些文件；记忆用来指向长期经验及证据，不能代替原始数据。

文件 API 动态列出真实文件，跳过内部和依赖目录，拒绝通过符号链接越界。UTF-8 文本编辑上限为 2 MiB，保存时用预期 SHA-256 检测冲突；缺少哈希表示只能新建。界面保存会保留文本版本；回合前后也会捕获 skills、memory 和 `RESEARCH.md` 的变化，不复制全部大型实验结果。Markdown 使用项目相对链接，例如 `[结果](workspace/results.json)`，可在右侧直接打开。

## 验证

```bash
.venv/bin/python -m pytest
cd frontend
npm run build
npm run test:e2e
```

浏览器检查使用独立测试服务和数据目录。默认使用 macOS 本机 Chrome，也可通过 `CHROME_BIN` 指定浏览器，或安装 Playwright Chromium（`npx playwright install chromium`）。单元、协议和流程测试使用明确的 fixture，不代表科研结论；以当前测试输出为准，不依赖固定数量。

需要真实 Codex 调用时，可在服务运行期间从仓库根目录显式执行 `.venv/bin/python tests/live_codex_smoke.py --run-live`。它会消耗账号额度，创建一个小型测试项目，并输出项目、运行和文件标识供检查。需要核对实际数据和报告，不能仅凭回合结束断定实验有效。Qwen Code、Kimi Code 和 WorkBuddy 有协议测试，本次发布尚无真实账号模型调用验证。

## 执行与打包

不同运行器的原生会话配置和工具能力不同。应用保留受支持的原生工具和 skills，委托的命令默认使用普通操作系统权限。原生执行环境无法启动时可显式选择 managed 兼容执行；旧受限后端保留为可选设置；具体能力、长命令处理和操作系统要求见 [RUNTIMES.md](RUNTIMES.md)。

服务为单用户本地工具，远端使用时通过 SSH 转发访问。关闭网页不会停止研究，停止服务会关闭原生 transport，但宿主仍运行时，持久 managed jobs 可以继续。文件和对话继续保留；恢复前需核对实际进程状态，不能假定训练作业仍在运行。

```bash
python3 scripts/package.py --list
python3 scripts/package.py
```

打包器使用明确的文件白名单，检查符号链接、个人路径和可识别的凭据，再在 `dist/` 生成源码 ZIP 与 SHA-256。研究笔记、参考仓库、账号、运行数据、已安装依赖和构建缓存均不进入发布包。解压后通过 `setup.sh` 构建界面。
