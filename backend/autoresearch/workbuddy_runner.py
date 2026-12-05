"""WorkBuddy Code CLI adapter (the executable is still named codebuddy).

Uses the public ACP interface, not the WorkBuddy desktop UI or private HTTP
routes. Model discovery and confirmation come from the connected CLI session.
"""
from __future__ import annotations

import json
from pathlib import Path

from .acp_transport import AcpClient, AcpError, AcpRunner


class WorkBuddyClient(AcpClient):
    async def _handle_request(self, message: dict) -> None:
        params = message.get("params") or {}
        # WorkBuddy's Bash bridge sends a shell expression, unlike ACP clients
        # that supply an executable plus args. Preserve the shared sandbox path.
        if (message.get("method") == "terminal/create" and "args" not in params
                and isinstance(params.get("command"), str)):
            message = {**message, "params": {**params, "command": "/bin/sh",
                                             "args": ["-c", params["command"]]}}
        await super()._handle_request(message)

    def permission(self, params: dict) -> bool:
        call = params.get("toolCall") or {}
        if call.get("kind") == "fetch":
            # Web tools exist only for the explicitly enabled research roles.
            enabled = self.command[self.command.index("--tools") + 1].split(",")
            return self.role != "worker" and "WebFetch" in enabled
        return super().permission(params)


class WorkBuddyRunner(AcpRunner):
    agent_id = "workbuddy"
    label = "WorkBuddy"
    binary_name = "codebuddy"
    client_class = WorkBuddyClient

    async def configure_session(self, client: AcpClient, session: dict, role: str) -> dict:
        if self.runtime.get("provider") is not None:
            raise AcpError("WorkBuddy does not expose a provider override; choose a configured model instead")
        resolved = await super().configure_session(client, session, role)
        resolved["provider"] = None
        return resolved

    def cli_command(self, cwd: Path, role: str, allow_web: bool) -> list[str]:
        # Explicit built-in allowlist excludes subagents, background jobs,
        # browser/computer access, plugins, schedulers and arbitrary MCP tools.
        tools = ["Read", "Glob", "Grep"]
        if role == "worker":
            tools += ["Edit", "Write", "Bash"]
        elif allow_web:
            tools += ["WebSearch", "WebFetch"]
        settings = {
            "disableAllHooks": True,
            "allowUntrustedFrontmatterHooks": False,
            "permissions": {"defaultMode": "default", "additionalDirectories": []},
        }
        return [self.binary, "--acp", "--acp-transport", "stdio",
                "--agent", "cli", "--permission-mode", "default",
                "--tools", ",".join(tools), "--strict-mcp-config",
                "--mcp-config", '{"mcpServers":{}}',
                "--setting-sources", "user", "--settings", json.dumps(settings),
                "--no-session-persistence"]

    def child_environment(self) -> dict[str, str]:
        environment = super().child_environment()
        for key in ("CODEBUDDY_IS_SANDBOX", "CODEBUDDY_PLUGIN_DIRS",
                    "CODEBUDDY_PERMISSION_MODE", "CODEBUDDY_SUBAGENT_PERMISSION_MODE"):
            environment.pop(key, None)
        environment.update({
            "CODEBUDDY_CODE_DISABLE_BACKGROUND_TASKS": "1",
            "CODEBUDDY_DISABLE_AUTO_MEMORY": "1",
            "CODEBUDDY_DISABLE_PARENT_MEMORY": "1",
            "CODEBUDDY_SKIP_BUILTIN_MARKETPLACE": "1",
            "CODEBUDDY_AUTO_UPDATE_THIRD_PARTY_MARKETPLACES": "0",
            "CODEBUDDY_DISABLE_HOT_RELOAD": "1",
            "CODEBUDDY_IMAGE_GEN_ENABLED": "0",
        })
        return environment

    def capabilities(self) -> dict:
        return {**super().capabilities(), "web": True,
                "integration": "WorkBuddy Code CLI ACP; not desktop automation"}
