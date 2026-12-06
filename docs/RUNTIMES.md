# Research agents / 研究运行器

Choose **one** runtime; Auto Research reuses its local CLI authentication and model settings. WorkBuddy support runs **WorkBuddy Code CLI**, whose executable is `codebuddy`; it does not remotely control the desktop app.

选择**其中一家**即可，Auto Research 复用其本机 CLI 登录与模型配置。WorkBuddy 接入的是 **WorkBuddy Code CLI**，实际命令为 `codebuddy`，不是遥控桌面应用。

## Versions and installation / 版本与安装

These are the compatibility targets used for adapter compatibility checks. Node.js **22.19+** is recommended; Python **3.11+** is required by Auto Research. Install only the selected row, and do not replace an existing global tool without checking it first.

以下为接入层核对过的兼容目标。建议 Node.js **22.19+**，应用需要 Python **3.11+**。只安装所选的一行；已有全局工具先检查，不直接覆盖。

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
- Settings are saved per project. Changing agent, model or effort during a run affects the **next round**. A started round keeps its configuration snapshot; a new round after pause/resume uses the latest saved settings.
- Run history shows the actual model reported by the agent. A requested model is not shown as proven execution when the agent did not report it. Effort dropdowns use catalog choices; custom model/provider/effort IDs can also be entered for native validation.

模型选项来自所选运行器的实际目录或本机配置，“跟随本机配置”使用该运行器的默认值，不跨 agent 套用型号。配置按项目保存，运行中修改在下一轮生效；已开始的本轮使用配置快照；暂停后重新继续属于新轮次，使用最新保存的配置。运行记录只把 agent 上报的型号标为实际执行，推理强度下拉项来自目录，也可手动输入交给原生运行器验证。

## Native tools and execution / 原生工具与执行

The platform does not define research stages, scores, mandatory reviews or role-based tool lists. Native skills, project instructions, tools and subagents remain the selected CLI's responsibility. Catalogs suggest models; explicitly configured identifiers are passed to the CLI for validation.

平台不规定科研阶段、评分、必经评审或按角色裁剪工具。原生 skills、项目指令、工具与子 agent 由所选 CLI 提供。模型目录是建议列表；显式配置的型号由原生 CLI 验证。

| Runtime | Protocol and normal execution / 协议与默认执行 |
|---|---|
| Codex | App-server; inherits local approval, sandbox, network and tool configuration / 沿用本机权限、沙箱、网络与工具配置 |
| Qwen Code | ACP; keeps native shell tools by default / 默认保留原生 shell |
| Kimi Code / WorkBuddy | ACP; delegated terminal/file calls run with ordinary OS user permissions / 委托的终端与文件调用使用普通操作系统用户权限 |

Native questions and permission requests are shown in the conversation. They come from the agent and its configuration, not from a platform research gate. Answers are returned to the original request; stop/restart closes unanswered requests honestly. Existing CLI authentication and provider configuration remain local. Secrets explicitly marked by the native question schema are redacted from saved responses.

原生提问和权限请求会显示在对话中，回答回传给原请求；这不是平台新增的科研审批。停止或重启会结束尚未回答的请求。CLI 登录、提供方配置继续保存在本机；原生 schema 标记为秘密的回答会在保存记录时脱敏。

### Compatibility execution / 兼容执行

`AUTORESEARCH_EXECUTION_BACKEND` defaults to `native`. Where native execution cannot start (for example, a container without user namespaces), explicitly select `managed`. For Codex and Qwen this adds the platform execution MCP and substitutes unavailable native shell execution. It does not change the research method.

默认后端为 `native`。如果宿主容器不能启动原生执行环境，可明确设置 `AUTORESEARCH_EXECUTION_BACKEND=managed`；Codex 和 Qwen 将使用平台执行 MCP 替代不兼容的原生 shell。这只改变命令运行方式，不规定科研方法。

**Managed is ordinary host execution, not a project filesystem sandbox.** Network sockets, package installation, multiprocessing, IPC and host-provided devices are not filtered by platform syscall rules. Commands still depend on actual OS permissions, network connectivity, dependencies and device allocation. On a normal desktop/non-root service they run as the service user. A Linux root-managed service launches them as stable, non-root project identities. Native CLI main processes retain their own permissions.

**Managed 是普通主机执行，不是项目文件系统沙箱。** 平台不通过系统调用列表禁用联网、装包、多进程、IPC 或宿主提供的设备。能否实际使用仍取决于操作系统权限、网络、依赖和设备分配。非 root 服务沿用当前用户；Linux root 服务为研究命令分配稳定的非 root 项目身份。原生 CLI 主进程仍有自己的权限。

For a root-managed service, install the running application **and Python environment** on a normal, root-owned filesystem such as `/opt`, without group/other writes. Do not execute privileged platform code from a FUSE volume reporting everything as `777`. Research data can remain on the mounted volume. The identity registry defaults to `/run/autoresearch-identities`; set `AUTORESEARCH_SANDBOX_IDENTITY_DIR` to durable private storage and preserve its mappings. On ordinary filesystems, provision write permissions for the assigned project identity; the platform does not recursively change ownership of existing research data.

root 管理的部署应把**实际运行的代码和 Python 环境**放在 `/opt` 等真实 root 所有、其他用户不可写的文件系统。不能从全为 `777` 的 FUSE 卷执行特权平台代码；研究数据仍可留在卷上。身份映射默认在 `/run/autoresearch-identities`，可通过 `AUTORESEARCH_SANDBOX_IDENTITY_DIR` 指向持久、私有目录；迁移时保留映射。普通文件系统需要为分配身份准备项目写权限；平台不递归更改已有资料的所有权。

Readiness reports physical NVIDIA devices, CUDA driver access and a real PyTorch CUDA calculation separately. The absence of PyTorch does not disable CPU work. The check describes its tested Python environment, not every virtualenv an agent may create. This is not a GPU scheduler, a hostile multi-tenant service, or a guarantee that distributed training is configured.

预检分别报告 NVIDIA 设备、CUDA 驱动访问和真实 PyTorch CUDA 运算，缺少 PyTorch 不禁用 CPU 任务。结果对应探针使用的 Python，不代表所有虚拟环境。平台不提供 GPU 调度、多租户强隔离，也不代替分布式训练环境配置。

Legacy restrictive backends remain explicit options: `landlock` on Linux, `seatbelt` on macOS and `bubblewrap` on Linux. They restrict networking and writes; Landlock also restricts syscalls. They are **not the default** and are not automatically substituted for `managed`. Existing installations configured with `landlock` keep that setting until changed. Landlock-specific variables include `AUTORESEARCH_SANDBOX_UID/GID`, `AUTORESEARCH_SANDBOX_READ_ROOTS`, `AUTORESEARCH_SANDBOX_GPU=auto|off` and the identity registry above. Its preflight is `python3 backend/autoresearch/linux_sandbox.py --preflight`.

旧的受限后端仍可显式选择：Linux 的 `landlock` / `bubblewrap`、macOS 的 `seatbelt`。它们限制联网和写入，Landlock 还限制系统调用；**都不是默认值**。旧部署已设 `landlock` 时不会被静默切换，需主动修改。相关变量和预检命令见上文。

## Continuity and long jobs / 会话接续与长任务

During normal operation, project session pools retain Codex app-server and ACP processes across completed turns. Where a new CLI process is necessary, Codex uses `thread/resume`; ACP uses `session/load` only when advertised. A genuinely missing session is recorded as `recreated`, with saved conversation and files available for reconstruction. Transport/authentication failures do not silently become new sessions. Provider-native hidden state cannot be transferred between agents.

正常一轮结束会保留项目的 Codex/ACP 进程。需重建进程时，Codex 使用 `thread/resume`，ACP 仅在声明支持时使用 `session/load`。会话确实不存在时记录 `recreated`，通过保存的对话和文件重建上下文；鉴权和连接错误不会被伪装成成功接续。不同 agent 的原生隐藏状态不能互相迁移。

Platform MCP tools are `execute`, `job_status`, `job_list`, `job_cancel`. Each command has an independent supervisor, persistent status and full output log. The tool can return after at most 30 seconds **without stopping the job**. Managed jobs survive turn completion and web-service restart while the supervisor remains alive (a service manager that kills the entire cgroup/container also kills these jobs); a new turn can list and inspect existing IDs. Host reboot does not automatically resume an experiment. Missing supervisors are reported as interrupted/unknown, never successful. No signal is sent solely using a PID read from a saved file.

平台 MCP 提供 `execute`、`job_status`、`job_list`、`job_cancel`。每条命令有独立监督进程、状态文件和完整日志；工具最多等待 30 秒返回，**并不停止任务**。独立监督进程仍运行时，任务可跨对话轮次与网页服务重启；服务管理器若清理整个 cgroup/容器也会结束任务；后续会话能查询原 job ID。主机重启不会自动恢复实验；监督进程丢失会报告中断/结果未知，不伪报成功，也不凭磁盘里的 PID 直接杀进程。

Job control data is outside the research project. `AUTORESEARCH_JOB_STATE_DIR` overrides the default `data/jobs`; on root deployments whose default volume cannot provide private permissions, the default falls back to `/opt/auto-research-jobs`. Explicit unsafe control directories fail visibly. Full logs are retained and read in pages.

任务控制文件在项目外，默认 `data/jobs`，可用 `AUTORESEARCH_JOB_STATE_DIR` 修改。root 部署默认卷不能提供私有权限时，使用 `/opt/auto-research-jobs`；显式指定的不安全控制目录会报错。完整日志保留并分页读取。

User pause/stop waits for owned native processes and managed jobs to stop, including between turns. Service shutdown closes native transports but leaves durable managed jobs running. Cleanup covers owned process groups; independently detached external services are not a cluster scheduler's workload. New chat messages during a turn currently queue for the next turn; they are not live steering.

用户点击暂停/停止会等待平台拥有的原生进程与 managed jobs 停止，一轮结束后也能操作。服务关闭会结束原生 transport，但保留持久任务。清理对象是平台拥有的进程组，不等于管理所有独立脱离的外部服务。运行中发送的新消息目前排入下一轮，尚不是即时插话。

There is no default research turn deadline, iteration count or global concurrency cap. Optional `AUTORESEARCH_MAX_CONCURRENT_RUNS`, `AUTORESEARCH_MAX_MESSAGE_CHARS`, `AUTORESEARCH_MAX_UPLOAD_MB`, `AUTORESEARCH_MAX_UPLOAD_FILES`, project minutes and `AUTORESEARCH_COMMAND_TIMEOUT_SECONDS` apply only when explicitly configured. Command `timeout_seconds` can request a shorter deadline. Protocol timeouts and UI preview pagination are separate from experiment duration.

默认不设研究轮次时限、迭代次数或全局并发上限。上述并发、消息、上传、项目分钟数、命令时限变量均只在明确配置时生效。协议握手超时、网页预览分页不等于实验时限。

## Validation scope / 验证范围

Codex has real-account product-chain checks. Qwen, Kimi and WorkBuddy have protocol and real local process tests, but no real-account model-call acceptance yet. New managed execution and continuity changes are validated locally on macOS; the unavailable RunPod host prevents renewed Linux/GPU acceptance for this revision. Earlier GPU results belong to the earlier Landlock implementation, not to new managed execution.

Codex 有真实账号产品链路验证；Qwen、Kimi、WorkBuddy 有协议与真实本地进程测试，尚无真实账号模型调用验收。本次 managed 与接续修改在 macOS 本地验证；RunPod 已停机，本次 Linux/GPU 部署尚未重新验收。旧 GPU 实测属于旧 Landlock 实现，不能充当新 managed 的证据。
