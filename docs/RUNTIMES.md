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

In this mode, Codex retains a native read-only shell policy and uses the platform-owned MCP `execute`, `job_status` and `job_cancel` tools. The researcher can read, write and run commands within the assigned project; this is no longer split by artificial research roles. Payloads run under non-root identities, with project writes and configured read roots. GPU projects use separate numeric UID/GID pairs. CUDA additionally needs procfs writes to name its threads, as explained below. Shell networking remains unavailable. NVIDIA GPU compute nodes already exposed by the host/container are available by default (`AUTORESEARCH_SANDBOX_GPU=auto`); administrators can disable GPU access with `off`. Native web search is separate and follows the CLI's configuration (or an explicit per-turn override). Additional read-only runtimes and datasets can be configured with `AUTORESEARCH_SANDBOX_READ_ROOTS` (colon-separated); never include credential directories.

此模式保持 Codex 原生 shell 只读，通过平台 MCP 的 `execute`、`job_status`、`job_cancel` 操作项目与命令。研究 agent 可读写项目并执行程序，不再按研究角色分权。执行负载使用非 root 身份，GPU 项目各有独立 UID/GID；允许写入项目，读取系统运行时与管理员指定目录。CUDA 还需要下文说明的 procfs 线程命名写权限。命令联网仍不可用；默认 `AUTORESEARCH_SANDBOX_GPU=auto` 允许使用宿主/容器已分配的 NVIDIA 计算设备，管理员可设为 `off` 禁用；原生网页检索独立于命令网络，依 CLI 配置或明确的单轮设置启用。额外运行时、数据集目录通过 `AUTORESEARCH_SANDBOX_READ_ROOTS` 配置（冒号分隔），不得包含凭据目录。

The compatibility backend supports CPU and available NVIDIA CUDA resources. The preflight reports physical device presence, CUDA driver access, and PyTorch CUDA computation separately, including the Python executable used; missing framework dependencies do not disable CPU execution. It does not turn a GPU research goal into a toy CPU substitute: if required resources are unavailable, the agent must record that real blocker. It does not supply CPU/RAM/GPU-memory quotas, reserve exclusive GPU time, or isolate the GPU driver between projects. Landlock does not hide all filesystem metadata. This is an execution boundary for a managed research host, not a hostile multi-tenant GPU service.

兼容后端支持 CPU 与已分配的 NVIDIA CUDA 资源。预检分别报告设备是否存在、CUDA 驱动能否访问、PyTorch 能否实际运算以及所用 Python 路径；框架依赖缺失不阻止 CPU 任务。它不意味着可以把 GPU 研究目标自行改成玩具 CPU 实验。必要资源缺失时应明确记录阻塞原因。当前没有 CPU、内存、显存配额或独占 GPU 调度，也不提供项目间的 GPU 驱动隔离。Landlock 不隐藏全部文件元信息；这是受管理研究主机上的执行边界，并非面向互不信任租户的 GPU 服务。

GPU access uses the compute device nodes present in the container, including nonzero minors such as `/dev/nvidia4`; it does not assume `/dev/nvidia0`. `CUDA_VISIBLE_DEVICES` and `CUDA_DEVICE_ORDER` are preserved. Those variables select devices; the host/container device policy remains the allocation boundary. The executor enables NVIDIA RM/UVM ioctl requests while keeping filesystem-flag and terminal-control ioctls blocked. Landlock ABI 5+ additionally enforces device ioctl rights; ABI 3/4 uses the same device-open rules and seccomp filter. See the [Linux Landlock documentation](https://docs.kernel.org/userspace-api/landlock.html) and [NVIDIA UVM ioctl definitions](https://github.com/NVIDIA/open-gpu-kernel-modules/blob/main/kernel-open/nvidia-uvm/uvm_ioctl.h).

GPU 使用容器实际暴露的计算设备节点，支持 `/dev/nvidia4` 等非零编号，不假定必须是 `/dev/nvidia0`。保留 `CUDA_VISIBLE_DEVICES` 和 `CUDA_DEVICE_ORDER`；这两个变量用于选择设备，真正的分配边界仍由宿主/容器设备策略决定。执行器放行 NVIDIA RM/UVM 驱动请求，文件系统标志和终端控制 ioctl 继续禁止。Landlock ABI 5+ 额外控制设备 ioctl 权限；ABI 3/4 仍使用设备打开限制与 seccomp 过滤。实现依据见上方 Linux 与 NVIDIA 官方资料。

CUDA initializes worker threads by writing `/proc/self/task/<tid>/comm`, including from descendant processes; a rule pinned to the launcher's `/proc/self` does not cover those descendants. In GPU mode the executor therefore permits reading and writing existing procfs files (`READ_FILE`, `WRITE_FILE`, `TRUNCATE`) under `/proc`; it does not grant directory listing, file creation or deletion there. Unix ownership, separate project identities, removed capabilities and the existing syscall restrictions remain in force; other projects’ private procfs memory/environment remains protected by Unix access checks. Public process metadata can be readable. This permits writes to the process's own procfs state, not just its project files. The compatibility requirement is documented in [NVIDIA OpenShell's CUDA investigation](https://github.com/NVIDIA/OpenShell/issues/1486); it is an explicit exception rather than an unrestricted execution fallback.

CUDA 会通过写入 `/proc/self/task/<tid>/comm` 给工作线程命名，shell 启动的后代进程也需要此操作；只授权启动进程的 `/proc/self` 无法覆盖后代。GPU 模式因此在 `/proc` 下增加读取、写入已有文件的 `READ_FILE`、`WRITE_FILE`、`TRUNCATE` 权限，不增加目录列举、文件创建或删除权限。Unix 所有权、项目独立身份、移除的 capabilities 与原有系统调用限制继续生效；其他项目的私有进程内存和环境仍受 Unix 访问检查保护，公开的进程元信息可能可读。这意味着进程也能修改自己的 procfs 状态，并非只能写项目文件。兼容原因见上方 NVIDIA OpenShell 的实际调查记录。

CUDA also needs a local Unix `SOCK_SEQPACKET` listener for IPC handles. GPU mode allows that listener and its accepted-message operations; IP sockets, Unix stream/datagram sockets, outgoing `connect` and `socketpair` remain blocked. This is a local IPC exception, not internet access or support for distributed NCCL training.

CUDA 还需要本机 Unix `SOCK_SEQPACKET` 监听端点来管理 IPC 句柄。GPU 模式允许该监听端点及接收连接后的消息操作；IP socket、Unix stream/datagram socket、主动 `connect` 和 `socketpair` 仍被禁止。这是本机 IPC 兼容例外，不代表命令可以联网或已支持分布式 NCCL 训练。

GPU identity allocation requires a root-managed launcher; research commands still run without root privileges. The registry defaults to `/run/autoresearch-identities` and uses a root-owned directory with mode `0700` and files with mode `0600`. `AUTORESEARCH_SANDBOX_IDENTITY_DIR` can select another private, ownership-capable filesystem directory. Preserve this registry when moving an existing deployment: `/run` survives service restarts but normally not host/container recreation. Do not place it on a volume that reports all files as world-writable, and do not delete mappings to work around an identity conflict. On ordinary Unix filesystems, grant the assigned identity write access to its project directory and existing editable files; the executor does not recursively change ownership of your data.

GPU 身份由 root 管理的启动器分配，研究命令仍以非 root 运行。映射默认保存在 `/run/autoresearch-identities`，要求目录归 root 所有、权限 `0700`，文件权限 `0600`。可用 `AUTORESEARCH_SANDBOX_IDENTITY_DIR` 指定另一个支持真实所有权与私有权限的目录。迁移已有部署时保留此映射：`/run` 可跨服务重启保留，但通常不会跨主机/容器重建保留。不要放在所有文件都显示为全员可写的卷上，也不要通过删除映射来绕过身份冲突。普通 Unix 文件系统上，需要让分配的身份可写自己的项目目录及已有可编辑文件；执行器不会递归更改研究资料的所有权。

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
