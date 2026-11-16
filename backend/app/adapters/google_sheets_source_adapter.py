"""Read-only Google Sheets implementation of the shared source contract."""

from __future__ import annotations

import json
import logging
import os
import time
from decimal import Decimal, InvalidOperation
from datetime import date, datetime, time as datetime_time
from io import BytesIO
from collections import Counter
from threading import Lock
from typing import Any
from urllib.parse import quote

from app.adapters.source_adapter import SourceAdapter, _matches_source_filter

logger = logging.getLogger(__name__)


class GoogleSheetsSourceAdapter(SourceAdapter):
    source_type = "google_sheets"
    # The builder deliberately performs validation, preview, then publishing as
    # separate HTTP requests.  Retain a brief snapshot between those requests:
    # otherwise every request reads every tab again and quickly hits the Sheets
    # per-minute read quota.
    _snapshot_ttl_seconds = 120
    _cache_max_snapshot_rows = 2_000
    _cache_max_snapshot_cells = 20_000
    _snapshot_cache: dict[tuple[str, str], tuple[float, dict[str, tuple[list[str], list[dict[str, Any]]]]]] = {}
    _header_cache: dict[tuple[str, str], tuple[float, dict[str, list[str]]]] = {}
    _excel_cache: dict[tuple[str, str], tuple[float, dict[str, tuple[list[str], list[dict[str, Any]]]]]] = {}
    _query_snapshot_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
    _snapshot_lock = Lock()

    @classmethod
    def _prune_caches_locked(cls) -> None:
        now = time.monotonic()
        caches = (
            (cls._snapshot_cache, 8),
            (cls._header_cache, 128),
            (cls._excel_cache, 4),
            (cls._query_snapshot_cache, 16),
        )
        for cache, max_entries in caches:
            expired = [key for key, value in cache.items() if value[0] <= now]
            for key in expired:
                cache.pop(key, None)
            while len(cache) > max_entries:
                cache.pop(next(iter(cache)))

    @classmethod
    def _cache_get_locked(cls, cache: dict, key: Any):
        cls._prune_caches_locked()
        value = cache.get(key)
        if value is None:
            return None
        cache.pop(key, None)
        cache[key] = value
        return value

    @classmethod
    def _cache_store_locked(cls, cache: dict, key: Any, value: Any) -> None:
        cls._prune_caches_locked()
        cache.pop(key, None)
        cache[key] = value
        cache_limits = (
            (cls._snapshot_cache, 8),
            (cls._header_cache, 128),
            (cls._excel_cache, 4),
            (cls._query_snapshot_cache, 16),
        )
        max_entries = next((limit for cached, limit in cache_limits if cache is cached), 16)
        while len(cache) > max_entries:
            cache.pop(next(iter(cache)))

    @classmethod
    def _snapshot_within_budget(cls, tables: dict[str, tuple[list[str], list[dict[str, Any]]]]) -> bool:
        row_count = sum(len(rows) for _, rows in tables.values())
        cell_count = sum(sum(len(row) for row in rows) for _, rows in tables.values())
        return row_count <= cls._cache_max_snapshot_rows and cell_count <= cls._cache_max_snapshot_cells

    def __init__(self, config: dict[str, Any], spreadsheet: Any | None = None):
        self.config = config
        self._injected_spreadsheet = spreadsheet is not None
        self._excel_file = False
        self._excel_tables: dict[str, tuple[list[str], list[dict[str, Any]]]] = {}
        self.spreadsheet = spreadsheet or self._open_spreadsheet()
        self._schema: dict[str, Any] | None = None
        self._tables: dict[str, tuple[list[str], list[dict[str, Any]]]] = {}
        self._headers: dict[str, list[str]] = {}
        self._worksheets: dict[str, Any] = {}
        self._last_header_cache_hit = False
        self.last_query_metrics: dict[str, Any] | None = None
        self._column_values_cache: dict[tuple[str, str], list[Any]] = {}

    def _cache_key(self) -> tuple[str, str]:
        service_account = self.config.get("service_account_info") or {}
        credential_key = self.config.get("credential_ref") or service_account.get("client_email", "")
        return (self.config["spreadsheet_id"], credential_key)

    def _open_spreadsheet(self):
        try:
            import gspread
            from google.oauth2.service_account import Credentials
        except ImportError as error:
            raise RuntimeError("Google Sheets support requires gspread and google-auth; install backend requirements first") from error
        service_account = self.config.get("service_account_info")
        credential_ref = self.config.get("credential_ref")
        if not service_account and credential_ref:
            encoded_credentials = os.getenv(credential_ref)
            if encoded_credentials:
                try:
                    service_account = json.loads(encoded_credentials)
                except json.JSONDecodeError as error:
                    raise ValueError("Google Sheets credential_ref does not contain valid JSON") from error
            else:
                raise ValueError("Google Sheets credential_ref 指向的後端環境變數未設定。")
        if not isinstance(service_account, dict):
            raise ValueError("Google Service Account JSON 尚未設定或未能從已保存憑證讀取。")
        credentials = Credentials.from_service_account_info(
            service_account,
            scopes=[
                "https://www.googleapis.com/auth/spreadsheets.readonly",
                "https://www.googleapis.com/auth/drive.readonly",
            ],
        )
        cache_key = self._cache_key()
        with self._snapshot_lock:
            excel_snapshot = self._cache_get_locked(self._excel_cache, cache_key)
            if excel_snapshot:
                self._excel_file = True
                self._excel_tables = excel_snapshot[1]
                return None
        try:
            return gspread.authorize(credentials).open_by_key(self.config["spreadsheet_id"])
        except Exception as error:
            message = str(error).lower()
            if "must not be an office file" not in message and "operation is not supported for this document" not in message:
                raise
            self._excel_tables = self._download_excel(credentials)
            self._excel_file = True
            with self._snapshot_lock:
                if self._snapshot_within_budget(self._excel_tables):
                    self._cache_store_locked(self._excel_cache, cache_key, (time.monotonic() + self._snapshot_ttl_seconds, self._excel_tables))
            return None

    def _download_excel(self, credentials: Any) -> dict[str, tuple[list[str], list[dict[str, Any]]]]:
        try:
            from google.auth.transport.requests import AuthorizedSession
        except ImportError as error:
            raise RuntimeError("Drive Excel support requires google-auth; install backend requirements first") from error
        file_id = quote(str(self.config["spreadsheet_id"]), safe="")
        url = f"https://www.googleapis.com/drive/v3/files/{file_id}"
        session = AuthorizedSession(credentials)
        response = None
        try:
            response = session.get(url, params={"alt": "media", "supportsAllDrives": "true"}, timeout=(10, 60), stream=True)
            if response.status_code in {403, 404}:
                try:
                    api_error = response.json().get("error", {})
                    reasons = [item.get("reason", "") for item in api_error.get("errors", [])]
                    reasons.extend(item.get("reason", "") for item in api_error.get("details", []))
                    api_message = api_error.get("message", "")
                except (ValueError, TypeError):
                    reasons, api_message = [], ""
                reason = ", ".join(dict.fromkeys(filter(None, reasons)))
                if "SERVICE_DISABLED" in reason or "accessNotConfigured" in reason:
                    raise ValueError("Drive API 尚未在 Service Account JSON 的 project_id 所屬 Cloud 專案啟用。請在該專案啟用 Google Drive API 後稍候重試。")
                if response.status_code == 404 or "notFound" in reason or "insufficientFilePermissions" in reason:
                    raise ValueError("Drive 找不到此檔案或 Service Account 無權讀取。請確認檔案 ID 正確，並將檔案分享給 Service Account 的 client_email；若檔案在共用雲端硬碟，請把 Service Account 加入該雲端硬碟並確認下載權限。")
                if "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in reason:
                    raise ValueError("Google 憑證權限範圍不足；請重啟後端以重新載入 Drive 唯讀 scope，並確認 credential_ref 指向正確的 Service Account JSON。")
                raise ValueError(f"Google Drive API 回傳 HTTP {response.status_code}{f' ({reason})' if reason else ''}: {api_message or '請確認 API、檔案分享權限與檔案 ID。'}")
            response.raise_for_status()
            chunks = []
            size = 0
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                size += len(chunk)
                if size > 50 * 1024 * 1024:
                    raise ValueError("Google Drive Excel 檔案超過 50 MB 讀取上限；請縮小檔案後重試。")
                chunks.append(chunk)
            return self._parse_excel(b"".join(chunks))
        finally:
            if response is not None:
                response.close()
            session.close()

    @classmethod
    def _parse_excel(cls, content: bytes) -> dict[str, tuple[list[str], list[dict[str, Any]]]]:
        try:
            from openpyxl import load_workbook
        except ImportError as error:
            raise RuntimeError("Drive Excel support requires openpyxl; install backend requirements first") from error
        if content.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
            raise ValueError("目前不支援舊版 Excel .xls；請另存為 .xlsx 後再連線。")
        if not content.startswith(b"PK"):
            raise ValueError("Google Drive 檔案不是可讀取的 .xlsx；請確認檔案格式並另存為 .xlsx。")
        workbook = None
        try:
            workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
            tables = {}
            for worksheet in workbook.worksheets:
                iterator = worksheet.iter_rows(values_only=True)
                raw_headers = next(iterator, ())
                headers = [str(value).strip() if value is not None else "" for value in raw_headers]
                while headers and not headers[-1]:
                    headers.pop()
                if not headers:
                    continue
                if any(not header for header in headers) or len(set(headers)) != len(headers):
                    raise ValueError(f"工作表「{worksheet.title}」的第一列欄名不可空白或重複。")
                rows = []
                for values in iterator:
                    row_values = list(values[:len(headers)])
                    row_values.extend([None] * (len(headers) - len(row_values)))
                    if not any(value not in (None, "") for value in row_values):
                        continue
                    rows.append({header: cls._excel_value(value) for header, value in zip(headers, row_values)})
                tables[worksheet.title] = (headers, rows)
            if not tables:
                raise ValueError("Excel 檔案沒有包含可讀取欄名的工作表。")
            return tables
        except ValueError:
            raise
        except Exception as error:
            raise ValueError(f"無法解析 Excel .xlsx 檔案：{error}") from error
        finally:
            if workbook is not None:
                workbook.close()

    @staticmethod
    def _excel_value(value: Any) -> Any:
        if isinstance(value, (datetime, date, datetime_time)):
            return value.isoformat()
        return value

    def _worksheet(self, table: str):
        if self._excel_file:
            raise KeyError(table)
        if table not in self._worksheets:
            self._worksheets[table] = self.spreadsheet.worksheet(table)
        return self._worksheets[table]

    @staticmethod
    def _is_rate_limited(error: Exception) -> bool:
        response = getattr(error, "response", None)
        return getattr(response, "status_code", None) == 429 or "429" in str(error) or "RESOURCE_EXHAUSTED" in str(error)

    @classmethod
    def _read_with_retry(cls, reader):
        # Google recommends truncated exponential backoff for 429 responses.
        for attempt in range(4):
            try:
                return reader()
            except Exception as error:
                if not cls._is_rate_limited(error) or attempt == 3:
                    if cls._is_rate_limited(error):
                        raise ValueError("Google Sheets 讀取額度暫時用盡；請稍候約一分鐘後重試。") from error
                    raise
                time.sleep(2 ** attempt)

    @staticmethod
    def _column_label(index: int) -> str:
        from gspread.utils import rowcol_to_a1

        return "".join(character for character in rowcol_to_a1(1, index) if character.isalpha())

    def _read_projected_rows(
        self,
        table: str,
        columns: set[str],
        start_row: int,
        end_row: int,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Read only requested columns in one Sheets batchGet call and cache that projection."""
        headers = self._load_headers(table)
        available = set(headers)
        if not columns or not columns <= available:
            raise ValueError(f"Unknown or empty query projection: {sorted(columns - available)}")

        started = time.perf_counter()
        if self._excel_file:
            source_rows = self._excel_tables[table][1]
            source_rows = source_rows[start_row - 2:end_row - 1]
            rows = [{column: row.get(column) for column in columns} for row in source_rows]
            metrics = {
                "read_mode": "cached_excel_snapshot", "cache_hit": True,
                "read_requests": 0, "columns": sorted(columns), "rows_read": 0,
                "rows_scanned": len(rows), "cells_read": 0,
                "duration_ms": round((time.perf_counter() - started) * 1000),
            }
            return rows, metrics

        self._restore_snapshot()
        if table in self._tables:
            source_rows = self._tables[table][1]
            source_rows = source_rows[start_row - 2:end_row - 1]
            rows = [{column: row.get(column) for column in columns} for row in source_rows]
            metrics = {
                "read_mode": "full_snapshot_cache", "cache_hit": True,
                "read_requests": 0, "columns": sorted(columns), "rows_read": 0,
                "rows_scanned": len(rows), "cells_read": 0,
                "duration_ms": round((time.perf_counter() - started) * 1000),
            }
            return rows, metrics

        if not self._injected_spreadsheet:
            cache_key = (*self._cache_key(), table, tuple(sorted(columns)), start_row, end_row)
            with self._snapshot_lock:
                cached = self._cache_get_locked(self._query_snapshot_cache, cache_key)
                if cached:
                    rows = [dict(row) for row in cached[1]]
                    metrics = {
                        "read_mode": "projected_snapshot_cache", "cache_hit": True,
                        "read_requests": int(not self._last_header_cache_hit), "columns": sorted(columns), "rows_read": 0,
                        "rows_scanned": len(rows), "cells_read": 0,
                        "duration_ms": round((time.perf_counter() - started) * 1000),
                    }
                    return rows, metrics

        if end_row < start_row:
            rows = []
            cells_read = 0
        else:
            from gspread.utils import numericise

            worksheet = self._worksheet(table)
            indexes = {header: headers.index(header) + 1 for header in columns}
            ranges = [
                f"{self._column_label(indexes[column])}{start_row}:{self._column_label(indexes[column])}{end_row}"
                for column in sorted(columns)
            ]
            try:
                value_ranges = self._read_with_retry(
                    lambda: worksheet.batch_get(ranges, value_render_option="FORMATTED_VALUE")
                )
            except Exception as error:
                raise ValueError(f"工作表「{table}」查詢讀取失敗：{error}") from error

            column_values = [list(value_ranges[index]) if index < len(value_ranges) else [] for index in range(len(ranges))]
            rows_read = max((len(values) for values in column_values), default=0)
            cells_read = sum(len(values) for values in column_values)
            rows = []
            ordered_columns = sorted(columns)
            for row_index in range(rows_read):
                row = {}
                for column, values in zip(ordered_columns, column_values):
                    cell = values[row_index][0] if row_index < len(values) and values[row_index] else ""
                    row[column] = numericise(cell, default_blank="")
                rows.append(row)

        metrics = {
            "read_mode": "projected_sheet_ranges", "cache_hit": False,
            "read_requests": int(not self._last_header_cache_hit) + int(end_row >= start_row),
            "columns": sorted(columns), "rows_read": len(rows),
            "rows_scanned": len(rows), "cells_read": cells_read,
        }
        if not self._injected_spreadsheet and end_row >= start_row and self._snapshot_within_budget({table: ([], rows)}):
            with self._snapshot_lock:
                self._cache_store_locked(self._query_snapshot_cache, cache_key, (
                    time.monotonic() + self._snapshot_ttl_seconds,
                    [dict(row) for row in rows],
                ))
        metrics["duration_ms"] = round((time.perf_counter() - started) * 1000)
        return rows, metrics

    def query_rows(
        self,
        table: str,
        *,
        columns: set[str],
        filters: list[dict[str, Any]] | None = None,
        order_by: tuple[str, str] | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        query_started = time.perf_counter()
        headers = self._load_headers(table)
        header_read_requests = int(not self._last_header_cache_hit)
        available = set(headers)
        requested = set(columns) | {item["column"] for item in (filters or [])}
        if order_by:
            requested.add(order_by[0])
        if not columns or not requested <= available or limit < 1 or offset < 0:
            raise ValueError("Invalid query projection, filter, order, limit, or offset")
        if order_by and order_by[1] not in {"ASC", "DESC"}:
            raise ValueError("Order direction must be ASC or DESC")

        # Unfiltered listing can read just the requested page. A filtered search
        # must scan the relevant columns because Sheets has no SQL WHERE pushdown.
        page_only = not filters and not order_by
        start_row = 2 + offset if page_only else 2
        last_row = len(self._excel_tables[table][1]) + 1 if self._excel_file else self._worksheet(table).row_count
        end_row = min(last_row, start_row + limit - 1) if page_only else last_row
        rows, metrics = self._read_projected_rows(table, requested, start_row, end_row)
        metrics["read_requests"] += header_read_requests
        for item in filters or []:
            rows = [row for row in rows if _matches_source_filter(row.get(item["column"]), item["operator"], item.get("value"))]
        if order_by:
            column, direction = order_by
            rows.sort(key=lambda row: (row.get(column) is None, row.get(column)), reverse=direction == "DESC")
        page = rows[:limit] if page_only else rows[offset:offset + limit]
        result = [{column: row.get(column) for column in columns} for row in page]
        metrics.update({
            "table": table, "filters": len(filters or []), "rows_returned": len(result),
            "offset": offset, "limit": limit,
            "duration_ms": round((time.perf_counter() - query_started) * 1000),
        })
        self.last_query_metrics = metrics
        logger.info(
            "Google Sheets query worksheet=%s columns=%d rows_read=%d cells_read=%d cache_hit=%s requests=%d duration_ms=%d",
            table, len(requested), metrics["rows_read"], metrics["cells_read"], metrics["cache_hit"], metrics["read_requests"], self.last_query_metrics["duration_ms"],
        )
        return result

    def count_rows(
        self,
        table: str,
        *,
        primary_key: str,
        filters: list[dict[str, Any]] | None = None,
        key_column: str | None = None,
        keys: set[Any] | None = None,
    ) -> int:
        query_started = time.perf_counter()
        requested = {primary_key} | {item["column"] for item in (filters or [])}
        last_row = len(self._excel_tables[table][1]) + 1 if self._excel_file else self._worksheet(table).row_count
        rows, metrics = self._read_projected_rows(table, requested, 2, last_row)
        if key_column is not None and keys is not None:
            rows = [row for row in rows if row.get(key_column) in keys]
        rows = [row for row in rows if row.get(primary_key) is not None and str(row[primary_key]).strip()]
        for item in filters or []:
            rows = [row for row in rows if _matches_source_filter(row.get(item["column"]), item["operator"], item.get("value"))]
        self.last_query_metrics = {
            **metrics, "table": table, "filters": len(filters or []), "rows_returned": 0,
            "matched_count": len(rows), "operation": "count",
            "duration_ms": round((time.perf_counter() - query_started) * 1000),
        }
        logger.info(
            "Google Sheets count worksheet=%s columns=%d rows_read=%d cells_read=%d cache_hit=%s requests=%d duration_ms=%d",
            table, len(requested), metrics["rows_read"], metrics["cells_read"], metrics["cache_hit"], metrics["read_requests"], self.last_query_metrics["duration_ms"],
        )
        return len(rows)

    def group_value_counts(self, table: str, *, primary_key: str, group_column: str, filters: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        query_started = time.perf_counter()
        requested = {primary_key, group_column} | {item["column"] for item in (filters or [])}
        available = set(self._load_headers(table))
        if not requested <= available:
            raise ValueError(f"Unknown grouped count column(s): {sorted(requested - available)}")
        last_row = len(self._excel_tables[table][1]) + 1 if self._excel_file else self._worksheet(table).row_count
        rows, metrics = self._read_projected_rows(table, requested, 2, last_row)
        counts: Counter = Counter()
        for row in rows:
            key = row.get(primary_key)
            if key is None or not str(key).strip():
                continue
            if not all(_matches_source_filter(row.get(item["column"]), item["operator"], item.get("value")) for item in (filters or [])):
                continue
            counts[row.get(group_column)] += 1
        result = [{"value": value, "count": count} for value, count in counts.most_common()]
        self.last_query_metrics = {
            **metrics, "table": table, "filters": len(filters or []), "rows_returned": len(result),
            "matched_count": sum(counts.values()), "operation": "group_count",
            "duration_ms": round((time.perf_counter() - query_started) * 1000),
        }
        logger.info(
            "Google Sheets group count worksheet=%s columns=%d rows_read=%d cells_read=%d cache_hit=%s requests=%d duration_ms=%d",
            table, len(requested), metrics["rows_read"], metrics["cells_read"], metrics["cache_hit"], metrics["read_requests"], self.last_query_metrics["duration_ms"],
        )
        return result

    def _load_table(self, table: str) -> tuple[list[str], list[dict[str, Any]]]:
        if table in self._tables:
            return self._tables[table]
        self._restore_snapshot()
        if table in self._tables:
            return self._tables[table]
        if self._excel_file:
            if table not in self._excel_tables:
                raise KeyError(table)
            return self._excel_tables[table]
        headers = self._load_headers(table)
        worksheet = self._worksheet(table)
        if headers:
            try:
                rows = [dict(row) for row in self._read_with_retry(lambda: worksheet.get_all_records(expected_headers=headers))]
            except Exception as error:
                raise ValueError(f"工作表「{table}」讀取失敗：{error}") from error
        else:
            rows = []
        self._tables[table] = (headers, rows)
        self._store_snapshot()
        return self._tables[table]

    def _load_headers(self, table: str) -> list[str]:
        if table in self._headers:
            self._last_header_cache_hit = True
            return self._headers[table]
        self._restore_snapshot()
        if table in self._tables:
            self._last_header_cache_hit = True
            return self._tables[table][0]
        if self._excel_file:
            if table not in self._excel_tables:
                raise KeyError(table)
            self._headers[table] = self._excel_tables[table][0]
            self._last_header_cache_hit = True
            return self._headers[table]
        cache_key = self._cache_key()
        if not self._injected_spreadsheet:
            with self._snapshot_lock:
                cached = self._cache_get_locked(self._header_cache, cache_key)
                if cached and table in cached[1]:
                    self._headers[table] = cached[1][table]
                    self._last_header_cache_hit = True
                    return self._headers[table]
        self._last_header_cache_hit = False
        worksheet = self._worksheet(table)
        headers = [str(value) if value is not None else "" for value in self._read_with_retry(lambda: worksheet.row_values(1))]
        while headers and not headers[-1].strip():
            headers.pop()
        if any(not header.strip() for header in headers):
            raise ValueError(f"工作表「{table}」的第一列有未命名欄位；請補上欄名或刪除該空白欄。")
        duplicates = sorted({header for header in headers if headers.count(header) > 1})
        if duplicates:
            raise ValueError(f"工作表「{table}」的第一列有重複欄名：{duplicates}")
        self._headers[table] = headers
        if not self._injected_spreadsheet:
            with self._snapshot_lock:
                cached = self._cache_get_locked(self._header_cache, cache_key)
                current = dict(cached[1]) if cached else {}
                current[table] = headers
                self._cache_store_locked(self._header_cache, cache_key, (time.monotonic() + self._snapshot_ttl_seconds, current))
        return headers

    def _restore_snapshot(self) -> bool:
        if self._injected_spreadsheet:
            return False
        with self._snapshot_lock:
            cached = self._cache_get_locked(self._snapshot_cache, self._cache_key())
            if not cached:
                return False
            self._tables = dict(cached[1])
            self._headers.update({name: value[0] for name, value in cached[1].items()})
            return True

    def _store_snapshot(self) -> None:
        if self._injected_spreadsheet:
            return
        with self._snapshot_lock:
            key = self._cache_key()
            if self._snapshot_within_budget(self._tables):
                self._cache_store_locked(self._snapshot_cache, key, (time.monotonic() + self._snapshot_ttl_seconds, dict(self._tables)))
            else:
                self._snapshot_cache.pop(key, None)

    def _rows(self, table: str) -> list[dict[str, Any]]:
        return self._load_table(table)[1]

    @staticmethod
    def _column_type(values: list[Any]) -> str:
        non_empty = [value for value in values if value not in (None, "")]
        if non_empty and all(isinstance(value, bool) for value in non_empty):
            return "boolean"
        if non_empty and all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in non_empty):
            return "number"
        return "string"

    def inspect_schema(self) -> dict[str, Any]:
        # Enumerate headers and a small preview only. Full-table reads here made
        # merely opening a source scale with every cell in every worksheet.
        if self._schema is not None:
            return self._schema
        if self._excel_file:
            tables = []
            for name, (headers, rows) in self._excel_tables.items():
                columns = [{
                    "name": header,
                    "type": self._column_type([row.get(header) for row in rows]),
                    "nullable": any(row.get(header) in (None, "") for row in rows),
                    "default": None,
                    "primary_key": False,
                } for header in headers]
                tables.append({"name": name, "row_count": len(rows), "columns": columns, "foreign_keys": [], "sample_rows": rows[:5]})
            self._schema = {"source_type": self.source_type, "spreadsheet_id": self.config["spreadsheet_id"], "file_format": "xlsx", "tables": tables}
            return self._schema
        self._restore_snapshot()
        tables = []
        for worksheet in self.spreadsheet.worksheets():
            name = worksheet.title
            headers = self._load_headers(name)
            sample_rows = self.fetch_rows(name, limit=20) if headers else []
            columns = [{
                "name": header,
                "type": "unknown",
                "nullable": None,
                "default": None,
                "primary_key": False,
            } for header in headers if header]
            tables.append({"name": name, "row_count": None, "columns": columns, "foreign_keys": [], "sample_rows": sample_rows[:5]})
        self._schema = {"source_type": self.source_type, "spreadsheet_id": self.config["spreadsheet_id"], "tables": tables}
        return self._schema

    def table_columns(self, table: str) -> set[str]:
        if self._excel_file:
            if table not in self._excel_tables:
                raise KeyError(table)
            return set(self._excel_tables[table][0])
        return set(self._load_headers(table))

    def table_column_order(self, table: str) -> list[str]:
        if self._excel_file:
            if table not in self._excel_tables:
                raise KeyError(table)
            return list(self._excel_tables[table][0])
        return list(self._load_headers(table))

    def read_rows(self, table: str) -> list[dict[str, Any]]:
        if self._excel_file:
            if table not in self._excel_tables:
                raise KeyError(table)
            return self._excel_tables[table][1]
        return self._rows(table)

    def values(self, table: str, column: str) -> set[Any]:
        return {value for value in self.column_values(table, column) if value not in (None, "")}

    def column_values(self, table: str, column: str) -> list[Any]:
        """Read a single complete column for key checks without loading other cells."""
        key = (table, column)
        if key in self._column_values_cache:
            return list(self._column_values_cache[key])
        headers = self._load_headers(table)
        try:
            index = headers.index(column) + 1
        except ValueError as error:
            raise ValueError(f"Unknown source column: {column}") from error
        if self._excel_file:
            values = [row.get(column) for row in self._excel_tables[table][1]]
        else:
            values = self._worksheet(table).col_values(index)[1:]
        self._column_values_cache[key] = list(values)
        return values

    @staticmethod
    def _same_key(candidate: Any, value: Any) -> bool:
        if candidate == value:
            return True
        if candidate is None or value is None:
            return False
        if str(candidate).strip() == str(value).strip():
            return True
        numeric = (int, float, Decimal)
        if isinstance(candidate, bool) or isinstance(value, bool):
            return False
        if isinstance(candidate, numeric) != isinstance(value, numeric):
            try:
                left, right = Decimal(str(candidate).strip()), Decimal(str(value).strip())
                return left.is_finite() and right.is_finite() and left == right
            except (InvalidOperation, ValueError):
                return False
        return False

    def fetch_rows(self, table: str, *, columns: set[str] | None = None, key_column: str | None = None, keys: set[Any] | None = None, limit: int = 500) -> list[dict[str, Any]]:
        if limit < 1 or limit > 5_000:
            raise ValueError("Federated source reads require a limit between 1 and 5000")
        headers = self._load_headers(table)
        requested = set(columns or headers)
        if key_column:
            requested.add(key_column)
        if not requested or not requested <= set(headers):
            raise ValueError(f"Unknown projected column(s) for {table}: {sorted(requested - set(headers))}")
        if key_column is not None and keys is not None and not keys:
            return []
        last_row = len(self._excel_tables[table][1]) + 1 if self._excel_file else self._worksheet(table).row_count
        # Sampling and list-style reads must not download the entire worksheet.
        # Key handoffs still scan the key column range because Sheets has no SQL
        # WHERE pushdown; callers use those for explicit cross-source joins.
        end_row = min(last_row, limit + 1) if key_column is None and keys is None else last_row
        rows, metrics = self._read_projected_rows(table, requested, 2, end_row)
        if key_column is not None and keys is not None:
            rows = [row for row in rows if any(self._same_key(row.get(key_column), key) for key in keys)]
        result = [{column: row.get(column) for column in (columns or requested)} for row in rows[:limit]]
        self.last_query_metrics = {**metrics, "table": table, "operation": "key_lookup", "rows_returned": len(result), "limit": limit}
        return result

    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300, *, columns: set[str] | None = None) -> list[dict[str, Any]]:
        headers = self._load_headers(table)
        requested = set(columns or headers)
        if column:
            requested.add(column)
        if not requested <= set(headers):
            raise ValueError(f"Unknown projected column(s) for {table}: {sorted(requested - set(headers))}")
        last_row = len(self._excel_tables[table][1]) + 1 if self._excel_file else self._worksheet(table).row_count
        rows, metrics = self._read_projected_rows(table, requested, 2, last_row)
        if column is not None:
            rows = [row for row in rows if self._same_key(row.get(column), value)]
        result = [{key: row.get(key) for key in (columns or requested)} for row in rows[:limit]]
        self.last_query_metrics = {**metrics, "table": table, "operation": "find", "rows_returned": len(result), "limit": limit}
        return result

    def duplicate_keys(self, table: str, primary_key: str) -> dict[str, Any]:
        values = self.column_values(table, primary_key)
        counts = Counter(value for value in values if value not in (None, ""))
        duplicates = [(value, occurrences) for value, occurrences in counts.items() if occurrences > 1]
        duplicates.sort(key=lambda item: (-item[1], str(item[0])))
        return {
            "duplicate_key_count": len(duplicates),
            "duplicate_row_count": sum(occurrences - 1 for _, occurrences in duplicates),
            "missing_key_rows": sum(value in (None, "") for value in values),
            "total_rows": len(values),
            "samples": [{"primary_key": value, "occurrences": occurrences} for value, occurrences in duplicates[:20]],
        }
