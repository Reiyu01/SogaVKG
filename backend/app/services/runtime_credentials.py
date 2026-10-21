"""Process-local development credentials; never persisted to platform state."""

from __future__ import annotations

from typing import Any

_source_passwords: dict[str, str] = {}


def remember_source_password(source_id: str, password: str) -> None:
    _source_passwords[source_id] = password


def forget_source_password(source_id: str) -> None:
    _source_passwords.pop(source_id, None)


def source_config_with_runtime_password(source: dict[str, Any]) -> dict[str, Any]:
    config = dict(source["config"])
    password = _source_passwords.get(source["id"])
    if password:
        config["password"] = password
    return config
