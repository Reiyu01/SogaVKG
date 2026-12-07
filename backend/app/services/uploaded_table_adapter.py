"""Read-only table adapter for project-scoped CSV/TSV/XLSX preflight uploads."""

from __future__ import annotations

import csv
from pathlib import Path
import sqlite3
from typing import Any

import pandas as pd
from openpyxl import load_workbook

from app.adapters.source_adapter import SourceAdapter
from app.services.upload_snapshot import UploadSnapshot


class UploadedTableParseError(ValueError):
    """A safe, structured parse failure for an uploaded tabular file."""

    def __init__(self, code: str, message: str, *, sheet_name: str | None = None):
        super().__init__(message)
        self.upload_error_code = code
        self.sheet_name = sheet_name


class UploadedTableAdapter(SourceAdapter):
    source_type = "uploaded_file"

    def __init__(self, path: Path, transformations: dict[str, list[dict[str, Any]]] | None = None,
                 table_name: str | None = None, *, snapshot: bool = False):
        self.path = path
        self.transformations = transformations or {}
        self.tables = {}
        self.raw_headers = {}
        self.snapshot = None
        self.snapshot_status = None
        if snapshot:
            try:
                self.snapshot, self.snapshot_status = UploadSnapshot.open(path, table_name, lambda: self._snapshot_tables(table_name))
            except (OSError, sqlite3.Error):
                # A read-only upload directory can still serve the original file.
                self.snapshot_status = "fallback"
            else:
                self.raw_headers = {name: table["headers"] for name, table in self.snapshot.tables.items()}
                return
        if not self.tables:
            self.tables, self.raw_headers = self._load(path, table_name)

    @classmethod
    def from_upload(cls, directory: Path, stored_name: str, transformations=None, table_name=None):
        return cls(directory / "original" / stored_name, transformations, table_name, snapshot=True)

    def _snapshot_tables(self, table_name):
        self.tables, self.raw_headers = self._load(self.path, table_name)
        for name, frame in self.tables.items():
            rows = ([None if pd.isna(value) else value for value in row]
                    for row in frame.itertuples(index=False, name=None))
            yield name, list(frame.columns), self.raw_headers[name], len(frame), list(frame.dtypes.astype(str)), rows

    @classmethod
    def _load(cls, path: Path, table_name: str | None = None) -> tuple[dict[str, pd.DataFrame], dict[str, list[str]]]:
        suffix = path.suffix.lower()
        if suffix in {".csv", ".tsv"}:
            return cls._load_delimited(path, table_name, suffix)
        if suffix == ".xlsx":
            return cls._load_xlsx(path, table_name)
        raise UploadedTableParseError("unsupported_format", "Supported tabular uploads are CSV, TSV, and XLSX")

    @staticmethod
    def _detect_encoding(path: Path) -> tuple[str, str]:
        """Return the first supported text encoding and a decoded sample."""
        encodings = ("utf-8-sig", "utf-8", "cp950", "big5", "utf-16")
        last_decode_error = None
        for candidate in encodings:
            try:
                with path.open("r", encoding=candidate, newline="") as handle:
                    return candidate, handle.read(64 * 1024)
            except UnicodeDecodeError as error:
                last_decode_error = error
        raise UploadedTableParseError(
            "unsupported_encoding",
            "CSV/TSV text encoding is not supported; use UTF-8, Big5/CP950, or UTF-16 with a byte-order mark.",
        ) from last_decode_error

    @staticmethod
    def _load_delimited(path: Path, table_name: str | None, suffix: str) -> tuple[dict[str, pd.DataFrame], dict[str, list[str]]]:
        encoding, sample = UploadedTableAdapter._detect_encoding(path)
        delimiter = "\t" if suffix == ".tsv" else UploadedTableAdapter._detect_delimiter(sample)
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                reader = csv.reader(handle, delimiter=delimiter)
                headers = next((row for row in reader if row and not (len(row) == 1 and not str(row[0]).strip())), [])
            frame = pd.read_csv(path, dtype=object, keep_default_na=False, sep=delimiter, encoding=encoding)
        except pd.errors.EmptyDataError as error:
            raise UploadedTableParseError("empty_file", "The CSV/TSV file has no readable header or data rows.") from error
        except (pd.errors.ParserError, csv.Error) as error:
            raise UploadedTableParseError("malformed_rows", "CSV/TSV rows have inconsistent columns or invalid quoting.") from error
        except UnicodeDecodeError as error:
            raise UploadedTableParseError("unsupported_encoding", "CSV/TSV text encoding could not be decoded.") from error

        if not headers or len(frame.columns) == 0:
            raise UploadedTableParseError("missing_header", "CSV/TSV has no readable header row.")
        name = (table_name or path.stem)[:120] or "table"
        return {name: frame}, {name: [str(item or "") for item in headers]}

    @staticmethod
    def _detect_delimiter(sample: str) -> str:
        if not sample.strip():
            return ","
        try:
            return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
        except csv.Error:
            return ","

    @staticmethod
    def _load_xlsx(path: Path, table_name: str | None) -> tuple[dict[str, pd.DataFrame], dict[str, list[str]]]:
        workbook = None
        raw_workbook = None
        try:
            workbook = pd.ExcelFile(path, engine="openpyxl")
            raw_workbook = load_workbook(path, read_only=True, data_only=True)
        except (FileNotFoundError, PermissionError):
            if workbook is not None:
                workbook.close()
            if raw_workbook is not None:
                raw_workbook.close()
            raise
        except Exception as error:
            if workbook is not None:
                workbook.close()
            if raw_workbook is not None:
                raw_workbook.close()
            raise UploadedTableParseError(
                "invalid_workbook",
                "The file is not a readable XLSX workbook or the workbook is damaged or protected.",
            ) from error

        try:
            if not workbook.sheet_names:
                raise UploadedTableParseError("no_worksheets", "The XLSX workbook contains no worksheets.")
            if table_name and table_name not in workbook.sheet_names:
                raise UploadedTableParseError("worksheet_not_found", "The selected worksheet does not exist.", sheet_name=table_name)
            sheet_names = [table_name] if table_name else workbook.sheet_names
            tables: dict[str, pd.DataFrame] = {}
            headers: dict[str, list[str]] = {}
            for sheet_name in sheet_names:
                try:
                    frame = pd.read_excel(workbook, sheet_name=sheet_name, dtype=object, keep_default_na=False)
                    worksheet = raw_workbook[sheet_name]
                    raw_header = next(worksheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
                except Exception as error:
                    raise UploadedTableParseError(
                        "worksheet_unreadable",
                        "The worksheet could not be parsed. Check for damaged cells, unsupported workbook features, or a title row above the column headers.",
                        sheet_name=sheet_name,
                    ) from error
                tables[sheet_name] = frame
                headers[sheet_name] = [str(item or "") for item in raw_header]
            return tables, headers
        finally:
            workbook.close()
            raw_workbook.close()

    def inspect_schema(self) -> dict[str, Any]:
        tables = []
        for name in self.raw_headers:
            headers = self.raw_headers.get(name, [])
            normalized = [value.strip().casefold() for value in headers if value.strip()]
            duplicates = sorted({value for value in normalized if normalized.count(value) > 1})
            if self.snapshot is not None:
                definition = self.snapshot.tables[name]
                row_count = definition["row_count"]
                columns = zip(definition["columns"], definition["types"])
            else:
                frame = self.tables[name]
                row_count = len(frame)
                columns = zip(frame.columns, frame.dtypes)
            tables.append({
                "name": name,
                "row_count": row_count,
                "columns": [{"name": str(column), "type": str(dtype), "nullable": True, "primary_key": False} for column, dtype in columns],
                "foreign_keys": [],
                "header_issues": {
                    "blank_headers": [index + 1 for index, value in enumerate(headers) if not value.strip()],
                    "duplicate_headers": duplicates,
                },
                "sample_rows": self.fetch_rows(name, limit=5),
            })
        return {"source_type": self.source_type, "tables": tables}

    def table_columns(self, table: str) -> set[str]:
        if table not in self.raw_headers:
            raise ValueError(f"Uploaded table {table!r} does not exist")
        if self.snapshot is not None:
            return {str(column) for column in self.snapshot.tables[table]["columns"]}
        return {str(column) for column in self.tables[table].columns}

    def _transformed_frame(self, table: str) -> pd.DataFrame:
        if table not in self.raw_headers:
            raise ValueError(f"Uploaded table {table!r} does not exist")
        if table not in self.tables:
            self.tables[table] = self._snapshot_frame(table)
        return self._apply_transformations(table, self.tables[table])

    def _snapshot_frame(self, table: str, offset: int = 0, limit: int = -1):
        columns = self.snapshot.tables[table]["columns"]
        return pd.DataFrame(self.snapshot.read(table, offset=offset, limit=limit), columns=columns, dtype=object)

    def _apply_transformations(self, table: str, frame: pd.DataFrame) -> pd.DataFrame:
        rules = self.transformations.get(table, [])
        if not rules:
            return frame
        frame = frame.copy()
        for item in rules:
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
        if table not in self.raw_headers:
            raise ValueError(f"Uploaded table {table!r} does not exist")
        if limit < 1 or limit > 5_000:
            raise ValueError("Uploaded table reads require a limit between 1 and 5000")
        if key_column is None and self.snapshot is not None and (columns is None or columns):
            return self.query_rows(table, columns=self.table_columns(table) if columns is None else columns, limit=limit)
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

    def query_rows(
        self, table: str, *, columns: set[str], filters: list[dict[str, Any]] | None = None,
        order_by: tuple[str, str] | None = None, limit: int = 100, offset: int = 0,
    ) -> list[dict[str, Any]]:
        if filters or order_by:
            return super().query_rows(table, columns=columns, filters=filters, order_by=order_by, limit=limit, offset=offset)
        if not columns or limit < 1 or offset < 0:
            raise ValueError("A query needs projected columns, a positive limit, and a non-negative offset")
        unknown = columns - self.table_columns(table)
        if unknown:
            raise ValueError(f"Unknown source column(s): {sorted(unknown)}")
        if self.snapshot is not None and table not in self.tables:
            frame = self._apply_transformations(table, self._snapshot_frame(table, offset, limit))
        else:
            frame = self._transformed_frame(table).iloc[offset:offset + limit]
        selected = [column for column in frame.columns if str(column) in columns]
        return self._records(frame[selected])

    def read_rows(self, table: str) -> list[dict[str, Any]]:
        return self._records(self._transformed_frame(table))

    def values(self, table: str, column: str) -> set[Any]:
        if column not in self.table_columns(table):
            raise ValueError(f"Unknown uploaded column: {column}")
        return set(self._transformed_frame(table)[column].dropna().tolist())

    def column_values(self, table: str, column: str) -> list[Any]:
        if column not in self.table_columns(table):
            raise ValueError(f"Unknown uploaded column: {column}")
        return self._transformed_frame(table)[column].tolist()

    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300,
                  *, columns: set[str] | None = None) -> list[dict[str, Any]]:
        frame = self._transformed_frame(table)
        if column is not None:
            values = frame[column]
            matches = values == value
            if isinstance(value, str) and not matches.any():
                # Graph record IDs arrive through HTTP as strings, including Excel numeric keys.
                matches = values.notna() & (values.map(str) == value)
            frame = frame[matches]
        if columns is not None:
            unknown = columns - self.table_columns(table)
            if unknown:
                raise ValueError(f"Unknown source column(s): {sorted(unknown)}")
            frame = frame[[column for column in frame.columns if str(column) in columns]]
        return self._records(frame.head(limit))

    def duplicate_keys(self, table: str, primary_key: str) -> dict[str, Any]:
        if primary_key not in self.table_columns(table):
            raise ValueError(f"Unknown uploaded primary key column: {primary_key}")
        values = self.column_values(table, primary_key)
        series = pd.Series([value for value in values if value is not None and str(value).strip()])
        counts = series.value_counts()
        duplicates = counts[counts > 1]
        return {
            "total_rows": len(values),
            "missing_key_rows": sum(value is None or not str(value).strip() for value in values),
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
