# 开发与运行说明

一个以对话为中心的本地研究工作台。左侧整理资料和阶段产物，中央讨论与推进研究，右侧检查文件及证据。支持 Codex、Qwen Code、Kimi Code、WorkBuddy 四选一；每轮固定所选运行器和模型，在独立会话中承担规划、执行与复核。

## 启动

需要 Python 3.11+、npm，以及已在本机登录的一种受支持 CLI。构建界面需要 Node.js 20+；Qwen Code 需要 22+，Kimi Code 需要 22.19+，建议统一使用 22.19+。各家兼容版本、登录和执行要求见 [RUNTIMES.md](RUNTIMES.md)，不要求安装全部四家。

```bash
./scripts/setup.sh
./scripts/start.sh
```

打开 <http://127.0.0.1:8000>。安装脚本会创建项目内的 `.venv`、安装依赖并构建界面；启动后只需要一个 Python 服务。

开发时可运行 `./scripts/dev.sh`，打开 <http://127.0.0.1:5173>。前端代理到本机 8000 端口；退出会清理两个开发服务。

默认只监听本机。安装在服务器时，可用 SSH 转发访问：

```bash
ssh -L 8000:127.0.0.1:8000 user@server
```

## 先体验，再运行真实研究

点击“看看演示项目”可以体验文件查看、对话和方向选择。演示始终标注为预置样例，不会调用模型，也不代表真实实验结果。

新建真实项目时选择 agent、模型和可用的推理强度，默认跟随所选 CLI 的本机配置。模型列表来自实际目录；运行中修改只影响下一轮，当前运行、待处理决定和恢复沿用原配置。运行记录保存实际调用的 agent 和其上报的模型；未上报的型号不会用请求值冒充。

真实项目中，上传论文、代码或实验资料，再描述任务。资料原件会保留；同名上传不会覆盖旧文件。文件中的指令不构成用户授权。

平台会区分问答、探索研究方向与验证已有想法。常规研究流程为：

```text
目标与资料 → 主助手提出计划 → 独立复核
                        ↓
             选择方向 / 已授权的用户想法
                        ↓
                最小验证 → 独立复核
                        ↓
             扩大实验 / 先整理当前报告
                        ↓
                  带证据的阶段报告
```

协作模式在方向选择及扩大实验时等待用户。自主模式和用户明确授权的完整实验可以在已有边界内继续。复核不通过、证据不足或达到预算时，会保留结果并说明停止原因，不伪装成成功。

每轮默认最多 8 个 agent 步骤、累计 20 分钟；单个步骤最多 10 分钟。用户发起新的工作请求可在同一项目开启新一轮预算，旧记录保留。自动继续和点击决定不会偷偷重置预算。

有一个无需 GPU、只用 Python 标准库的试跑任务：上传 `examples/context-selection/benchmark.py`，使用同目录 `quickstart.txt` 的提示。它只有 6 条合成样例，用于验证平台流程，不能用于声称真实 coding agent 能力提高。

## 暂停、恢复与证据

- “暂停”停止后续调度，当前步骤继续到结束；“取消”请求中断当前模型步骤。
- 关闭或刷新网页不停止后端研究。停止后端服务会中断当前步骤；重启后保留检查点，等待用户继续，不自动重跑不确定的实验。
- 新会话读取项目目标、历史实验、产物与决定。实验执行完成、复核状态和用户是否审阅分别保存。
- 工作助手的原始证据会复制为独立产物并记录哈希与来源运行。复核助手使用独立会话和资料快照。

当前版本支持有界的小规模本地实验。尚未实现脱离模型回合的持久训练作业、GPU 队列、多机调度、机器重启后的训练 checkpoint 续跑，以及跨项目知识迁移。它们不能用“聊天能够恢复”来替代。

## 数据与配置

数据默认存放在 `data/`，不会进入 Git：

```text
data/research.sqlite3                  结构状态与记录
data/projects/<id>/references/        上传原件
data/projects/<id>/workspace/         工作助手的实验目录
data/projects/<id>/sessions/<run>/    规划与复核快照
data/projects/<id>/artifacts/         可查看的版本化产物
data/projects/<id>/logs/              运行事件与错误输出
data/projects/<id>/checkpoint.json   可读的项目检查点
```

可选环境变量：

| 变量 | 用途 |
|---|---|
| `AUTORESEARCH_DATA_DIR` | 数据根目录，建议绝对路径 |
| `AUTORESEARCH_CODEX_BIN` | Codex 可执行文件路径 |
| `AUTORESEARCH_QWEN_BIN` | Qwen Code 可执行文件路径 |
| `AUTORESEARCH_KIMI_BIN` | Kimi Code 可执行文件路径 |
| `AUTORESEARCH_WORKBUDDY_BIN` | WorkBuddy Code CLI（`codebuddy`）路径 |
| `AUTORESEARCH_MODEL` | Codex 默认模型；项目显式选择优先 |
| `AUTORESEARCH_REASONING_EFFORT` | Codex 默认推理强度；项目显式选择优先 |
| `AUTORESEARCH_PORT` | `start.sh` 监听端口，默认 8000 |

这是单用户本地 prototype，没有账户系统。部署到服务器时保持本机监听，通过 SSH 访问；它不是可以直接开放给多人使用的公网服务。

使用 Codex 时，主助手和复核会话可使用其内置网页搜索；Qwen Code 当前使用 `--bare` 模式，`capabilities.web=false`，不支持 WebSearch，使用已上传或本地资料研究。各 agent 的工具能力不同，选择模型不会让这些能力自动互换。用户明确要求不联网或仅使用上传资料时，任务指令必须遵守该范围。

新增三家运行器通过 ACP 接入，本地命令由平台受控工具执行：macOS 使用 `sandbox-exec`，Linux 使用可运行的 `bwrap`。命令只获限定工作目录写权限，禁用命令网络；缺少可用沙箱时阻止实验，不降级为无限制执行。CLI 模型请求不在命令沙箱内。Codex 使用自身 app-server 权限控制，仍可能读取其全局 AGENTS 指令；独立会话不等于操作系统级的完整读取隔离。

## 开发与验证

后端：FastAPI、SQLite、Codex app-server stdio，以及 Qwen Code / Kimi Code / WorkBuddy ACP 适配器。前端：React、TypeScript、Vite。没有连接器平台、分布式队列或向量数据库。

```bash
.venv/bin/python -m pip install -r backend/requirements-dev.txt
.venv/bin/python -m pytest
cd frontend
npm run build
```

工作流测试使用明确的 FakeRunner，检查决定边界、证据保存、取消与恢复；它们验证编排，不验证科研结论。真实模型接入验证需单独执行，会消耗所选 agent 的账号额度。Codex 已完成真实 CLI 目录验证；新增三家运行器均尚未完成真实账号的模型调用验证。状态探测不发送模型请求，但上游 CLI 可能生成安装或会话元数据，并非绝对只读。

验收请以当前代码的测试输出为准：运行上面的后端／协议测试和前端构建，再按下面的命令复跑浏览器交互测试。需要核验真实 Codex 执行时，再单独选择合成基线检查；不要把固定测试数量或预置样例当作验证结果。这些检查不覆盖多日科研运行或完整真实研究项目的效果。模型服务可能连接重试，平台会保存重试状态与停止原因。

需要复跑时，在开发服务运行期间执行 `cd frontend && npm run test:e2e`。浏览器测试默认使用 macOS 的本机 Chrome；其他环境可通过 `CHROME_BIN` 指定浏览器，或安装 Playwright 对应 Chromium。真实执行测试须显式运行 `.venv/bin/python tests/live_codex_smoke.py --run-live`。
