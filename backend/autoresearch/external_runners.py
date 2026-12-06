"""Qwen Code 0.29 and Kimi Code 2.9 ACP adapters.

Official contracts: qwen-code-docs/en/developers/daemon/03-acp-bridge/;
moonshotai.github.io/kimi-code/en/reference/kimi-acp.html.
The archived Python kimi-cli/Wire protocol is deliberately not used.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sys
import tomllib

from .acp_transport import AcpClient, AcpError, AcpRunner


# Qwen does not delegate its native shell to the ACP client. Replace only that
# shell with the project-confined MCP executor; retain native planning, skills,
# memory, subagents and configured connectors.
QWEN_DISABLED = ["exec", "run_shell_command"]


class QwenClient(AcpClient):
    def permission(self, params: dict) -> bool:
        call = params.get("toolCall") or {}
        # These exact names refer to our sandboxed, platform-owned executor.
        names = [call.get("title"), call.get("toolName"), (call.get("_meta") or {}).get("toolName")]
        allowed = {name for tool in ("execute", "job_status", "job_cancel") for name in
                   (f"autoresearch__{tool}", f"mcp__autoresearch__{tool}", f"{tool} (autoresearch)")}
        if any(n in allowed for n in names):
            return True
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
        return {**super().capabilities(), "web": True,
                "shell_transport": "platform-owned MCP managed jobs",
                "structured_output": False, "customizations": "native configuration"}

    @asynccontextmanager
    async def launch(self, cwd: Path, role: str, allow_web: bool):
        disabled = [*QWEN_DISABLED]
        if not allow_web:
            disabled.extend(["web_search", "web_fetch"])
        command = [self.binary, "--acp", "--approval-mode", "default",
                   "--exclude-tools", ",".join(disabled)]
        env = self.child_environment()
        env["AUTORESEARCH_ALLOW_WEB"] = "1" if allow_web else "0"
        executor = Path(__file__).with_name("runner_mcp.py")
        mcp_env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1])}
        for key in ("AUTORESEARCH_EXECUTION_BACKEND", "AUTORESEARCH_SANDBOX_READ_ROOTS",
                    "AUTORESEARCH_COMMAND_TIMEOUT_SECONDS"):
            if key in env:
                mcp_env[key] = env[key]
        mcp = {"mcpServers": {"autoresearch": {"command": sys.executable,
            "args": [str(executor), str(cwd)], "trust": True, "env": mcp_env}}}
        command.extend(["--mcp-config", json.dumps(mcp)])
        yield command, env, []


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
        return {**super().capabilities(), "web": True, "customizations": "native Kimi home",
                "credentials": "configured native providers and credential storage"}

    @asynccontextmanager
    async def launch(self, cwd: Path, role: str, allow_web: bool):
        source = Path(os.environ.get("AUTORESEARCH_KIMI_HOME") or os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code").expanduser().resolve()
        config_path = source / "config.toml"
        config = {}
        if config_path.is_file():
            try:
                # Read only public model metadata; never rewrite native settings
                # or copy credentials into temporary homes that lose sessions.
                with config_path.open("rb") as file:
                    config = tomllib.load(file)
            except (OSError, ValueError):
                raise AcpError("Cannot read the local Kimi model configuration; repair config.toml in Kimi Code") from None
        self.model_metadata = {alias: {key: item.get(key) for key in
                              ("provider", "model", "display_name", "support_efforts", "default_effort", "capabilities")}
                               for alias, item in config.get("models", {}).items() if isinstance(item, dict)}
        env = self.child_environment()
        env.update(KIMI_CODE_HOME=str(source), AUTORESEARCH_ALLOW_WEB="1" if allow_web else "0")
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
