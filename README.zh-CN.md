# Auto Research

[English](README.md) · 简体中文

一个由 Codex 驱动的本地科研工作台：中央对话，左侧整理阶段产物，右侧查看资料和证据。

**早期试用版**，适合先体验小规模、有明确边界的研究任务。

## 让 Codex 帮我安装

把下面这句话发给 Codex：

```text
请在这台机器安装并启动 Auto Research：https://github.com/frankfengyx/auto-research。按 docs/INSTALL_WITH_CODEX.md 操作，保留我已有的文件和工具配置，验证网页及健康接口实际可用，最后告诉我本地访问地址。Codex 登录由我本人完成。
```

Codex 会按[安装指引](docs/INSTALL_WITH_CODEX.md)处理配置和启动；登录或系统权限仍可能需要你本人操作。

## 开始使用

需要 Python **3.11+**、Node.js **20+** 和可用的 Codex 账户。已在 macOS 验证，Linux 可试用；启动脚本暂不支持原生 Windows。

克隆或下载本仓库，进入项目目录后运行：

```bash
npm install -g @openai/codex@0.174.0
codex login
./scripts/setup.sh
./scripts/start.sh
```

已有 Codex 且完成登录时可跳过前两步。公开版本兼容目标是 `0.174.0`，可用 `codex --version` 查看。

打开 **http://127.0.0.1:8000**，新建研究、上传参考资料，再描述你的任务。左上角 **中文 / EN** 切换界面语言。演示项目通过单独入口打开，不会调用模型。

## 可以试什么

- 用独立 Codex 会话完成规划、小实验、复核和带证据的报告。
- 选择关键节点协作，或在限定预算内自主推进。
- 暂停、取消，之后在同一个项目中继续，保留既有记录。

想快速试跑，可上传 `examples/context-selection/benchmark.py`，使用同目录 [quickstart.txt](examples/context-selection/quickstart.txt) 的提示。它不需要 GPU，只用于检验流程，不代表真实科研 benchmark。真实任务会消耗你的 Codex 额度。

## 可选配置

默认使用本机 Codex 登录，不需要另外给本应用配置 API key。

| 环境变量 | 用途 |
|---|---|
| `AUTORESEARCH_CODEX_BIN` | 找不到 Codex 命令时，指定可执行文件路径 |
| `AUTORESEARCH_MODEL` | 覆盖 Codex 已配置的模型 |
| `AUTORESEARCH_REASONING_EFFORT` | 推理强度，默认 `medium` |
| `AUTORESEARCH_DATA_DIR` | 数据目录，默认 `./data` |
| `AUTORESEARCH_PORT` | 端口，默认 `8000` |

每轮默认最多 20 分钟、8 个 agent 步骤。数据保存在 `data/`，不包含在源码发布包中。服务只监听本机；安装在服务器时可通过 `ssh -L 8000:127.0.0.1:8000 user@server` 访问。

首版为单用户工具，暂不管理后台长训练、GPU 集群和跨项目记忆。应用重启后可以接续研究记录，但不会自动恢复训练进程。

[开发与测试](docs/DEVELOPMENT.zh-CN.md) · [MIT 许可](LICENSE)
