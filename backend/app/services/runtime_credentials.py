"""Encrypted, project-scoped credentials for external data sources."""

from __future__ import annotations

import json
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import PLATFORM_STATE_DATABASE_URL
from app.repositories.platform_state import PlatformStateRepository

_state = PlatformStateRepository(PLATFORM_STATE_DATABASE_URL)


def _fernet() -> Fernet:
    key = os.getenv("SOGAVKG_TOKEN_ENCRYPTION_KEY", "")
    if not key:
        raise RuntimeError("請在後端環境設定 SOGAVKG_TOKEN_ENCRYPTION_KEY，才能安全儲存資料來源憑證。")
    try:
        return Fernet(key.encode())
    except Exception as error:
        raise RuntimeError("SOGAVKG_TOKEN_ENCRYPTION_KEY 必須是 Fernet URL-safe base64 金鑰。") from error


def ensure_credential_encryption_available() -> None:
    _fernet()


def _credential_type(source: dict[str, Any]) -> str | None:
    return {"postgresql": "postgres_password", "google_sheets": "google_service_account", "http_json": "http_api_credential"}.get(source.get("source_type"))


def _encrypt(source: dict[str, Any], credential_type: str, value: str) -> str:
    payload = json.dumps({
        "source_id": source["id"], "project_id": source["project_id"],
        "credential_type": credential_type, "value": value,
    }, ensure_ascii=False).encode()
    return _fernet().encrypt(payload).decode()


def store_source_credential(source: dict[str, Any], credential_type: str, value: str) -> None:
    """Encrypt before persistence; plaintext is never stored in source config."""
    if not source.get("project_id"):
        raise ValueError("外部資料來源必須屬於一個專案才能儲存憑證。")
    encrypted = _encrypt(source, credential_type, value)
    _state.save_source_credential(source["id"], source["project_id"], credential_type, encrypted)


def store_user_source_credential(source: dict[str, Any], credential_type: str, value: str) -> None:
    owner_user_id = source.get("owner_user_id")
    if not owner_user_id:
        raise ValueError("通用資料來源必須有明確擁有者才能保存憑證。")
    payload = json.dumps({"source_id": source["id"], "owner_user_id": owner_user_id, "credential_type": credential_type, "value": value}, ensure_ascii=False).encode()
    _state.save_user_source_credential(source["id"], owner_user_id, credential_type, _fernet().encrypt(payload).decode())


def user_source_config_with_runtime_secret(source: dict[str, Any]) -> dict[str, Any]:
    """Resolve a user-owned connector secret only in memory for its owner."""
    config = dict(source["config"])
    if source.get("source_type") == "http_json" and config.get("auth_type", "none") == "none":
        return config
    row = _state.get_user_source_credential(source["id"], source["owner_user_id"])
    if not row:
        raise RuntimeError("此通用資料來源沒有已保存的連線憑證。")
    try:
        payload = json.loads(_fernet().decrypt(row["encrypted_value"].encode()).decode())
    except (InvalidToken, ValueError, json.JSONDecodeError) as error:
        raise RuntimeError("資料來源憑證無法解密；請確認平台加密金鑰。") from error
    expected_type = _credential_type(source)
    if payload.get("source_id") != source["id"] or payload.get("owner_user_id") != source["owner_user_id"] or payload.get("credential_type") != expected_type:
        raise RuntimeError("資料來源憑證的擁有者或類型不符。")
    if source.get("source_type") == "postgresql":
        config["password"] = payload["value"]
    elif source.get("source_type") == "google_sheets":
        try:
            config["service_account_info"] = json.loads(payload["value"])
        except json.JSONDecodeError as error:
            raise RuntimeError("Google Service Account 憑證不是有效 JSON。") from error
    elif source.get("source_type") == "http_json":
        try:
            config["api_credential"] = json.loads(payload["value"])
        except json.JSONDecodeError as error:
            raise RuntimeError("HTTP JSON API 憑證格式無效。") from error
    return config


def _decrypt(source: dict[str, Any], credential_type: str) -> str | None:
    if not source.get("project_id"):
        return None
    encrypted = _state.get_source_credential(source["id"], source["project_id"], credential_type)
    if not encrypted:
        return None
    try:
        payload = json.loads(_fernet().decrypt(encrypted.encode()).decode())
    except (InvalidToken, ValueError, json.JSONDecodeError) as error:
        raise RuntimeError("資料來源憑證無法解密；請確認 SOGAVKG_TOKEN_ENCRYPTION_KEY 與儲存憑證時相同。") from error
    if payload.get("source_id") != source["id"] or payload.get("project_id") != source["project_id"] or payload.get("credential_type") != credential_type:
        raise RuntimeError("資料來源憑證的專案範圍不符。")
    return payload.get("value")


def remember_source_password(source_id: str, password: str) -> None:
    """Compatibility wrapper retained for existing callers; now encrypted at rest."""
    source = _state.get_source(source_id)
    if not source:
        raise ValueError("資料來源不存在。")
    store_source_credential(source, "postgres_password", password)


def forget_source_password(source_id: str) -> None:
    _state.delete_source_credential(source_id, "postgres_password")


def source_config_with_runtime_password(source: dict[str, Any]) -> dict[str, Any]:
    """Return adapter-only config with decrypted secrets added in memory."""
    config = dict(source["config"])
    credential_type = _credential_type(source)

    # Migrate credentials written by older versions into the encrypted table.
    if credential_type == "postgres_password" and config.get("password"):
        value = str(config.pop("password"))
        store_source_credential(source, credential_type, value)
        config.pop("password", None)
        _state.update_source_config(source["id"], config)
    elif credential_type == "google_service_account" and config.get("service_account_json"):
        value = config.pop("service_account_json")
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False)
        store_source_credential(source, credential_type, value)
        _state.update_source_config(source["id"], config)
    elif credential_type == "http_api_credential" and config.get("api_credential"):
        value = json.dumps(config.pop("api_credential"), ensure_ascii=False)
        store_source_credential(source, credential_type, value)
        _state.update_source_config(source["id"], config)

    stored = _decrypt(source, credential_type) if credential_type else None
    if source.get("source_type") == "postgresql" and stored:
        config["password"] = stored
    elif source.get("source_type") == "google_sheets" and stored:
        try:
            config["service_account_info"] = json.loads(stored)
        except json.JSONDecodeError as error:
            raise RuntimeError("Google Service Account 憑證不是有效 JSON。") from error
    elif source.get("source_type") == "http_json" and stored:
        try:
            config["api_credential"] = json.loads(stored)
        except json.JSONDecodeError as error:
            raise RuntimeError("HTTP JSON API 憑證格式無效。") from error
    return config


def source_has_stored_credential(source: dict[str, Any]) -> bool:
    credential_type = _credential_type(source)
    return bool(credential_type and source.get("project_id") and _state.has_source_credential(source["id"], source["project_id"], credential_type))


def redact_legacy_source_secrets(source: dict[str, Any]) -> dict[str, Any]:
    """Migrate legacy inline secrets if present and return safe API metadata."""
    config = dict(source.get("config") or {})
    credential_type = _credential_type(source)
    has_inline_secret = bool(config.get("password") or config.get("service_account_json") or config.get("api_credential"))
    migration_error = False
    if has_inline_secret:
        try:
            source_config_with_runtime_password(source)
            source = _state.get_source(source["id"]) or source
            config = dict(source.get("config") or {})
        except RuntimeError:
            # Keep the legacy secret out of API responses even before an operator
            # configures the key needed to migrate it into encrypted storage.
            migration_error = True
    configured = source_has_stored_credential(source) or has_inline_secret
    if not configured:
        ref = config.get("credential_ref")
        configured = bool(ref and os.getenv(str(ref)))
    config.pop("password", None)
    config.pop("service_account_json", None)
    config.pop("api_credential", None)
    result = {**source, "config": config, "credential_configured": configured}
    if migration_error:
        result["credential_encryption_required"] = True
    return result
