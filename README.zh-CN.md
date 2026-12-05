# Auto Research

[English](README.md) · 简体中文

一个本地科研工作台

**早期试用版**，适合小规模、有明确边界的研究任务。支持选择 **Codex、Qwen Code、Kimi Code 或 WorkBuddy**。

## 让你使用的 Agent 帮忙安装

在你正在使用的 **Codex、Qwen Code、Kimi Code 或 WorkBuddy/CodeBuddy** 对话窗口中粘贴下面的提示词，将方括号替换为该 agent 的名称：

```text
请在这台机器安装并启动 Auto Research：https://github.com/frankfengyx/auto-research。我正在使用 [Codex / Qwen Code / Kimi Code / WorkBuddy]，请将同一种 agent 配置为研究运行器，优先复用已有 CLI，仅在缺少时安装。按 docs/INSTALL_WITH_AGENT.md 操作，保留已有文件和工具配置，验证网页及健康接口实际可用，最后告诉我本地访问地址。账号登录由我本人完成。
```

你使用的 agent 会按[安装指引](docs/INSTALL_WITH_AGENT.md)完成配置和启动，需要登录时由你本人操作。之后也可以在应用中切换到其他已配置的 agent。

## 开始使用

需要 Python **3.11+**、npm，以及已在本机配置账号的一种受支持 CLI。**建议 Node.js 22.19+**，以兼容四种选择；仅构建界面需要 Node.js 20+。已在 macOS 验证，Linux 可试用；启动脚本暂不支持原生 Windows。

1. 按[运行器指南](docs/RUNTIMES.md)安装并登录**其中一家**，已有安装可以复用。
2. 克隆或下载本仓库，进入项目目录后运行：

   ```bash
   ./scripts/setup.sh
   ./scripts/start.sh
   ```

3. 打开 **http://127.0.0.1:8000**，新建研究、选择 agent 和模型、上传资料，再描述任务。左上角 **中文 / EN** 切换界面语言。演示项目有单独入口，不会调用模型。

## 可以试什么

- 用独立 agent 会话完成规划、小实验、复核和带证据的报告。
- 选择关键节点协作，或在限定预算内自主推进。
- 按项目保存 agent 和模型配置；运行中修改在**下一轮**生效，运行记录显示 agent 实际上报的型号。
- 暂停、取消，之后在同一个项目中继续，保留既有记录。

模型列表来自所选 CLI 的本机配置或模型目录；支持时才显示推理强度。当前 Qwen Code 仅使用本地或上传资料，不支持 WebSearch。无需安装全部 agent，也不要求额外给本应用配置统一 API key。

想快速试跑，可上传 `examples/context-selection/benchmark.py`，使用同目录 [quickstart.txt](examples/context-selection/quickstart.txt) 的提示。它不需要 GPU，只用于检查流程，不代表真实科研 benchmark。真实任务会消耗所选 agent 的账号额度；新增三家 agent 均尚未完成真实账号的模型调用验证。

## 可选配置

每轮默认最多 20 分钟、8 个 agent 步骤。数据保存在 `data/`，不包含在源码发布包中。

| 环境变量 | 用途 |
|---|---|
| `AUTORESEARCH_DATA_DIR` | 数据目录，默认 `./data` |
| `AUTORESEARCH_PORT` | 端口，默认 `8000` |

CLI 路径、兼容版本与本地执行要求见[运行器指南](docs/RUNTIMES.md)。

服务只监听本机；服务器可通过 `ssh -L 8000:127.0.0.1:8000 user@server` 访问。当前为单用户工具，暂不管理后台长训练、GPU 集群和跨项目记忆。应用重启后可以接续研究记录，但不会自动恢复训练进程。

[开发与测试](docs/DEVELOPMENT.zh-CN.md) · [MIT 许可](LICENSE)
