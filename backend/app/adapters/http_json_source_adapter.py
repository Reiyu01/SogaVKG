"""Read-only adapter for user configured HTTPS JSON APIs.

Each configured resource is exposed as a virtual table. Network access is
bounded, redirects are disabled, and credentials are injected only in memory.
"""

from __future__ import annotations

import ipaddress
import http.client
import json
import socket
import ssl
import time
from typing import Any, Iterator
from urllib.parse import urlencode, urljoin, urlsplit

from app.adapters.source_adapter import SourceAdapter, _matches_source_filter

MAX_PAGE_SIZE = 500
MAX_PAGES = 100
MAX_ROWS = 50_000
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 25 * 1024 * 1024
CONNECT_TIMEOUT_SECONDS = 4
READ_TIMEOUT_SECONDS = 20
MAX_OPERATION_SECONDS = 120


class HttpJsonHTTPStatusError(Exception):
    def __init__(self, status_code: int):
        self.status_code = status_code
        super().__init__(f"HTTP JSON API returned HTTP {status_code}")


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to the exact screened IP while validating TLS against the host."""
    def __init__(self, host: str, port: int, pinned_ip: str):
        super().__init__(host, port=port, timeout=CONNECT_TIMEOUT_SECONDS, context=ssl.create_default_context())
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        raw_socket = socket.create_connection((self._pinned_ip, self.port), timeout=CONNECT_TIMEOUT_SECONDS)
        try:
            self.sock = self._context.wrap_socket(raw_socket, server_hostname=self.host)
            self.sock.settimeout(READ_TIMEOUT_SECONDS)
        except Exception:
            raw_socket.close()
            raise


def validate_http_json_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return a normalized, secret-free HTTP JSON descriptor."""
    base_url = str(config.get("base_url") or "").strip()
    parsed = urlsplit(base_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("HTTP JSON API 只接受不含帳密、查詢參數或片段的 HTTPS base URL。")
    if len(base_url) > 2_048:
        raise ValueError("HTTP JSON API base URL 過長。")
    resources = config.get("resources")
    if not isinstance(resources, list) or not 1 <= len(resources) <= 50:
        raise ValueError("請設定 1 到 50 個 API 資源。")
    normalized: list[dict[str, Any]] = []
    names: set[str] = set()
    for raw in resources:
        if not isinstance(raw, dict):
            raise ValueError("API 資源設定格式錯誤。")
        name = str(raw.get("name") or "").strip()
        path = str(raw.get("path") or "").strip()
        records_path = str(raw.get("records_path") or "").strip()
        if not name or len(name) > 120 or name in names:
            raise ValueError("API 資源名稱必須填寫、不可重複，且不得超過 120 字。")
        parsed_path = urlsplit(path)
        if not path.startswith("/") or path.startswith("//") or parsed_path.scheme or parsed_path.netloc or parsed_path.query or parsed_path.fragment or len(path) > 1_024:
            raise ValueError(f"API 資源「{name}」的 path 必須是同一主機下的 / 路徑。")
        if any(ord(char) < 32 for char in path) or "\\" in path:
            raise ValueError(f"API 資源「{name}」的 path 含有不允許的字元。")
        if len(records_path) > 512 or records_path.startswith(".") or ".." in records_path.split("."):
            raise ValueError(f"API 資源「{name}」的 records_path 格式錯誤。")
        pagination = raw.get("pagination") or {"type": "none"}
        if not isinstance(pagination, dict) or pagination.get("type", "none") not in {"none", "offset", "page", "cursor"}:
            raise ValueError(f"API 資源「{name}」分頁類型只支援 none、offset、page、cursor。")
        page_size = pagination.get("page_size", 100)
        max_pages = pagination.get("max_pages", 20)
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= MAX_PAGE_SIZE:
            raise ValueError(f"API 資源「{name}」page_size 必須介於 1 到 {MAX_PAGE_SIZE}。")
        if not isinstance(max_pages, int) or isinstance(max_pages, bool) or not 1 <= max_pages <= MAX_PAGES:
            raise ValueError(f"API 資源「{name}」max_pages 必須介於 1 到 {MAX_PAGES}。")
        pagination_params = {key: str(pagination.get(key, default)).strip() for key, default in (("offset_param", "offset"), ("limit_param", "limit"), ("page_param", "page"), ("page_size_param", "page_size"), ("cursor_param", "cursor"))}
        pagination_params["cursor_path"] = str(pagination.get("cursor_path", "next_cursor")).strip()
        if any(not value or len(value) > 200 or any(ord(char) < 32 for char in value) for value in pagination_params.values()):
            raise ValueError(f"API 資源「{name}」分頁參數格式錯誤。")
        for parameter_name in (pagination_params[key] for key in ("offset_param", "limit_param", "page_param", "page_size_param", "cursor_param")):
            normalized_name = "".join(char for char in parameter_name.casefold() if char.isalnum())
            if normalized_name in {"key", "auth", "credential", "signature"} or any(part in normalized_name for part in ("token", "secret", "password", "apikey", "authorization", "accesskey")):
                raise ValueError(f"API 資源「{name}」不可將憑證欄位當作分頁參數。")
        params = raw.get("params") or {}
        filter_params = raw.get("filter_params") or {}
        if not isinstance(params, dict) or not isinstance(filter_params, dict):
            raise ValueError(f"API 資源「{name}」params 與 filter_params 必須是 JSON 物件。")
        if len(params) > 100 or len(filter_params) > 100:
            raise ValueError(f"API 資源「{name}」查詢參數設定過多。")
        def safe_parameter(key: str) -> bool:
            normalized_key = "".join(char for char in key.casefold() if char.isalnum())
            return normalized_key not in {"key", "auth", "credential", "signature"} and not any(part in normalized_key for part in ("token", "secret", "password", "apikey", "authorization", "accesskey"))
        if any(not isinstance(k, str) or not safe_parameter(k) or len(k) > 100 or isinstance(v, (dict, list)) or len(str(v)) > 2_000 for k, v in params.items()):
            raise ValueError(f"API 資源「{name}」固定參數格式錯誤；憑證請使用加密的驗證設定。")
        if any(not isinstance(k, str) or not isinstance(v, str) or not safe_parameter(v) for k, v in filter_params.items()):
            raise ValueError(f"API 資源「{name}」欄位查詢參數格式錯誤；憑證不可放在查詢參數中。")
        normalized.append({
            "name": name,
            "path": path,
            "records_path": records_path,
            "params": {str(k): v for k, v in params.items() if isinstance(k, str)},
            "filter_params": {str(k): str(v) for k, v in filter_params.items() if isinstance(k, str) and isinstance(v, str)},
            "pagination": {
                "type": pagination.get("type", "none"),
                "page_size": page_size,
                "max_pages": max_pages,
                **pagination_params,
            },
        })
        names.add(name)
    auth_type = config.get("auth_type", "none")
    if auth_type not in {"none", "bearer", "api_key", "basic"}:
        raise ValueError("HTTP JSON API 驗證方式只支援無驗證、Bearer、API Key 與 Basic。")
    header_name = str(config.get("api_key_header") or "X-API-Key").strip()
    if auth_type == "api_key":
        import re
        if not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,100}", header_name) or header_name.lower() in {"host", "cookie", "content-length", "connection", "transfer-encoding"}:
            raise ValueError("API Key 標頭名稱無效或屬於禁止使用的連線標頭。")
    return {"base_url": base_url.rstrip("/"), "auth_type": auth_type, "api_key_header": header_name, "resources": normalized}


def _json_path(value: Any, path: str) -> Any:
    current = value
    if not path:
        return current
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


def _flatten(value: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, item in value.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(item, dict):
            result.update(_flatten(item, name))
        elif isinstance(item, list):
            result[name] = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        else:
            result[name] = item
    return result


def _json_schema_type(value: Any) -> str:
    """Infer the builder's display type from one sampled JSON value."""
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    return "text"


def _validate_public_https_target(url: str) -> list[str]:
    """Reject private targets and return screened IPs to pin the connection."""
    parsed = urlsplit(url)
    host = parsed.hostname
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise ValueError("HTTP JSON API 請求必須使用有效的 HTTPS 網址。")
    try:
        addresses = {ipaddress.ip_address(host)} if _is_ip(host) else {
            ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        }
    except (OSError, ValueError) as error:
        raise ValueError("無法解析 HTTP JSON API 主機名稱。") from error
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("HTTP JSON API 目前只允許連線至公開 HTTPS 主機；本機、私有網路及雲端 metadata 位址已封鎖。")
    return sorted(str(address) for address in addresses)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


class HttpJsonSourceAdapter(SourceAdapter):
    """Read-only, bounded JSON API adapter with one endpoint per virtual table."""
    source_type = "http_json"

    def __init__(self, config: dict[str, Any]):
        self.config = validate_http_json_config(config)
        self.credential = config.get("api_credential") or {}
        self._columns: dict[str, set[str]] = {}

    def _resource(self, table: str) -> dict[str, Any]:
        resource = next((item for item in self.config["resources"] if item["name"] == table), None)
        if not resource:
            raise ValueError(f"HTTP JSON API 沒有名為 {table!r} 的資源。")
        return resource

    def _headers(self) -> dict[str, str]:
        auth_type = self.config["auth_type"]
        credential = self.credential if isinstance(self.credential, dict) else {}
        headers = {"Accept": "application/json", "User-Agent": "SogaVKG/1.0"}
        if auth_type == "bearer":
            token = str(credential.get("token") or "")
            if not token:
                raise ValueError("HTTP JSON API 尚未設定 Bearer Token。")
            headers["Authorization"] = f"Bearer {token}"
        elif auth_type == "api_key":
            key = str(credential.get("api_key") or "")
            if not key:
                raise ValueError("HTTP JSON API 尚未設定 API Key。")
            headers[self.config["api_key_header"]] = key
        elif auth_type == "basic":
            import base64
            username, password = str(credential.get("username") or ""), str(credential.get("password") or "")
            if not username or not password:
                raise ValueError("HTTP JSON API 尚未設定 Basic 帳號與密碼。")
            headers["Authorization"] = "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()
        return headers

    def _get_json(self, resource: dict[str, Any], params: dict[str, Any], deadline: float) -> tuple[Any, int]:
        url = urljoin(self.config["base_url"] + "/", resource["path"].lstrip("/"))
        base, target = urlsplit(self.config["base_url"]), urlsplit(url)
        if target.scheme != "https" or target.hostname != base.hostname or target.port != base.port:
            raise ValueError("API 資源路徑不可離開設定的 HTTPS 主機。")
        pinned_ips = _validate_public_https_target(url)
        request_path = target.path or "/"
        encoded_params = urlencode(params, doseq=True)
        if encoded_params:
            request_path += "?" + encoded_params
        total = 0
        chunks: list[bytes] = []
        connection = _PinnedHTTPSConnection(target.hostname, target.port or 443, pinned_ips[0])
        try:
            connection.request("GET", request_path, headers={**self._headers(), "Accept-Encoding": "identity"})
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                raise HttpJsonHTTPStatusError(response.status)
            content_type = (response.getheader("Content-Type") or "").lower()
            if "json" not in content_type:
                raise ValueError("HTTP JSON API 回傳的 Content-Type 不是 JSON。")
            declared = response.getheader("Content-Length")
            if declared and int(declared) > MAX_RESPONSE_BYTES:
                raise ValueError(f"HTTP JSON API 單次回應超過 {MAX_RESPONSE_BYTES // (1024 * 1024)} MiB 限制。")
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("HTTP JSON API operation exceeded its deadline")
                if connection.sock:
                    connection.sock.settimeout(min(READ_TIMEOUT_SECONDS, remaining))
                chunk = response.read1(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    raise ValueError(f"HTTP JSON API 單次回應超過 {MAX_RESPONSE_BYTES // (1024 * 1024)} MiB 限制。")
                chunks.append(chunk)
            return json.loads(b"".join(chunks)), total
        finally:
            connection.close()

    def _iter_records(self, resource: dict[str, Any], remote_filters: dict[str, Any] | None = None) -> Iterator[dict[str, Any]]:
        pagination = resource["pagination"]
        page_type = pagination["type"]
        params = dict(resource["params"])
        params.update(remote_filters or {})
        offset = 0
        page = 1
        cursor = None
        total_bytes = 0
        rows = 0
        deadline = time.monotonic() + MAX_OPERATION_SECONDS
        for _ in range(pagination["max_pages"] if page_type != "none" else 1):
            page_params = dict(params)
            if page_type == "offset":
                page_params[pagination["offset_param"]] = offset
                page_params[pagination["limit_param"]] = pagination["page_size"]
            elif page_type == "page":
                page_params[pagination["page_param"]] = page
                page_params[pagination["page_size_param"]] = pagination["page_size"]
            elif page_type == "cursor" and cursor is not None:
                page_params[pagination["cursor_param"]] = cursor
            if time.monotonic() >= deadline:
                raise TimeoutError("HTTP JSON API operation exceeded its deadline")
            payload, response_bytes = self._get_json(resource, page_params, deadline)
            total_bytes += response_bytes
            if total_bytes > MAX_TOTAL_BYTES:
                raise ValueError(f"HTTP JSON API 讀取超過 {MAX_TOTAL_BYTES // (1024 * 1024)} MiB 上限。")
            records = _json_path(payload, resource["records_path"])
            if not isinstance(records, list):
                raise ValueError(f"API 資源「{resource['name']}」的 records_path 沒有指向 JSON 陣列。")
            if not records:
                break
            for record in records:
                if not isinstance(record, dict):
                    continue
                rows += 1
                if rows > MAX_ROWS:
                    raise ValueError(f"HTTP JSON API 單次操作超過 {MAX_ROWS} 列上限。請縮小查詢或使用 API 條件參數。")
                yield _flatten(record)
            if page_type == "none" or page_type != "cursor" and len(records) < pagination["page_size"]:
                break
            if page_type == "offset":
                offset += len(records)
            elif page_type == "page":
                page += 1
            elif page_type == "cursor":
                cursor = _json_path(payload, pagination["cursor_path"])
                if cursor in (None, ""):
                    break
        else:
            if page_type != "none":
                raise ValueError(f"API 資源「{resource['name']}」已達設定的 max_pages，無法確認完整資料；請調高分頁上限或縮小 API 查詢範圍。")

    def _remote_filters(self, resource: dict[str, Any], filters: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        remote: dict[str, Any] = {}
        local: list[dict[str, Any]] = []
        mapping = resource["filter_params"]
        for item in filters:
            column, operator, expected = item["column"], item["operator"], item.get("value")
            param = mapping.get(column)
            if param and operator == "=" and expected is not None and not isinstance(expected, (dict, list)):
                remote[param] = expected
            local.append(item)
        return remote, local

    def inspect_schema(self) -> dict[str, Any]:
        tables = []
        for resource in self.config["resources"]:
            sample = next(iter(self._iter_records(resource)), None)
            column_names = sorted(sample.keys()) if sample else []
            self._columns[resource["name"]] = set(column_names)
            columns = [
                {
                    "name": name,
                    "type": _json_schema_type(sample.get(name) if sample else None),
                    "nullable": True,
                    # HTTP APIs do not declare relational constraints. Mapping
                    # can select a stable key after inspecting the records.
                    "primary_key": False,
                }
                for name in column_names
            ]
            tables.append({
                "name": resource["name"],
                "columns": columns,
                "foreign_keys": [],
                "row_count": None,
                "sample_rows": [sample] if sample else [],
            })
        return {"source_type": self.source_type, "tables": tables}

    def table_columns(self, table: str) -> set[str]:
        if table not in self._columns:
            resource = self._resource(table)
            sample = next(iter(self._iter_records(resource)), None)
            self._columns[table] = set(sample or {})
        return self._columns[table]

    def read_rows(self, table: str) -> list[dict[str, Any]]:
        return list(self._iter_records(self._resource(table)))

    def iter_rows(self, table: str, *, columns: set[str] | None = None, batch_size: int = 1_000):
        if batch_size < 1 or batch_size > 10_000:
            raise ValueError("Row iteration batch size must be between 1 and 10000")
        for row in self._iter_records(self._resource(table)):
            yield row if columns is None else {column: row.get(column) for column in columns}

    def values(self, table: str, column: str) -> set[Any]:
        if column not in self.table_columns(table):
            raise ValueError(f"Unknown source column: {column}")
        return {row.get(column) for row in self._iter_records(self._resource(table)) if row.get(column) is not None}

    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300, *, columns: set[str] | None = None) -> list[dict[str, Any]]:
        resource = self._resource(table)
        remote, local = self._remote_filters(resource, [{"column": column, "operator": "=", "value": value}] if column else [])
        rows = []
        for row in self._iter_records(resource, remote):
            if all(_matches_source_filter(row.get(item["column"]), item["operator"], item.get("value")) for item in local):
                rows.append(row if columns is None else {key: row.get(key) for key in columns})
                if len(rows) >= max(1, min(limit, 5_000)):
                    break
        return rows

    def fetch_rows(self, table: str, *, columns: set[str] | None = None, key_column: str | None = None, keys: set[Any] | None = None, limit: int = 500) -> list[dict[str, Any]]:
        if limit < 1 or limit > 5_000:
            raise ValueError("Federated source reads require a limit between 1 and 5000")
        resource = self._resource(table)
        remote = {}
        if key_column and keys and len(keys) == 1:
            remote, _ = self._remote_filters(resource, [{"column": key_column, "operator": "=", "value": next(iter(keys))}])
        result = []
        for row in self._iter_records(resource, remote):
            if key_column and keys is not None and row.get(key_column) not in keys:
                continue
            result.append(row if columns is None else {key: row.get(key) for key in columns})
            if len(result) >= limit:
                break
        return result

    def duplicate_keys(self, table: str, primary_key: str) -> dict[str, Any]:
        from collections import Counter
        total_rows = 0
        missing_key_rows = 0
        counts = Counter()
        for row in self._iter_records(self._resource(table)):
            total_rows += 1
            value = row.get(primary_key)
            if value in (None, ""):
                missing_key_rows += 1
            else:
                counts[value] += 1
        duplicates = [(key, count) for key, count in counts.items() if count > 1]
        return {"total_rows": total_rows, "missing_key_rows": missing_key_rows, "duplicate_key_count": len(duplicates), "duplicate_row_count": sum(count - 1 for _, count in duplicates), "samples": [{"primary_key": str(key), "occurrences": count} for key, count in duplicates[:20]]}

    def query_rows(self, table: str, *, columns: set[str], filters: list[dict[str, Any]] | None = None, order_by: tuple[str, str] | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        if not columns or not 1 <= limit <= 5_000 or offset < 0:
            raise ValueError("A query needs projected columns, a positive limit, and a non-negative offset")
        available = self.table_columns(table)
        requested = set(columns) | {item["column"] for item in (filters or [])}
        if order_by:
            requested.add(order_by[0])
        if not requested <= available:
            raise ValueError(f"Unknown source column(s): {sorted(requested - available)}")
        resource = self._resource(table)
        remote, local = self._remote_filters(resource, filters or [])
        rows = []
        target = offset + limit
        for row in self._iter_records(resource, remote):
            if all(_matches_source_filter(row.get(item["column"]), item["operator"], item.get("value")) for item in local):
                rows.append(row)
                if order_by is None and len(rows) >= target:
                    break
        if order_by:
            col, direction = order_by
            try:
                rows.sort(key=lambda row: (row.get(col) is None, row.get(col)), reverse=direction == "DESC")
            except TypeError:
                rows.sort(key=lambda row: (row.get(col) is None, str(row.get(col, ""))), reverse=direction == "DESC")
        return [{column: row.get(column) for column in columns} for row in rows[offset:offset + limit]]

    def count_rows(self, table: str, *, primary_key: str, filters: list[dict[str, Any]] | None = None, key_column: str | None = None, keys: set[Any] | None = None) -> int:
        resource = self._resource(table)
        remote, local = self._remote_filters(resource, filters or [])
        count = 0
        for row in self._iter_records(resource, remote):
            if row.get(primary_key) in (None, ""):
                continue
            if key_column is not None and keys is not None and row.get(key_column) not in keys:
                continue
            if all(_matches_source_filter(row.get(item["column"]), item["operator"], item.get("value")) for item in local):
                count += 1
        return count
