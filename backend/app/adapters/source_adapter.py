"""Adapter contract for sources used by Builder and read-only projection."""

from abc import ABC, abstractmethod
import sqlite3
from pathlib import Path
from typing import Any


class SourceAdapter(ABC):
    supports_updates = False
    source_type: str

    @abstractmethod
    def inspect_schema(self) -> dict[str, Any]: ...

    @abstractmethod
    def table_columns(self, table: str) -> set[str]: ...

    @abstractmethod
    def read_rows(self, table: str) -> list[dict[str, Any]]: ...

    @abstractmethod
    def values(self, table: str, column: str) -> set[Any]: ...

    @abstractmethod
    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300) -> list[dict[str, Any]]: ...

    @abstractmethod
    def duplicate_keys(self, table: str, primary_key: str) -> dict[str, Any]: ...

    def fetch_rows(self, table: str, *, columns: set[str] | None = None, key_column: str | None = None, keys: set[Any] | None = None, limit: int = 500) -> list[dict[str, Any]]:
        """Restricted read contract for federated queries.

        Adapters may override this with parameterized source-native lookups.
        The safe fallback intentionally exposes no arbitrary SQL and enforces a
        bounded result even for sources without query pushdown (e.g. Sheets).
        """
        if limit < 1 or limit > 5_000:
            raise ValueError("Federated source reads require a limit between 1 and 5000")
        rows = self.read_rows(table)
        if key_column is not None and keys is not None:
            rows = [row for row in rows if row.get(key_column) in keys]
        if columns is not None:
            rows = [{column: row.get(column) for column in columns} for row in rows]
        return rows[:limit]

    def search_rows(self, table: str, columns: set[str], keyword: str, limit: int = 20) -> list[dict[str, Any]]:
        """Bounded case-insensitive search over explicitly mapped columns."""
        if not columns or limit < 1 or limit > 100:
            return []
        needle = keyword.casefold()
        rows = self.read_rows(table)
        return [row for row in rows if any(needle in str(row.get(column, "")).casefold() for column in columns)][:limit]

    def count_rows(self, table: str, *, primary_key: str, filters: list[dict[str, Any]] | None = None, key_column: str | None = None, keys: set[Any] | None = None) -> int:
        """Count valid mapped records; SQL adapters should push this down."""
        rows = self.read_rows(table)
        if key_column is not None and keys is not None:
            rows = [row for row in rows if row.get(key_column) in keys]
        rows = [row for row in rows if row.get(primary_key) is not None and str(row[primary_key]).strip()]
        return sum(1 for row in rows if all(_matches_source_filter(row.get(item["column"]), item["operator"], item.get("value")) for item in (filters or [])))

    def update_row(self, table: str, primary_key: str, key_value: Any, changes: dict[str, Any], expected: dict[str, Any] | None = None) -> dict[str, Any]:
        """Update one mapped source row; unsupported sources remain read-only."""
        raise NotImplementedError(f"{self.source_type} source does not support graph editing")


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _matches_source_filter(value: Any, operator: str, expected: Any) -> bool:
    if operator == "=":
        return value == expected
    if operator == "!=":
        return value != expected
    if operator == "IN":
        return isinstance(expected, list) and value in expected
    if operator == "LIKE":
        return str(expected).replace("%", "").casefold() in str(value or "").casefold()
    if value is None: return False
    if operator == ">": return value > expected
    if operator == ">=": return value >= expected
    if operator == "<": return value < expected
    if operator == "<=": return value <= expected
    raise ValueError(f"Unsupported count filter operator: {operator}")


def sql_filter_clause(column: str, operator: str, expected: Any, placeholder: str) -> tuple[str, list[Any]]:
    """Compile one already-validated Mapping filter to parameterized SQL."""
    identifier = quote_identifier(column)
    if operator == "IN":
        if not isinstance(expected, list) or not expected:
            return "1 = 0", []
        return f"{identifier} IN ({', '.join(placeholder for _ in expected)})", expected
    if operator == "LIKE":
        needle = str(expected).replace("%", "")
        needle = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"LOWER(CAST({identifier} AS TEXT)) LIKE LOWER({placeholder}) ESCAPE '\\'", [f"%{needle}%"]
    if operator not in {"=", "!=", ">", ">=", "<", "<="}:
        raise ValueError(f"Unsupported count filter operator: {operator}")
    return f"{identifier} {operator} {placeholder}", [expected]


class SQLiteSourceAdapter(SourceAdapter):
    supports_updates = True
    source_type = "sqlite"

    def __init__(self, path: Path):
        self.path = path

    def _connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def inspect_schema(self) -> dict[str, Any]:
        with self._connection() as connection:
            tables = []
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
                name = row["name"]
                columns = [{"name": item["name"], "type": item["type"], "nullable": item["notnull"] == 0, "default": item["dflt_value"], "primary_key": item["pk"] > 0} for item in connection.execute(f"PRAGMA table_info({quote_identifier(name)})")]
                foreign_keys = [{"column": item["from"], "target_table": item["table"], "target_column": item["to"]} for item in connection.execute(f"PRAGMA foreign_key_list({quote_identifier(name)})")]
                samples = [dict(item) for item in connection.execute(f"SELECT * FROM {quote_identifier(name)} LIMIT 5")]
                count = connection.execute(f"SELECT COUNT(*) FROM {quote_identifier(name)}").fetchone()[0]
                tables.append({"name": name, "row_count": count, "columns": columns, "foreign_keys": foreign_keys, "sample_rows": samples})
        return {"source_type": self.source_type, "path": str(self.path), "tables": tables}

    def table_columns(self, table: str) -> set[str]:
        with self._connection() as connection:
            return {row["name"] for row in connection.execute(f"PRAGMA table_info({quote_identifier(table)})")}

    def read_rows(self, table: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            return [dict(row) for row in connection.execute(f"SELECT * FROM {quote_identifier(table)}")]

    def fetch_rows(self, table: str, *, columns: set[str] | None = None, key_column: str | None = None, keys: set[Any] | None = None, limit: int = 500) -> list[dict[str, Any]]:
        if limit < 1 or limit > 5_000:
            raise ValueError("Federated source reads require a limit between 1 and 5000")
        available = self.table_columns(table)
        selected = columns or available
        if not selected <= available:
            raise ValueError(f"Unknown projected column(s) for {table}: {sorted(selected - available)}")
        sql = f"SELECT {', '.join(quote_identifier(column) for column in sorted(selected))} FROM {quote_identifier(table)}"
        params: list[Any] = []
        if key_column is not None and keys is not None:
            if key_column not in available:
                raise ValueError(f"Unknown key column for {table}: {key_column}")
            if not keys:
                return []
            sql += f" WHERE {quote_identifier(key_column)} IN ({', '.join('?' for _ in keys)})"
            params.extend(keys)
        sql += " LIMIT ?"; params.append(limit)
        with self._connection() as connection:
            return [dict(row) for row in connection.execute(sql, params)]

    def count_rows(self, table: str, *, primary_key: str, filters: list[dict[str, Any]] | None = None, key_column: str | None = None, keys: set[Any] | None = None) -> int:
        available = self.table_columns(table)
        if primary_key not in available or any(item["column"] not in available for item in (filters or [])):
            raise ValueError("Invalid count table or Mapping column")
        if key_column is not None and key_column not in available:
            raise ValueError("Invalid count handoff key column")
        if key_column is not None and keys is not None and not keys:
            return 0
        clauses = [f"{quote_identifier(primary_key)} IS NOT NULL", f"TRIM(CAST({quote_identifier(primary_key)} AS TEXT)) <> ''"]
        params: list[Any] = []
        if key_column is not None and keys is not None:
            clauses.append(f"{quote_identifier(key_column)} IN ({', '.join('?' for _ in keys)})")
            params.extend(keys)
        for item in filters or []:
            clause, values = sql_filter_clause(item["column"], item["operator"], item.get("value"), "?")
            clauses.append(clause); params.extend(values)
        sql = f"SELECT COUNT(*) FROM {quote_identifier(table)} WHERE {' AND '.join(clauses)}"
        with self._connection() as connection:
            return int(connection.execute(sql, params).fetchone()[0])

    def search_rows(self, table: str, columns: set[str], keyword: str, limit: int = 20) -> list[dict[str, Any]]:
        available = self.table_columns(table)
        if not columns or not columns <= available or limit < 1 or limit > 100:
            raise ValueError("Invalid graph search columns or limit")
        terms = " OR ".join(f"CAST({quote_identifier(column)} AS TEXT) LIKE ?" for column in sorted(columns))
        params = [f"%{keyword}%" for _ in columns]
        params.append(limit)
        with self._connection() as connection:
            return [dict(row) for row in connection.execute(f"SELECT * FROM {quote_identifier(table)} WHERE {terms} LIMIT ?", params)]

    def values(self, table: str, column: str) -> set[Any]:
        with self._connection() as connection:
            return {row[0] for row in connection.execute(f"SELECT {quote_identifier(column)} FROM {quote_identifier(table)}")}

    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300) -> list[dict[str, Any]]:
        sql = f"SELECT * FROM {quote_identifier(table)}"; params: list[Any] = []
        if column is not None: sql += f" WHERE {quote_identifier(column)} = ?"; params.append(value)
        sql += " LIMIT ?"; params.append(limit)
        with self._connection() as connection:
            return [dict(row) for row in connection.execute(sql, params)]

    def update_row(self, table: str, primary_key: str, key_value: Any, changes: dict[str, Any], expected: dict[str, Any] | None = None) -> dict[str, Any]:
        available = self.table_columns(table)
        if primary_key not in available or not changes or not set(changes) <= available:
            raise ValueError("Invalid table, primary key, or update columns")
        assignments = ", ".join(f"{quote_identifier(column)} = ?" for column in changes)
        where = [f"{quote_identifier(primary_key)} = ?"]
        params: list[Any] = [*changes.values(), key_value]
        for column, value in (expected or {}).items():
            if column not in available or column == primary_key:
                raise ValueError("Invalid optimistic concurrency field")
            where.append(f"{quote_identifier(column)} IS ?")
            params.append(value)
        with self._connection() as connection:
            cursor = connection.execute(f"UPDATE {quote_identifier(table)} SET {assignments} WHERE {' AND '.join(where)}", params)
            if cursor.rowcount != 1:
                raise LookupError("Record was not found or changed since it was loaded")
            row = connection.execute(f"SELECT * FROM {quote_identifier(table)} WHERE {quote_identifier(primary_key)} = ?", (key_value,)).fetchone()
            if row is None:
                raise LookupError("Updated record could not be reloaded")
            return dict(row)

    def duplicate_keys(self, table: str, primary_key: str) -> dict[str, Any]:
        key, table_name = quote_identifier(primary_key), quote_identifier(table)
        grouped = f"SELECT {key} AS key_value, COUNT(*) AS occurrences FROM {table_name} WHERE {key} IS NOT NULL GROUP BY {key} HAVING COUNT(*) > 1"
        with self._connection() as connection:
            counts = connection.execute(f"SELECT COUNT(*), COALESCE(SUM(occurrences - 1), 0) FROM ({grouped})").fetchone()
            samples = [{"primary_key": row[0], "occurrences": row[1]} for row in connection.execute(f"{grouped} ORDER BY occurrences DESC, key_value LIMIT 20")]
        return {"duplicate_key_count": counts[0], "duplicate_row_count": counts[1], "samples": samples}


def create_source_adapter(source_type: str, config: dict[str, Any]) -> SourceAdapter:
    if source_type == "sqlite":
        return SQLiteSourceAdapter(Path(config["path"]))
    if source_type == "postgresql":
        from app.adapters.postgres_source_adapter import PostgreSQLSourceAdapter
        return PostgreSQLSourceAdapter(config)
    if source_type == "google_sheets":
        from app.adapters.google_sheets_source_adapter import GoogleSheetsSourceAdapter
        return GoogleSheetsSourceAdapter(config)
    raise ValueError(f"Unsupported source type: {source_type}")
