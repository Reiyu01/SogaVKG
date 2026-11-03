"""Read-only table adapter for project-scoped CSV/TSV/XLSX preflight uploads."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import load_workbook


class UploadedTableAdapter:
    source_type = "uploaded_file"

    def __init__(self, path: Path, transformations: dict[str, list[dict[str, Any]]] | None = None, table_name: str | None = None):
        self.path = path
        self.tables, self.raw_headers = self._load(path, table_name)
        self.transformations = transformations or {}

    @classmethod
    def _load(cls, path: Path, table_name: str | None = None) -> tuple[dict[str, pd.DataFrame], dict[str, list[str]]]:
        suffix = path.suffix.lower()
        try:
            if suffix in {".csv", ".tsv"}:
                delimiter = "\t" if suffix == ".tsv" else ","
                frame = None
                headers = []
                parse_error = None
                for encoding in ("utf-8-sig", "big5"):
                    try:
                        with path.open("r", encoding=encoding, newline="") as handle:
                            headers = next(csv.reader(handle, delimiter=delimiter), [])
                        frame = pd.read_csv(path, dtype=object, keep_default_na=False, sep=delimiter, encoding=encoding)
                        break
                    except UnicodeDecodeError as error:
                        parse_error = error
                if frame is None:
                    raise ValueError("CSV/TSV must use UTF-8 or Big5 encoding") from parse_error
                name = (table_name or path.stem)[:120] or "table"
                return {name: frame}, {name: [str(item or "") for item in headers]}
            if suffix == ".xlsx":
                workbook = None
                raw_workbook = None
                try:
                    workbook = pd.ExcelFile(path, engine="openpyxl")
                    raw_workbook = load_workbook(path, read_only=True, data_only=True)
                    tables: dict[str, pd.DataFrame] = {}
                    headers: dict[str, list[str]] = {}
                    if table_name and table_name not in workbook.sheet_names:
                        raise ValueError(f"Worksheet {table_name!r} does not exist")
                    sheet_names = [table_name] if table_name else workbook.sheet_names
                    for sheet_name in sheet_names:
                        frame = pd.read_excel(workbook, sheet_name=sheet_name, dtype=object, keep_default_na=False)
                        tables[sheet_name] = frame
                        worksheet = raw_workbook[sheet_name]
                        raw_header = next(worksheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
                        headers[sheet_name] = [str(item or "") for item in raw_header]
                    return tables, headers
                finally:
                    if workbook is not None:
                        workbook.close()
                    if raw_workbook is not None:
                        raw_workbook.close()
        except Exception as error:
            raise ValueError(f"Could not parse uploaded table: {error}") from error
        raise ValueError("Supported tabular uploads are CSV, TSV, and XLSX")

    def inspect_schema(self) -> dict[str, Any]:
        tables = []
        for name, frame in self.tables.items():
            headers = self.raw_headers.get(name, [])
            normalized = [value.strip().casefold() for value in headers if value.strip()]
            duplicates = sorted({value for value in normalized if normalized.count(value) > 1})
            tables.append({
                "name": name,
                "row_count": len(frame),
                "columns": [{"name": str(column), "type": str(frame[column].dtype), "nullable": True, "primary_key": False} for column in frame.columns],
                "foreign_keys": [],
                "header_issues": {
                    "blank_headers": [index + 1 for index, value in enumerate(headers) if not value.strip()],
                    "duplicate_headers": duplicates,
                },
                "sample_rows": self.fetch_rows(name, limit=5),
            })
        return {"source_type": self.source_type, "tables": tables}

    def table_columns(self, table: str) -> set[str]:
        if table not in self.tables:
            raise ValueError(f"Uploaded table {table!r} does not exist")
        return {str(column) for column in self.tables[table].columns}

    def _transformed_frame(self, table: str) -> pd.DataFrame:
        if table not in self.tables:
            raise ValueError(f"Uploaded table {table!r} does not exist")
        frame = self.tables[table].copy()
        for item in self.transformations.get(table, []):
            column, operation = item.get("column"), item.get("operation")
            if column not in frame.columns:
                raise ValueError(f"Unknown uploaded column: {column!r}")
            if operation == "trim_whitespace":
                frame[column] = frame[column].map(lambda value: value.strip() if isinstance(value, str) else value)
            elif operation == "blank_to_null":
                frame[column] = frame[column].map(lambda value: None if isinstance(value, str) and not value.strip() else value)
            else:
                raise ValueError(f"Unsupported uploaded transformation: {operation!r}")
        return frame

    @staticmethod
    def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
        records = []
        for source_row in frame.to_dict(orient="records"):
            row = {}
            for key, value in source_row.items():
                if pd.isna(value):
                    row[str(key)] = None
                elif hasattr(value, "item"):
                    row[str(key)] = value.item()
                elif hasattr(value, "isoformat") and not isinstance(value, (str, bytes)):
                    row[str(key)] = value.isoformat()
                else:
                    row[str(key)] = value
            records.append(row)
        return records

    def fetch_rows(self, table: str, *, columns: set[str] | None = None, key_column: str | None = None, keys: set[Any] | None = None, limit: int = 500) -> list[dict[str, Any]]:
        if table not in self.tables:
            raise ValueError(f"Uploaded table {table!r} does not exist")
        if limit < 1 or limit > 5_000:
            raise ValueError("Uploaded table reads require a limit between 1 and 5000")
        frame = self._transformed_frame(table)
        available = self.table_columns(table)
        if columns is not None and not columns <= available:
            raise ValueError(f"Unknown uploaded columns: {sorted(columns - available)}")
        if key_column is not None and key_column not in available:
            raise ValueError(f"Unknown uploaded key column: {key_column}")
        if columns is not None:
            frame = frame[[column for column in frame.columns if str(column) in columns]]
        if key_column is not None and keys is not None:
            frame = frame[frame[key_column].isin(keys)]
        return self._records(frame.head(limit))

    def read_rows(self, table: str) -> list[dict[str, Any]]:
        return self._records(self._transformed_frame(table))

    def values(self, table: str, column: str) -> set[Any]:
        if column not in self.table_columns(table):
            raise ValueError(f"Unknown uploaded column: {column}")
        return set(self._transformed_frame(table)[column].dropna().tolist())

    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300) -> list[dict[str, Any]]:
        frame = self._transformed_frame(table)
        if column is not None:
            frame = frame[frame[column] == value]
        return self._records(frame.head(limit))

    def duplicate_keys(self, table: str, primary_key: str) -> dict[str, Any]:
        series = self._transformed_frame(table)[primary_key].dropna()
        counts = series.value_counts()
        duplicates = counts[counts > 1]
        return {
            "duplicate_key_count": int(len(duplicates)),
            "duplicate_row_count": int((duplicates - 1).sum()),
            "samples": [{"primary_key": str(key), "occurrences": int(count)} for key, count in duplicates.head(20).items()],
        }

    def count_rows(self, table: str, *, primary_key: str, filters: list[dict[str, Any]] | None = None, key_column: str | None = None, keys: set[Any] | None = None) -> int:
        frame = self._transformed_frame(table)
        if primary_key not in frame.columns:
            raise ValueError(f"Unknown uploaded primary key column: {primary_key}")
        if key_column is not None:
            if key_column not in frame.columns:
                raise ValueError(f"Unknown uploaded handoff column: {key_column}")
            if keys is not None:
                frame = frame[frame[key_column].isin(keys)]
        frame = frame[frame[primary_key].notna() & frame[primary_key].map(lambda value: bool(str(value).strip()))]
        for item in filters or []:
            if item.get("column") not in frame.columns:
                raise ValueError(f"Unknown uploaded filter column: {item.get('column')!r}")
            column, operator, expected = item["column"], item["operator"], item.get("value")
            if operator == "=": frame = frame[frame[column] == expected]
            elif operator == "!=": frame = frame[frame[column] != expected]
            elif operator == "IN": frame = frame[frame[column].isin(expected if isinstance(expected, list) else [])]
            elif operator == "LIKE": frame = frame[frame[column].astype(str).str.contains(str(expected).replace("%", ""), case=False, regex=False)]
            else: raise ValueError(f"Unsupported uploaded count filter: {operator!r}")
        return int(len(frame))

    def group_value_counts(self, table: str, *, primary_key: str, group_column: str, filters: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        frame = self._transformed_frame(table)
        requested = {primary_key, group_column} | {item["column"] for item in (filters or [])}
        if not requested <= set(frame.columns):
            raise ValueError(f"Unknown grouped count column(s): {sorted(requested - set(frame.columns))}")
        frame = frame[frame[primary_key].notna() & frame[primary_key].map(lambda value: bool(str(value).strip()))]
        for item in filters or []:
            column, operator, expected = item["column"], item["operator"], item.get("value")
            if operator == "=": frame = frame[frame[column] == expected]
            elif operator == "!=": frame = frame[frame[column] != expected]
            elif operator == "IN": frame = frame[frame[column].isin(expected if isinstance(expected, list) else [])]
            elif operator == "LIKE": frame = frame[frame[column].astype(str).str.contains(str(expected).replace("%", ""), case=False, regex=False)]
            elif operator == ">": frame = frame[frame[column] > expected]
            elif operator == ">=": frame = frame[frame[column] >= expected]
            elif operator == "<": frame = frame[frame[column] < expected]
            elif operator == "<=": frame = frame[frame[column] <= expected]
            else: raise ValueError(f"Unsupported uploaded count filter: {operator!r}")
        grouped = frame.groupby(group_column, dropna=False).size().sort_values(ascending=False)
        return [{"value": None if pd.isna(value) else value, "count": int(count)} for value, count in grouped.items()]


def upload_directory(root: Path, project_id: str, upload_id: str) -> Path:
    """Resolve a validated project/upload pair without trusting path segments."""
    import uuid
    try:
        safe_project = str(uuid.UUID(project_id))
        safe_upload = str(uuid.UUID(upload_id))
    except (ValueError, TypeError) as error:
        raise ValueError("Invalid project or upload ID") from error
    return root / safe_project / safe_upload
