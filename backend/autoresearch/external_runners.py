"""Qwen Code 0.29 and Kimi Code 2.9 ACP adapters.

Official contracts: qwen-code-docs/en/developers/daemon/03-acp-bridge/;
moonshotai.github.io/kimi-code/en/reference/kimi-acp.html.
The archived Python kimi-cli/Wire protocol is deliberately not used.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib

from .acp_transport import AcpClient, AcpError, AcpRunner, safe_error


# These are built-in tool identifiers in the reviewed Qwen 0.29.4 source. Bare
# mode disables discovery (hooks, extensions, skills, memory, other MCP servers).
# Nondelegated mutation/execution tools are removed, not merely disapproved.
QWEN_DISABLED = [
    "exec", "run_shell_command", "todo_write", "save_memory", "manage_memory", "search_memory",
    "agent", "skill", "exit_plan_mode", "enter_plan_mode", "image_gen", "lsp", "ask_user_question",
    "cron_create", "cron_list", "cron_delete", "autofix_pr", "loop_wakeup", "create_sub_session",
    "list_agents", "task_stop", "task_create", "task_update", "task_list", "team_create", "team_delete",
    "team_plan_approval", "request_shutdown", "send_message", "monitor", "notebook_edit", "tool_call",
    "tool_search", "read_mcp_resource", "advisor", "enter_worktree", "exit_worktree", "workflow",
    "artifact", "record_artifact", "record_source", "report_findings", "get_goal", "update_goal",
    "omni_downsample_image", "omni_downscale_video", "omni_downsample_audio", "omni_extract_keyframes",
    "omni_extract_audio", "omni_clip_video", "omni_convert_image", "omni_transcribe_audio", "omni_clip_image",
    "omni_clip_audio", "omni_caption_image", "omni_caption_audio", "omni_ocr_image",
    "omni_understand_video_segments", "omni_recall_media_memory", "propose_goal", "zoom_image",
]


class QwenClient(AcpClient):
    def permission(self, params: dict) -> bool:
        call = params.get("toolCall") or {}
        # The only allowed external tool is our locally supplied executor. Its
        # own server validates cwd/background flags and requires the OS sandbox.
        names = [call.get("title"), call.get("toolName"), (call.get("_meta") or {}).get("toolName")]
        if any(n in {"autoresearch__execute", "mcp__autoresearch__execute", "execute (autoresearch)"} for n in names):
            return self.role == "worker"
        return super().permission(params)


class QwenRunner(AcpRunner):
    agent_id = "qwen"
    label = "Qwen Code"
    binary_name = "qwen"
    terminal_delegation = False
    client_class = QwenClient

    def catalog(self, session: dict) -> dict:
        result = super().catalog(session)
        # Qwen's opaque modelId retains provider identity. Do not parse IDs or
        # expose provider URLs/envKey; only use its public authType metadata.
        providers = {item.get("modelId"): (item.get("_meta") or {}).get("authType")
                     for item in (session.get("models") or {}).get("availableModels", [])}
        for option in session.get("configOptions") or []:
            if option.get("category") == "model":
                for item in option.get("options") or []:
                    providers.setdefault(item.get("value"), (item.get("_meta") or {}).get("authType"))
        for item in result["models"]:
            item["provider"] = providers.get(item["id"])
        result["default_provider"] = providers.get(result["default_model"])
        return result

    def capabilities(self) -> dict:
        return {**super().capabilities(), "web": False,
                "shell_transport": "platform-owned MCP foreground executor",
                "structured_output": False, "customizations": "bare mode"}

    @asynccontextmanager
    async def launch(self, cwd: Path, role: str, allow_web: bool):
        disabled = [*QWEN_DISABLED, "web_search", "web_fetch"]
        if role != "worker":
            disabled.extend(["edit", "write_file"])
        command = [self.binary, "--acp", "--bare", "--approval-mode", "default",
                   "--advisor", "off", "--extensions", "none",
                   "--exclude-tools", ",".join(disabled), "--chat-recording=false"]
        env = self.child_environment()
        servers = []
        if role == "worker":
            executor = Path(__file__).with_name("runner_mcp.py")
            # No inherited connector configuration is forwarded. trust applies
            # only to this one platform-owned, independently confined tool.
            mcp = {"mcpServers": {"autoresearch": {"command": sys.executable,
                "args": [str(executor), str(cwd)], "trust": True,
                "env": {"PYTHONPATH": str(Path(__file__).resolve().parents[1])}}}}
            command.extend(["--mcp-config", json.dumps(mcp), "--allowed-mcp-server-names", "autoresearch"])
        with tempfile.TemporaryDirectory(prefix="autoresearch-qwen-runtime-") as directory:
            env["QWEN_RUNTIME_DIR"] = directory
            yield command, env, servers


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(json.dumps(k) + " = " + _toml_value(v) for k, v in value.items() if v is not None) + " }"
    raise AcpError("Unsupported value in local model configuration")


def write_private_config(path: Path, config: dict) -> None:
    text = "\n".join(json.dumps(key) + " = " + _toml_value(value) for key, value in config.items()) + "\n"
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)


class KimiClient(AcpClient):
    def permission(self, params: dict) -> bool:
        call = params.get("toolCall") or {}
        if call.get("kind") == "fetch":
            return self.env.get("AUTORESEARCH_ALLOW_WEB") == "1"
        return super().permission(params)


class KimiRunner(AcpRunner):
    agent_id = "kimi"
    label = "Kimi Code"
    binary_name = "kimi"
    client_class = KimiClient

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.model_metadata: dict = {}

    def capabilities(self) -> dict:
        return {**super().capabilities(), "web": True, "customizations": "temporary controlled Kimi home",
                "credentials": "configured providers; shared OAuth credential storage"}

    @asynccontextmanager
    async def launch(self, cwd: Path, role: str, allow_web: bool):
        source = Path(os.environ.get("AUTORESEARCH_KIMI_HOME") or os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code").expanduser().resolve()
        config_path = source / "config.toml"
        config = {}
        if config_path.is_file():
            try:
                # Credentials remain in memory/private runtime files. Do not
                # return or log this configuration, even on a parse failure.
                with config_path.open("rb") as file:
                    original = tomllib.load(file)
                config = {key: original[key] for key in
                          ("providers", "models", "default_model", "thinking", "services") if key in original}
            except (OSError, ValueError):
                raise AcpError("Cannot read the local Kimi model configuration; repair config.toml in Kimi Code") from None
        self.model_metadata = {alias: {key: item.get(key) for key in
                              ("provider", "model", "display_name", "support_efforts", "default_effort", "capabilities")}
                               for alias, item in config.get("models", {}).items() if isinstance(item, dict)}
        # Refuse project-supplied executable customizations, instead of starting
        # them before the ACP permission handler has control.
        for path in (cwd / ".mcp.json", cwd / ".kimi-code" / "mcp.json", cwd / ".kimi-code" / "plugins"):
            if path.exists():
                raise AcpError("blocked: project Kimi MCP/plugin configuration is not enabled in Auto Research")
        with tempfile.TemporaryDirectory(prefix="autoresearch-kimi-") as directory:
            private = Path(directory)
            private.chmod(0o700)
            # Keep refresh-token rotation in the original storage. Copying tokens
            # into a disposable home would invalidate the user's original login.
            credentials = source / "credentials"
            if credentials.is_dir():
                (private / "credentials").symlink_to(credentials, target_is_directory=True)
                oauth = source / "oauth"
                oauth.mkdir(mode=0o700, exist_ok=True)
                (private / "oauth").symlink_to(oauth, target_is_directory=True)
            tools = ["Read", "Grep", "Glob"]
            if role == "worker":
                tools.extend(["Write", "Edit", "Bash"])
            if allow_web:
                tools.extend(["WebSearch", "FetchURL"])
            config.update(default_permission_mode="manual", default_plan_mode=False,
                          merge_all_available_skills=False, builtin_product_skills=False,
                          auto_session_title=False, telemetry=False,
                          tools={"enabled": tools}, hooks=[],
                          task={"keep_alive_on_exit": False, "bash_auto_background_on_timeout": False,
                                "kill_grace_period_ms": 1000},
                          loop_control={"max_steps_per_turn": 40, "max_attempts_per_step": 3})
            write_private_config(private / "config.toml", config)
            env = self.child_environment()
            env.update(KIMI_CODE_HOME=str(private), KIMI_DISABLE_TELEMETRY="1",
                       KIMI_CODE_BACKGROUND_KEEP_ALIVE_ON_EXIT="false", KIMI_CODE_BUILTIN_PRODUCT_SKILLS="false",
                       AUTORESEARCH_ALLOW_WEB="1" if allow_web else "0")
            # Model-family environment injection would bypass the user's chosen
            # catalog identity. Runtime selection is applied through ACP instead.
            for key in list(env):
                if key.startswith("KIMI_MODEL_") or key.startswith("KIMI_CODE_EXPERIMENTAL_"):
                    env.pop(key)
            yield [self.binary, "acp"], env, []

    def catalog(self, session: dict) -> dict:
        result = super().catalog(session)
        for item in result["models"]:
            meta = self.model_metadata.get(item["id"], {})
            item["provider"] = meta.get("provider")
            if meta.get("support_efforts"):
                item["efforts"] = meta["support_efforts"]
                item["default_effort"] = meta.get("default_effort")
        result["default_provider"] = self.model_metadata.get(result["default_model"], {}).get("provider")
        return result

    async def configure_session(self, client: AcpClient, session: dict, role: str) -> dict:
        resolved = await super().configure_session(client, session, role)
        provider = self.model_metadata.get(resolved["model"], {}).get("provider")
        if self.runtime.get("provider") and self.runtime["provider"] != provider:
            raise AcpError("Selected provider does not match the configured Kimi model alias")
        resolved["provider"] = provider
        return resolved
