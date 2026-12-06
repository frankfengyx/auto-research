# Auto Research

[English](README.md) · 简体中文

一个以对话为中心的本地科研工作台。使用 **Codex、Qwen Code、Kimi Code 或 WorkBuddy** 持续开展研究，在聊天旁查看资料、代码和结果。

## 让你使用的 Agent 帮忙安装

在你正在使用的 **Codex、Qwen Code、Kimi Code 或 WorkBuddy/CodeBuddy** 对话窗口中粘贴下面的提示词，将方括号替换为该 agent 的名称：

```text
请在这台机器安装并启动 Auto Research：https://github.com/frankfengyx/auto-research。我正在使用 [Codex / Qwen Code / Kimi Code / WorkBuddy]，请将同一种 agent 配置为研究运行器，优先复用已有 CLI，仅在缺少时安装。按 docs/INSTALL_WITH_AGENT.md 操作，保留已有文件和工具配置，验证网页及健康接口实际可用，最后告诉我本地访问地址。账号登录由我本人完成。
```

你使用的 agent 会按[安装指引](docs/INSTALL_WITH_AGENT.md)完成配置和启动，需要登录时由你本人操作。之后也可以在应用中切换到其他已配置的 agent。

## 开始使用

需要 Python **3.11+**、npm，以及已在本机配置账号的一种受支持 CLI。**建议 Node.js 22.19+**，以兼容四种选择；仅构建界面需要 Node.js 20+。具体执行支持取决于操作系统和运行器，见[运行器指南](docs/RUNTIMES.md)。启动脚本暂不支持原生 Windows。

1. 按[运行器指南](docs/RUNTIMES.md)安装并登录**其中一家**，已有安装可以复用。
2. 克隆或下载本仓库，进入项目目录后运行：

   ```bash
   ./scripts/setup.sh
   ./scripts/start.sh
   ```

3. 打开 **http://127.0.0.1:8000**，新建研究、选择 agent 和模型、上传资料，再描述任务。左上角 **中文 / EN** 切换界面语言。演示项目有单独入口，不会调用模型。

## 如何开展研究

Agent 根据你的目标选择方法、工具、实验和检查方式。平台没有强制的科研阶段顺序、评审审批或输出格式。自主模式鼓励它持续完成已交代的任务；协作模式按你的偏好邀请反馈。你明确提出的范围和限制始终有效。

中央是主要聊天区。左侧目录反映项目中的实际文件，点击后在右侧检查资料、代码和结果；文本文件可以编辑，保存时检查版本冲突并保留历史。

- `skills/research/SKILL.md` 是可编辑的研究建议，可以修改或删除。
- `memory/user.md` 保存你自己的经验与偏好；`memory/agent.md` 用于少量长期有用的经验及证据路径，不要求记录每次进展。
- `RESEARCH.md` 可用于项目说明。已有资料、产物和失败尝试继续保留。

运行中发送的消息会排队，当前回合结束后再处理；agent 和模型配置修改也在下一回合生效。支持时复用原生会话，需要新会话时提供已保存的聊天与项目记录路径。原生提问与权限请求会显示在对话中。暂停/停止会结束平台拥有的 agent 和实验进程；持久任务可跨正常回合结束与网页服务重启继续运行。中断后由你明确继续，先核对原任务状态，不自动重复提交。

模型列表来自所选 CLI 的本机配置或模型目录，支持时才显示推理强度。各运行器的工具和会话支持有所不同，详见[运行器指南](docs/RUNTIMES.md)。无需安装全部 agent，也不要求额外给本应用配置统一 API key。

想快速试跑，可上传 `examples/context-selection/benchmark.py`，使用同目录 [quickstart.txt](examples/context-selection/quickstart.txt) 的提示。它不需要 GPU，只用于检查实际执行，不代表真实科研 benchmark。真实任务会消耗所选 agent 的账号额度；Qwen Code、Kimi Code 和 WorkBuddy 已有协议测试，尚未完成真实账号模型调用验证。

## 可选配置

新项目没有应用默认的步骤数或回合时限，可在项目偏好中显式设置后续回合的时限。项目、聊天和文件历史保存在 `data/`，不包含在源码发布包中；root 部署的任务控制与身份映射可能另存，备份位置见运行器指南；更新应用会保留已有项目与记录。

| 环境变量 | 用途 |
|---|---|
| `AUTORESEARCH_DATA_DIR` | 数据目录，默认 `./data` |
| `AUTORESEARCH_PORT` | 端口，默认 `8000` |

CLI 路径、兼容版本与本地执行要求见[运行器指南](docs/RUNTIMES.md)。

这是单用户工具，服务只监听本机；服务器可通过 `ssh -L 8000:127.0.0.1:8000 user@server` 访问。平台管理的持久任务可跨网页服务重启；机器重启后仍需检查和恢复实验，进程管理不等于集群调度。

[开发与测试](docs/DEVELOPMENT.zh-CN.md) · [MIT 许可](LICENSE)
