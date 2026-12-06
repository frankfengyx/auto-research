"""Explicit command budgets. An absent admin limit means no platform time cap."""
from __future__ import annotations
import math
import os


def command_timeout_limit() -> float | None:
    raw = os.environ.get("AUTORESEARCH_COMMAND_TIMEOUT_SECONDS")
    if raw is None or not raw.strip():
        return None
    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("AUTORESEARCH_COMMAND_TIMEOUT_SECONDS must be a positive number")
    return value


def effective_command_timeout(requested: float | None) -> float | None:
    if requested is not None:
        requested = float(requested)
        if not math.isfinite(requested) or requested <= 0:
            raise ValueError("timeout_seconds must be a positive number")
    limit = command_timeout_limit()
    return min(requested, limit) if requested is not None and limit is not None else (requested if requested is not None else limit)
