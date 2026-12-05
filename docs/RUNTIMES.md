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

Qwen Code currently runs in `--bare` mode with `capabilities.web=false`: it does not support WebSearch in this integration. Use uploaded or local research materials. This restriction concerns research tools, not the remote model-service connection.

当前 Qwen Code 以 `--bare` 模式运行，`capabilities.web=false`，本接入不支持 WebSearch，适合使用已上传或本地资料开展研究。这是研究工具能力限制，模型服务本身仍需连接远端。

Codex-specific fallback variables are `AUTORESEARCH_MODEL` and `AUTORESEARCH_REASONING_EFFORT`; project selections take precedence. Prefer the project controls for routine use.

Codex 可用 `AUTORESEARCH_MODEL`、`AUTORESEARCH_REASONING_EFFORT` 设置默认值，项目内的显式选择优先。日常使用优先在项目中选择。

## Local execution and validation / 本地执行与验证范围

### Restricted Linux containers / 受限 Linux 容器

Codex readiness now includes a real execution probe on Linux. A successful login alone does not establish that its sandbox can start. Hosts that reject user namespaces may reject the native Bubblewrap sandbox.

Linux 上的 Codex 就绪检查包含真实命令执行探针。登录成功不代表沙箱可用；禁止用户命名空间的容器可能无法启动默认 Bubblewrap 沙箱。

For a managed Linux deployment, administrators can explicitly select `AUTORESEARCH_EXECUTION_BACKEND=landlock` and set `AUTORESEARCH_SANDBOX_UID` / `AUTORESEARCH_SANDBOX_GID` to a dedicated, non-root execution account. This requires Landlock ABI 3+ and system `libseccomp2`. Run `python3 backend/autoresearch/linux_sandbox.py --preflight` with those same variables before starting the service. The probe must pass; there is no unrestricted fallback.

受管理的 Linux 部署可显式设置 `AUTORESEARCH_EXECUTION_BACKEND=landlock`，并用 `AUTORESEARCH_SANDBOX_UID` / `AUTORESEARCH_SANDBOX_GID` 指定专用非 root 执行账户。需要 Landlock ABI 3+ 和系统 `libseccomp2`。启动前使用相同环境变量运行 `python3 backend/autoresearch/linux_sandbox.py --preflight`；探针失败时停止，不退回无限制运行。

In this mode, Codex keeps a native read-only policy and uses one platform-owned MCP tool for file reads and experiments. Its payload drops privileges, reads only the assigned project and system runtime paths, writes only the worker workspace, and cannot create network/Unix sockets or escape its process group. Other research roles cannot write. Additional read-only runtime/dataset directories require administrator configuration through `AUTORESEARCH_SANDBOX_READ_ROOTS` (colon-separated). Do not include credential directories. Landlock does not hide every filesystem metadata query; this mode does not provide GPU access or a resource scheduler.

此模式保留 Codex 原生只读权限，通过一个平台自带 MCP 工具读取资料、执行实验。执行子进程降权，只能读取当前项目及系统运行时目录，只有 worker 可写当前工作目录；网络、Unix socket 和脱离进程组均受内核限制。其他研究角色只读。额外运行时或数据集只读目录由管理员通过 `AUTORESEARCH_SANDBOX_READ_ROOTS` 配置（冒号分隔），不要包含凭据目录。Landlock 不完全隐藏文件存在性等元信息；该模式暂不提供 GPU 访问或资源调度。

Codex uses its app-server protocol and permission controls, with the optional managed Linux executor described above. The other three runtimes use ACP and platform-controlled local command execution. The default ACP executor requires macOS `sandbox-exec` or usable Linux `bwrap` (Bubblewrap): workspace writes are scoped, and command network access is disabled. Model-service requests run outside that command sandbox. The default executor does not provide complete filesystem read isolation.

Codex 使用 app-server 协议及其权限控制，也可选择上文的受管理 Linux 执行器；另外三家使用 ACP 接入，本地命令通过平台受控工具执行。默认 ACP 命令沙箱要求 macOS `sandbox-exec` 或可用的 Linux `bwrap`（Bubblewrap），限制工作目录写入并禁止命令联网；模型服务请求在命令沙箱之外。默认执行器不提供完整的文件系统读取隔离。

If the required sandbox is unavailable, local experiments are blocked with an error. Do not bypass this using `--yolo` or unrestricted access. Linux availability depends on both Bubblewrap installation and host permissions; Linux research execution has not been validated end to end in this preview.

缺少可用沙箱时，本地实验会明确报错停止，不使用 `--yolo` 或无限制权限绕过。Linux 既需要 Bubblewrap，也需要宿主机允许其运行；本预览版尚未完成 Linux 科研执行的全流程验证。

Protocol, model-catalog, local-tool and fixture checks establish integration behavior. They do **not** establish that new accounts can complete model calls or that scientific conclusions are correct. Codex model-catalog discovery has been checked against a real local CLI. No real-account model-call validation has been performed for the new Qwen Code, Kimi Code or WorkBuddy runners. Real tasks consume the selected provider's allowance.

协议、模型目录、本地工具及模拟测试用于检查接入行为，不能证明新账号的模型调用可用或科研结论正确。Codex 已完成真实本机 CLI 的模型目录验证；新增 Qwen Code、Kimi Code、WorkBuddy 运行器均尚未完成真实账号的模型调用验证。真实任务使用所选服务的账号额度。
