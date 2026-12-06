"""Optional operator limits, without implicit research or input budgets."""
from __future__ import annotations

import os


def optional_positive_int(name: str) -> int | None:
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer or unset") from exc
    if parsed <= 0:
        raise ValueError(f"{name} must be a positive integer or unset")
    return parsed


def validate_message_length(value: str) -> str:
    maximum = optional_positive_int("AUTORESEARCH_MAX_MESSAGE_CHARS")
    if maximum is not None and len(value) > maximum:
        raise ValueError(f"Message exceeds the configured limit of {maximum} characters")
    return value
