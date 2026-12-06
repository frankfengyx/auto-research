"""Execution preferences, discovery, and per-run runner construction."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RuntimeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    agent: Literal["codex", "qwen", "kimi", "workbuddy"] = "codex"
    model: str | None = Field(default=None, max_length=256)
    provider: str | None = Field(default=None, max_length=256)
    effort: str | None = Field(default=None, max_length=40)

    @field_validator("model", "provider", "effort")
    @classmethod
    def clean_name(cls, value):
        if value is not None and (not value.strip() or any(ord(c) < 32 for c in value)):
            raise ValueError("Runtime identifiers must be non-empty text without control characters")
        return value.strip() if value is not None else value


def default_runtime() -> dict:
    return RuntimeConfig().model_dump()


class RuntimeManager:
    NAMES = {"codex": "Codex", "qwen": "Qwen Code", "kimi": "Kimi Code", "workbuddy": "WorkBuddy"}

    def __init__(self, injected_runner=None):
        self.injected_runner = injected_runner
        self.factories = {}
        self.session_pool = None
        self._cache: dict[str, tuple[float, dict]] = {}

    def create(self, runtime: dict):
        config = RuntimeConfig.model_validate(runtime).model_dump()
        agent = config["agent"]
        if agent in self.factories:
            return self.factories[agent](deepcopy(config))
        if agent == "codex" and self.injected_runner is not None:
            if hasattr(self.injected_runner, "session_pool") and self.session_pool is not None:
                self.injected_runner.session_pool = self.session_pool
            return self.injected_runner
        if agent == "codex":
            from .runner import CodexRunner
            return CodexRunner(runtime=config, session_pool=self.session_pool)
        if agent == "workbuddy":
            from .workbuddy_runner import WorkBuddyRunner
            return WorkBuddyRunner(runtime=config, session_pool=self.session_pool)
        from .external_runners import KimiRunner, QwenRunner
        return {"qwen": QwenRunner, "kimi": KimiRunner}[agent](runtime=config, session_pool=self.session_pool)

    async def catalog(self, agent: str, refresh=False) -> dict:
        if agent not in self.NAMES:
            raise ValueError("Unknown runtime agent")
        cached = self._cache.get(agent)
        if cached and not refresh and time.monotonic() - cached[0] < 30:
            return deepcopy(cached[1])
        try:
            status = await self.create({**default_runtime(), "agent": agent}).status()
        except Exception as exc:
            status = {"installed": False, "ready": False, "error": str(exc)}
        result = {"id": agent, "name": self.NAMES[agent], "installed": False, "ready": False,
                  "version": None, "error": None, "default_model": None, "default_provider": None,
                  "default_effort": None, "models": [], "capabilities": {}, **status}
        self._cache[agent] = (time.monotonic(), deepcopy(result))
        return result

    async def catalogs(self, refresh=False) -> list[dict]:
        return await asyncio.gather(*(self.catalog(agent, refresh) for agent in self.NAMES))

    async def resolve(self, requested: dict) -> dict:
        config = RuntimeConfig.model_validate(requested).model_dump()
        # Existing deterministic test runners need no CLI or model discovery.
        if config["agent"] == "codex" and self.injected_runner is not None:
            return config
        # Resolve local defaults once per new batch, independently of the UI cache.
        catalog = await self.catalog(config["agent"], refresh=True)
        if not catalog["ready"]:
            raise ValueError(catalog.get("error") or f"{catalog['name']} is not ready")
        effective = {**config}
        models = catalog.get("models", [])
        if effective["model"] is None:
            effective["model"] = catalog.get("default_model")
        if effective["provider"] is None:
            if config["model"] is None:
                effective["provider"] = catalog.get("default_provider")
            else:
                # A different model must not inherit the previous model's provider.
                providers = {m["provider"] for m in models
                             if m["id"] == config["model"] and m.get("provider") is not None}
                if len(providers) == 1:
                    effective["provider"] = next(iter(providers))
        selected = [m for m in models if m["id"] == effective["model"] and
                    (m.get("provider") is None or m.get("provider") == effective["provider"])]
        if effective["effort"] is None:
            # Explicitly changing the model must not inherit the old model's effort.
            if config["model"] is None:
                effective["effort"] = catalog.get("default_effort")
            elif selected:
                effective["effort"] = selected[0].get("default_effort")
        # Catalogs are hints for defaults and selectors, not exhaustive allowlists.
        # Forward explicit choices to the native runtime, which owns validation.
        if selected and effective["effort"] is None:
            effective["effort"] = selected[0].get("default_effort")
        return RuntimeConfig.model_validate(effective).model_dump()
