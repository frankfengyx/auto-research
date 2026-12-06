# Research agents / 研究运行器

Choose **one** runtime; Auto Research reuses its local CLI authentication and model settings. WorkBuddy support runs **WorkBuddy Code CLI**, whose executable is `codebuddy`; it does not remotely control the desktop app.

选择**其中一家**即可，Auto Research 复用其本机 CLI 登录与模型配置。WorkBuddy 接入的是 **WorkBuddy Code CLI**，实际命令为 `codebuddy`，不是遥控桌面应用。

## Versions and installation / 版本与安装

These are the compatibility targets checked for this preview. Node.js **22.19+** is recommended; Python **3.11+** is required by Auto Research. Install only the selected row, and do not replace an existing global tool without checking it first.

以下为本预览版检查过的兼容目标。建议 Node.js **22.19+**，应用需要 Python **3.11+**。只安装所选的一行；已有全局工具先检查，不直接覆盖。

| Agent | npm package and version | Executable | Node requirement | Optional executable path |
|---|---|---|---|---|
| Codex | `@openai/codex@0.174.0` | `codex` | App UI: 20+ | `AUTORESEARCH_CODEX_BIN` |
| Qwen Code | `@qwen-code/qwen-code@0.29.4` | `qwen` | 22+ | `AUTORESEARCH_QWEN_BIN` |
| Kimi Code | `@moonshot-ai/kimi-code@2.9.0` | `kimi` | 22.19+ | `AUTORESEARCH_KIMI_BIN` |
| WorkBuddy | `@tencent-ai/codebuddy-code@2.189.0` | `codebuddy` | Use 22.19+ | `AUTORESEARCH_WORKBUDDY_BIN` |

Install a chosen package with `npm install -g <package-and-version>` **only if a global install is appropriate**. For an isolated installation, use a separate directory you own:

全局安装适合你的环境时，使用 `npm install -g <包名和版本>`；需要独立安装时，放入自己拥有的单独目录：

```bash
# Example: isolated Qwen Code / 示例：独立安装 Qwen Code
npm install --prefix "$HOME/.local/share/auto-research-runtimes/qwen" @qwen-code/qwen-code@0.29.4
AUTORESEARCH_QWEN_BIN="$HOME/.local/share/auto-research-runtimes/qwen/node_modules/.bin/qwen" ./scripts/start.sh
```

Use the corresponding package and binary variable for another agent. The service must inherit a `PATH` containing a compatible Node executable; specifying the CLI path alone does not select its Node version. Existing local provider settings remain in effect.

其他 agent 替换对应包和路径变量。服务的 `PATH` 必须包含兼容的 Node；仅指定 CLI 路径并不会选择 Node 版本。已有本机提供方配置继续生效。

## Sign in and check / 登录与检查

Use the selected executable in your own terminal to complete its official interactive sign-in/setup. Codex supports `codex login`; for the other agents, launch `qwen`, `kimi` or `codebuddy` and follow the CLI's sign-in instructions. Use the absolute executable path instead if you installed it separately. Auto Research never needs your password or a copied token.

在自己的终端用所选命令完成官方交互登录/配置：Codex 可运行 `codex login`；其他 agent 启动 `qwen`、`kimi` 或 `codebuddy`，按 CLI 提示完成登录。独立安装时使用相应绝对路径。无需将密码或复制的 token 提交给 Auto Research。

Start Auto Research, open a project's runtime settings, and select **Check again / 重新检查**. `GET /api/runtimes?refresh=true` reports installation, readiness, errors and available model choices without running a model. The upstream CLI may still create installation or session metadata during discovery; this is not a strictly read-only operation. CLI authentication formats can change; if setup is not recognized, inspect the reported error before running research.

启动应用后，在项目运行配置中点击“重新检查”。上述接口在不调用模型的情况下返回安装、就绪、错误和可选模型；上游 CLI 在探测时仍可能生成安装或会话元数据，因此并非绝对只读操作；登录配置未被识别时先查看错误信息。

## Models and rounds / 模型与研究轮次

- Model choices come from the selected runtime's detected catalog or local configuration. **Use local configuration / 跟随本机配置** follows that runtime's default; model identifiers are not interchangeable across agents.
- Settings are saved per project. Changing agent, model or effort during a run affects the **next round**. The current round, pending decisions and resumed work keep the configuration fixed when their batch began.
- Run history shows the actual model reported by the agent. A requested model is not shown as proven execution when the agent did not report it. Effort controls appear only for models with supported choices.

模型选项来自所选运行器的实际目录或本机配置，“跟随本机配置”使用该运行器的默认值，不跨 agent 套用型号。配置按项目保存，运行中修改在下一轮生效；本轮、待处理决定及恢复任务沿用原配置。运行记录只把 agent 上报的型号标为实际执行，支持时才显示推理强度选项。

All four adapters preserve native skills, project instructions, planning, memory and subagent tools. No tool allowlist is imposed just because a turn is labelled lead, worker or reviewer. Native connectors and hooks follow the user's CLI configuration; these agent processes are not a whole-machine security sandbox. Uploaded research documents remain evidence, not higher-priority instructions.

四家接入保留原生 skills、项目指令、规划、记忆和子 agent，不再按 lead / worker / reviewer 强制裁剪能力。原生连接器与 hooks 沿用用户自己的 CLI 配置；agent 主进程本身并非整机隔离环境。上传的研究资料只作为证据，不提升为上层指令。

### Session continuity / 会话接续

| Runtime | Continuation | Execution path |
|---|---|---|
| Codex | Persisted `thread/start` then `thread/resume` | Native workspace sandbox; optional managed Landlock MCP on restricted Linux |
| Qwen Code | ACP `session/load` when advertised by the CLI | Native shell tools replaced by the platform MCP executor because this CLI does not delegate terminals |
| Kimi Code | ACP `session/load` when advertised by the CLI | ACP terminal delegation; native Kimi home and session storage preserved |
| WorkBuddy | ACP `session/load` when advertised by the CLI | ACP terminal delegation; native session persistence preserved |

The run records `session_continuity=new/resumed/recreated`. A missing native session, or an ACP runtime without load capability, is explicitly marked `recreated` and reconstructs context from `.autoresearch/context.json` and `.autoresearch/conversation.md`. Authentication, provider and transport failures do **not** silently create a replacement session. Switching agent requires that agent's own session; platform history is portable, hidden native state is not.

运行记录区分新会话、原会话接续和上下文重建。原生会话明确不存在，或 ACP 未声明加载能力时，标记 `recreated`，读取项目中的上下文与完整对话文件接续；鉴权、提供方或连接错误不会悄悄新建替代会话。切换 agent 使用它自己的会话；平台保存的历史可迁移，原生隐藏状态不能跨厂商搬运。

Codex-specific fallback variables are `AUTORESEARCH_MODEL` and `AUTORESEARCH_REASONING_EFFORT`; project selections take precedence. Prefer the project controls for routine use.

Codex 可用 `AUTORESEARCH_MODEL`、`AUTORESEARCH_REASONING_EFFORT` 设置默认值，项目内的显式选择优先。日常使用优先在项目中选择。

## Local execution and validation / 本地执行与验证范围

### Restricted Linux containers / 受限 Linux 容器

Codex readiness now includes a real execution probe on Linux. A successful login alone does not establish that its sandbox can start. Hosts that reject user namespaces may reject the native Bubblewrap sandbox.

Linux 上的 Codex 就绪检查包含真实命令执行探针。登录成功不代表沙箱可用；禁止用户命名空间的容器可能无法启动默认 Bubblewrap 沙箱。

For a managed Linux deployment, administrators can explicitly select `AUTORESEARCH_EXECUTION_BACKEND=landlock` and set `AUTORESEARCH_SANDBOX_UID` / `AUTORESEARCH_SANDBOX_GID` to a dedicated, non-root execution account. This requires Landlock ABI 3+ and system `libseccomp2`. Run `python3 backend/autoresearch/linux_sandbox.py --preflight` with those same variables before starting the service. The probe must pass; there is no unrestricted fallback.

受管理的 Linux 部署可显式设置 `AUTORESEARCH_EXECUTION_BACKEND=landlock`，并用 `AUTORESEARCH_SANDBOX_UID` / `AUTORESEARCH_SANDBOX_GID` 指定专用非 root 执行账户。需要 Landlock ABI 3+ 和系统 `libseccomp2`。启动前使用相同环境变量运行 `python3 backend/autoresearch/linux_sandbox.py --preflight`；探针失败时停止，不退回无限制运行。

In this mode, Codex retains a native read-only shell policy and uses the platform-owned MCP `execute`, `job_status` and `job_cancel` tools. The researcher can read, write and run commands within the assigned project; this is no longer split by artificial research roles. Payloads run as a dedicated non-root identity, with project writes and configured read roots. Shell network and GPU-device access remain unavailable. Native web search is separate and follows the CLI's configuration (or an explicit per-turn override). Additional read-only runtimes and datasets can be configured with `AUTORESEARCH_SANDBOX_READ_ROOTS` (colon-separated); never include credential directories.

此模式保持 Codex 原生 shell 只读，通过平台 MCP 的 `execute`、`job_status`、`job_cancel` 操作项目与命令。研究 agent 可读写项目并执行程序，不再按研究角色分权。执行负载使用专用非 root 身份，写入仅限项目，读取仅限系统运行时与管理员指定目录。**命令联网和 GPU 设备目前仍不可用**；原生网页检索独立于命令网络，依 CLI 配置或明确的单轮设置启用。额外运行时、数据集目录通过 `AUTORESEARCH_SANDBOX_READ_ROOTS` 配置（冒号分隔），不得包含凭据目录。

The compatibility backend is suitable for CPU work using available tools/data. It does not turn a GPU research goal into a toy CPU substitute: if required resources are unavailable, the agent must record that real blocker. It does not supply CPU/RAM quotas or a GPU scheduler. Landlock does not hide all filesystem metadata.

这个兼容后端适合使用现有工具与数据开展 CPU 工作；它不意味着可以把 GPU 研究目标自行改成玩具 CPU 实验。必要资源缺失时应明确记录阻塞原因。当前没有 CPU/内存配额或 GPU 调度器，Landlock 也不隐藏全部文件元信息。

### Long operations / 长操作

Runner turns and commands have no implicit total wall-clock deadline. Application/user budgets still apply when explicitly configured. For the managed MCP executor, an administrator may set `AUTORESEARCH_COMMAND_TIMEOUT_SECONDS`; a command may request a shorter `timeout_seconds`. Native CLI command timeout controls remain native settings. A transport handshake timeout is separate from research duration.

runner 与命令没有默认总时长截止；应用或用户显式设置的预算仍然有效。托管 MCP 执行器支持管理员设置 `AUTORESEARCH_COMMAND_TIMEOUT_SECONDS`，单个命令也可给出更短的 `timeout_seconds`；原生 CLI 命令自身的超时仍由原生设置控制。协议握手超时不等于研究任务时限。

The managed executor waits at most 30 seconds per RPC, then returns a `job_id` with its current status. Poll `job_status` and preserve output/checkpoints in project files. A running response is **not** completed evidence; check its terminal status and exit code. Multiple owned jobs are supported. These processes are cleaned up when their owning runner ends or is cancelled. Native conversation resume does not resurrect an OS process after a server restart: inspect existing jobs/checkpoints before restarting work.

托管执行器每次工具调用最多等待 30 秒，然后返回 `job_id` 和当前状态；长任务继续执行，通过 `job_status` 查询，重要输出和检查点写入项目文件。`running` 不是完成证据，必须核对终态和退出码。可并行管理多个任务，但所属 runner 结束或取消时会清理它们。恢复对话不等于恢复服务器重启前的操作系统进程；接续时要先检查任务和检查点。

Codex uses its app-server protocol and permission controls, with the optional managed Linux executor described above. The other three runtimes use ACP and platform-controlled local command execution. The ACP executor requires macOS `sandbox-exec`, usable Linux `bwrap` (Bubblewrap), or the explicitly selected Landlock backend: workspace writes are scoped, and command network access is disabled. Model-service requests run outside that command sandbox. The default executor does not provide complete filesystem read isolation.

Codex 使用 app-server 协议及其权限控制，也可选择上文的受管理 Linux 执行器；另外三家使用 ACP 接入，本地命令通过平台受控工具执行。ACP 命令沙箱要求 macOS `sandbox-exec`、可用的 Linux `bwrap`（Bubblewrap），或明确配置的 Landlock 后端，限制工作目录写入并禁止命令联网；模型服务请求在命令沙箱之外。默认执行器不提供完整的文件系统读取隔离。

If the required sandbox is unavailable, local experiments are blocked with an error. Do not bypass this using `--yolo` or unrestricted access. Linux availability depends on both Bubblewrap installation and host permissions; this runner revision must be validated on the deployment host before claiming end-to-end execution support.

缺少可用沙箱时，本地实验会明确报错停止，不使用 `--yolo` 或无限制权限绕过。Linux 既需要 Bubblewrap，也需要宿主机允许其运行；本次 runner 改造仍需在部署主机验证后，才能宣称相应完整流程可用。

Protocol, model-catalog, local-tool and fixture checks establish integration behavior. They do **not** establish that new accounts can complete model calls or that scientific conclusions are correct. Codex model-catalog discovery has been checked against a real local CLI. No real-account model-call validation has been performed for the new Qwen Code, Kimi Code or WorkBuddy runners. Real tasks consume the selected provider's allowance.

协议、模型目录、本地工具及模拟测试用于检查接入行为，不能证明新账号的模型调用可用或科研结论正确。Codex 已完成真实本机 CLI 的模型目录验证；新增 Qwen Code、Kimi Code、WorkBuddy 运行器均尚未完成真实账号的模型调用验证。真实任务使用所选服务的账号额度。

Protocol references: [Codex app-server](https://learn.chatgpt.com/docs/app-server), [ACP v1 session setup and loading](https://agentclientprotocol.com/protocol/v1/session-setup). The adapters use the actual advertised protocol capabilities; availability of a native feature does not guarantee every installed CLI implements it identically.

协议依据见上方官方文档。接入以实际声明的协议能力为准，不把四家原生功能视为完全等价。本轮 session 续接、错误分支和执行器生命周期有本地协议/真实子进程测试；Qwen、Kimi、WorkBuddy 未进行真实账号模型调用。
