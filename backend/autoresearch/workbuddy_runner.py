"""WorkBuddy Code CLI adapter (the executable is still named codebuddy).

Uses the public ACP interface, not the WorkBuddy desktop UI or private HTTP
routes. Model discovery and confirmation come from the connected CLI session.
"""
from __future__ import annotations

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
        # Keep native tool discovery, skills, memory, hooks and session storage.
        # Never opt into bypassPermissions; ACP enforces delegated execution.
        return [self.binary, "--acp", "--acp-transport", "stdio",
                "--permission-mode", "default"]

    def child_environment(self) -> dict[str, str]:
        environment = super().child_environment()
        for key in ("CODEBUDDY_IS_SANDBOX", "CODEBUDDY_PERMISSION_MODE",
                    "CODEBUDDY_SUBAGENT_PERMISSION_MODE"):
            environment.pop(key, None)
        return environment

    def capabilities(self) -> dict:
        return {**super().capabilities(), "web": True,
                "integration": "WorkBuddy Code CLI ACP; not desktop automation"}
