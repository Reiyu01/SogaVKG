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

    def iter_rows(self, table: str, *, columns: set[str] | None = None, batch_size: int = 1_000):
        """Fallback row iterator; SQL adapters override this with cursor batches."""
        if batch_size < 1 or batch_size > 10_000:
            raise ValueError("Row iteration batch size must be between 1 and 10000")
        for row in self.read_rows(table):
            yield row if columns is None else {column: row.get(column) for column in columns}

    @abstractmethod
    def values(self, table: str, column: str) -> set[Any]: ...

    @abstractmethod
    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300, *, columns: set[str] | None = None) -> list[dict[str, Any]]: ...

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

    def query_rows(self, table: str, *, columns: set[str], filters: list[dict[str, Any]] | None = None,
                   order_by: tuple[str, str] | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        """Execute a Mapping-validated, bounded read without exposing source SQL to callers."""
        available = self.table_columns(table)
        requested = set(columns) | {item["column"] for item in (filters or [])}
        if order_by:
            requested.add(order_by[0])
        if not requested <= available:
            raise ValueError(f"Unknown source column(s): {sorted(requested - available)}")
        if not columns or limit < 1 or offset < 0:
            raise ValueError("A query needs projected columns, a positive limit, and a non-negative offset")
        rows = self.read_rows(table)
        for item in filters or []:
            rows = [row for row in rows if _matches_source_filter(row.get(item["column"]), item["operator"], item.get("value"))]
        if order_by:
            column, direction = order_by
            rows.sort(key=lambda row: (row.get(column) is None, row.get(column)), reverse=direction == "DESC")
        return [{column: row.get(column) for column in columns} for row in rows[offset:offset + limit]]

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

    def group_value_counts(self, table: str, *, primary_key: str, group_column: str, filters: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Exact fallback grouping for non-SQL sources; SQL adapters push this down."""
        available = self.table_columns(table)
        requested = {primary_key, group_column} | {item["column"] for item in (filters or [])}
        if not requested <= available:
            raise ValueError(f"Unknown grouped count column(s): {sorted(requested - available)}")
        counts: dict[Any, int] = {}
        for row in self.read_rows(table):
            key = row.get(primary_key)
            if key is None or not str(key).strip():
                continue
            if not all(_matches_source_filter(row.get(item["column"]), item["operator"], item.get("value")) for item in (filters or [])):
                continue
            value = row.get(group_column)
            counts[value] = counts.get(value, 0) + 1
        return [{"value": value, "count": count} for value, count in sorted(counts.items(), key=lambda item: (-item[1], str(item[0])))]

    def group_count_rows(self, table: str, *, primary_key: str, group_column: str, keys: set[Any], filters: list[dict[str, Any]] | None = None) -> dict[Any, int]:
        """Count valid records by a relation key; SQL adapters should push this down."""
        if not keys:
            return {}
        rows = self.read_rows(table)
        counts: dict[Any, int] = {}
        for row in rows:
            group_key = row.get(group_column)
            if group_key not in keys or group_key is None:
                continue
            if row.get(primary_key) is None or not str(row[primary_key]).strip():
                continue
            if all(_matches_source_filter(row.get(item["column"]), item["operator"], item.get("value")) for item in (filters or [])):
                counts[group_key] = counts.get(group_key, 0) + 1
        return counts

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

    def query_rows(self, table: str, *, columns: set[str], filters: list[dict[str, Any]] | None = None,
                   order_by: tuple[str, str] | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        from app.adapters.sqlalchemy_core import query_rows, sqlite_engine
        return query_rows(sqlite_engine(str(self.path)), table, columns=columns, filters=filters, order_by=order_by, limit=limit, offset=offset)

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

    def iter_rows(self, table: str, *, columns: set[str] | None = None, batch_size: int = 1_000):
        if batch_size < 1 or batch_size > 10_000:
            raise ValueError("Row iteration batch size must be between 1 and 10000")
        available = self.table_columns(table)
        selected = columns or available
        if not selected or not selected <= available:
            raise ValueError("Invalid table columns for row iteration")
        projection = ", ".join(quote_identifier(column) for column in sorted(selected))
        with self._connection() as connection:
            cursor = connection.execute(f"SELECT {projection} FROM {quote_identifier(table)}")
            while rows := cursor.fetchmany(batch_size):
                for row in rows:
                    yield dict(row)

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
        if key_column is None and keys is None:
            from app.adapters.sqlalchemy_core import count_rows, sqlite_engine
            return count_rows(sqlite_engine(str(self.path)), table, primary_key=primary_key, filters=filters)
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

    def group_value_counts(self, table: str, *, primary_key: str, group_column: str, filters: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        from app.adapters.sqlalchemy_core import group_value_counts, sqlite_engine
        return group_value_counts(sqlite_engine(str(self.path)), table, primary_key=primary_key, group_column=group_column, filters=filters)

    def group_count_rows(self, table: str, *, primary_key: str, group_column: str, keys: set[Any], filters: list[dict[str, Any]] | None = None) -> dict[Any, int]:
        available = self.table_columns(table)
        if primary_key not in available or group_column not in available or any(item["column"] not in available for item in (filters or [])):
            raise ValueError("Invalid grouped count table or Mapping column")
        if not keys:
            return {}
        clauses = [f"{quote_identifier(primary_key)} IS NOT NULL", f"TRIM(CAST({quote_identifier(primary_key)} AS TEXT)) <> ''", f"{quote_identifier(group_column)} IN ({', '.join('?' for _ in keys)})"]
        params: list[Any] = list(keys)
        for item in filters or []:
            clause, values = sql_filter_clause(item["column"], item["operator"], item.get("value"), "?")
            clauses.append(clause); params.extend(values)
        sql = f"SELECT {quote_identifier(group_column)} AS group_key, COUNT(*) AS row_count FROM {quote_identifier(table)} WHERE {' AND '.join(clauses)} GROUP BY {quote_identifier(group_column)}"
        with self._connection() as connection:
            return {row["group_key"]: int(row["row_count"]) for row in connection.execute(sql, params)}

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
            return {row[0] for row in connection.execute(
                f"SELECT DISTINCT {quote_identifier(column)} FROM {quote_identifier(table)} "
                f"WHERE {quote_identifier(column)} IS NOT NULL"
            )}

    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300, *, columns: set[str] | None = None) -> list[dict[str, Any]]:
        available = self.table_columns(table)
        selected = columns or available
        if not selected <= available:
            raise ValueError(f"Unknown projected column(s) for {table}: {sorted(selected - available)}")
        sql = f"SELECT {', '.join(quote_identifier(item) for item in sorted(selected))} FROM {quote_identifier(table)}"; params: list[Any] = []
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
            counts = connection.execute(f"SELECT COUNT(*), COALESCE(SUM(occurrences - 1), 0) FROM ({grouped}) AS duplicate_groups").fetchone()
            samples = [{"primary_key": row[0], "occurrences": row[1]} for row in connection.execute(f"{grouped} ORDER BY occurrences DESC, key_value LIMIT 20")]
        return {"duplicate_key_count": counts[0], "duplicate_row_count": counts[1], "samples": samples}


class PreparedDatasetAdapter(SQLiteSourceAdapter):
    """Immutable project-managed data generated by the import workflow."""
    source_type = "prepared_dataset"
    supports_updates = False

    def update_row(self, table: str, primary_key: str, key_value: Any, changes: dict[str, Any], expected: dict[str, Any] | None = None) -> dict[str, Any]:
        raise NotImplementedError("Prepared datasets are immutable; update the source and prepare a new version")


class TransformingSourceAdapter(SourceAdapter):
    """Apply user-confirmed, read-only cleanup rules while an adapter reads rows."""

    def __init__(self, adapter: SourceAdapter, transformations: dict[str, list[dict[str, Any]]]):
        self.adapter = adapter
        self.transformations = transformations
        self.source_type = adapter.source_type
        self.supports_updates = adapter.supports_updates

    def _transform(self, table: str, rows: list[dict[str, Any]], only_columns: set[str] | None = None) -> list[dict[str, Any]]:
        rules = self.transformations.get(table, [])
        result = []
        for source_row in rows:
            row = dict(source_row)
            for item in rules:
                column, operation = item.get("column"), item.get("operation")
                if only_columns is not None and column not in only_columns:
                    continue
                if column not in row:
                    raise ValueError(f"Unknown source column for saved transformation: {column!r}")
                value = row[column]
                if operation == "trim_whitespace" and isinstance(value, str):
                    row[column] = value.strip()
                elif operation == "blank_to_null" and isinstance(value, str) and not value.strip():
                    row[column] = None
                elif operation not in {"trim_whitespace", "blank_to_null"}:
                    raise ValueError(f"Unsupported saved transformation: {operation!r}")
            result.append(row)
        return result

    def inspect_schema(self) -> dict[str, Any]:
        schema = self.adapter.inspect_schema()
        for table in schema.get("tables", []):
            if table.get("sample_rows"):
                table["sample_rows"] = self._transform(table["name"], table["sample_rows"])
        return schema

    def count_table_rows(self, table: str) -> int:
        counter = getattr(self.adapter, "count_table_rows", None)
        if counter is None:
            raise NotImplementedError(f"{self.source_type} source does not provide an exact table count")
        return counter(table)

    def table_columns(self, table: str) -> set[str]:
        return self.adapter.table_columns(table)

    def table_column_order(self, table: str) -> list[str]:
        ordering = getattr(self.adapter, "table_column_order", None)
        return ordering(table) if ordering else sorted(self.table_columns(table))

    def read_rows(self, table: str) -> list[dict[str, Any]]:
        return self._transform(table, self.adapter.read_rows(table))

    def iter_rows(self, table: str, *, columns: set[str] | None = None, batch_size: int = 1_000):
        reader = getattr(self.adapter, "iter_rows", None)
        rows = reader(table, columns=columns, batch_size=batch_size) if reader else iter(self.adapter.read_rows(table))
        rules = self.transformations.get(table, [])
        for source_row in rows:
            row = dict(source_row)
            for item in rules:
                column, operation = item.get("column"), item.get("operation")
                if columns is not None and column not in columns:
                    continue
                if column not in row:
                    raise ValueError(f"Unknown source column for saved transformation: {column!r}")
                value = row[column]
                if operation == "trim_whitespace" and isinstance(value, str):
                    row[column] = value.strip()
                elif operation == "blank_to_null" and isinstance(value, str) and not value.strip():
                    row[column] = None
                elif operation not in {"trim_whitespace", "blank_to_null"}:
                    raise ValueError(f"Unsupported saved transformation: {operation!r}")
            yield row

    @property
    def last_query_metrics(self) -> dict[str, Any] | None:
        return getattr(self.adapter, "last_query_metrics", None)

    def query_rows(self, table: str, *, columns: set[str], filters: list[dict[str, Any]] | None = None,
                   order_by: tuple[str, str] | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        filters = filters or []
        requested = set(columns) | {item["column"] for item in filters}
        if order_by:
            requested.add(order_by[0])
        transformed_columns = {item.get("column") for item in self.transformations.get(table, [])}
        if transformed_columns & requested and (filters or order_by):
            # A filter/order on a transformed value must run after cleanup to
            # preserve query semantics, so use the full-row safe fallback.
            if hasattr(self.adapter, "last_query_metrics"):
                self.adapter.last_query_metrics = None
            return SourceAdapter.query_rows(
                self, table, columns=columns, filters=filters,
                order_by=order_by, limit=limit, offset=offset,
            )

        fetch_columns = set(columns)
        rows = self.adapter.query_rows(
            table, columns=fetch_columns, filters=filters,
            order_by=order_by, limit=limit, offset=offset,
        )
        transformed = self._transform(table, rows, only_columns=fetch_columns)
        return [{column: row.get(column) for column in columns} for row in transformed]

    def fetch_rows(self, table: str, *, columns: set[str] | None = None, key_column: str | None = None, keys: set[Any] | None = None, limit: int = 500) -> list[dict[str, Any]]:
        rules = self.transformations.get(table, [])
        transformed_columns = {item.get("column") for item in rules}
        if key_column is not None and key_column in transformed_columns:
            rows = self.read_rows(table)
            rows = [row for row in rows if keys is None or row.get(key_column) in keys]
            if columns is not None:
                rows = [{column: row.get(column) for column in columns} for row in rows]
            return rows[:limit]
        rows = self._transform(table, self.adapter.fetch_rows(table, columns=columns, key_column=key_column, keys=keys, limit=limit))
        return rows

    def values(self, table: str, column: str) -> set[Any]:
        if column not in self.table_columns(table):
            raise ValueError(f"Unknown source column: {column}")
        rules = self.transformations.get(table, [])
        if not any(item.get("column") == column for item in rules):
            return self.adapter.values(table, column)
        return {value for value in self.column_values(table, column) if value is not None}

    def column_values(self, table: str, column: str) -> list[Any]:
        if column not in self.table_columns(table):
            raise ValueError(f"Unknown source column: {column}")
        reader = getattr(self.adapter, "column_values", None)
        if reader is None:
            return [row.get(column) for row in self.read_rows(table)]
        values = reader(table, column)
        return [self._transform(table, [{column: value}], only_columns={column})[0].get(column) for value in values]

    def count_rows(self, table: str, *, primary_key: str, filters: list[dict[str, Any]] | None = None, key_column: str | None = None, keys: set[Any] | None = None) -> int:
        transformed_columns = {item.get("column") for item in self.transformations.get(table, [])}
        affected = transformed_columns & ({primary_key, key_column} | {item.get("column") for item in (filters or [])})
        if not affected:
            return self.adapter.count_rows(table, primary_key=primary_key, filters=filters, key_column=key_column, keys=keys)
        return SourceAdapter.count_rows(self, table, primary_key=primary_key, filters=filters, key_column=key_column, keys=keys)

    def group_value_counts(self, table: str, *, primary_key: str, group_column: str, filters: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        transformed_columns = {item.get("column") for item in self.transformations.get(table, [])}
        requested = {primary_key, group_column} | {item["column"] for item in (filters or [])}
        if transformed_columns & requested:
            return SourceAdapter.group_value_counts(self, table, primary_key=primary_key, group_column=group_column, filters=filters)
        return self.adapter.group_value_counts(table, primary_key=primary_key, group_column=group_column, filters=filters)

    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300, *, columns: set[str] | None = None) -> list[dict[str, Any]]:
        rules = self.transformations.get(table, [])
        transformed = {item.get("column") for item in rules}
        requested = set(columns or self.table_columns(table)) | ({column} if column else set())
        if column not in transformed:
            rows = self.adapter.find_rows(table, column, value, limit, columns=requested)
            return self._transform(table, rows, only_columns=requested)
        rows = self.read_rows(table)
        if column is not None:
            rows = [row for row in rows if row.get(column) == value]
        rows = rows[:limit]
        return [{key: row.get(key) for key in columns} for row in rows] if columns is not None else rows

    def duplicate_keys(self, table: str, primary_key: str) -> dict[str, Any]:
        if primary_key not in {item.get("column") for item in self.transformations.get(table, [])}:
            return self.adapter.duplicate_keys(table, primary_key)
        from collections import Counter
        counts = Counter(row.get(primary_key) for row in self.read_rows(table) if row.get(primary_key) is not None)
        duplicates = {key: count for key, count in counts.items() if count > 1}
        return {"duplicate_key_count": len(duplicates), "duplicate_row_count": sum(count - 1 for count in duplicates.values()),
                "samples": [{"primary_key": str(key), "occurrences": count} for key, count in list(duplicates.items())[:20]]}

    def update_row(self, table: str, primary_key: str, key_value: Any, changes: dict[str, Any], expected: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.adapter.update_row(table, primary_key, key_value, changes, expected)


def create_source_adapter(source_type: str, config: dict[str, Any]) -> SourceAdapter:
    if source_type == "sqlite":
        if config.get("managed_schema"):
            # Platform-written tables (published document pipelines) kept in PostgreSQL.
            from app.services.managed_tables import managed_table_store
            store = managed_table_store()
            if store is not None:
                return store.adapter(config["managed_schema"], read_only=False)
            if not config.get("path"):
                raise ValueError("This source is stored in PostgreSQL; set SOGAVKG_DATABASE_URL to read it")
        adapter = SQLiteSourceAdapter(Path(config["path"]))
        return TransformingSourceAdapter(adapter, config["transformations"]) if config.get("transformations") else adapter
    if source_type == "postgresql":
        from app.adapters.postgres_source_adapter import PostgreSQLSourceAdapter
        adapter = PostgreSQLSourceAdapter(config)
        return TransformingSourceAdapter(adapter, config["transformations"]) if config.get("transformations") else adapter
    if source_type == "google_sheets":
        from app.adapters.google_sheets_source_adapter import GoogleSheetsSourceAdapter
        adapter = GoogleSheetsSourceAdapter(config)
        return TransformingSourceAdapter(adapter, config["transformations"]) if config.get("transformations") else adapter
    if source_type == "http_json":
        from app.adapters.http_json_source_adapter import HttpJsonSourceAdapter
        adapter = HttpJsonSourceAdapter(config)
        return TransformingSourceAdapter(adapter, config["transformations"]) if config.get("transformations") else adapter
    if source_type == "uploaded_file":
        from app.core.config import PROJECT_IMPORT_ROOT
        from app.services.uploaded_table_adapter import UploadedTableAdapter, upload_directory
        import json

        directory = upload_directory(PROJECT_IMPORT_ROOT, config["project_id"], config["upload_id"])
        metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
        if metadata.get("project_id") != config["project_id"]:
            raise ValueError("Uploaded file does not belong to this project")
        return UploadedTableAdapter.from_upload(directory, metadata["stored_name"], config.get("transformations"),
                                                config.get("table_name") or metadata.get("table_name"))
    if source_type == "prepared_dataset":
        from app.core.config import PROJECT_IMPORT_ROOT
        from app.services.prepared_dataset import prepared_dataset_directory
        import json

        directory = prepared_dataset_directory(PROJECT_IMPORT_ROOT, config["project_id"], config["dataset_id"])
        metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
        if metadata.get("project_id") != config["project_id"] or metadata.get("id") != config["dataset_id"]:
            raise ValueError("Prepared dataset does not belong to this project")
        if metadata.get("storage") == "postgresql":
            from app.services.managed_tables import managed_table_store
            store = managed_table_store()
            if store is not None:
                return store.adapter(metadata["schema"], read_only=True)
            # Back on SQLite after a migration: the original file is kept.
            if not metadata.get("database") or not (directory / metadata["database"]).is_file():
                raise ValueError("This prepared dataset is stored in PostgreSQL; set SOGAVKG_DATABASE_URL to read it")
        return PreparedDatasetAdapter(directory / metadata["database"])
    raise ValueError(f"Unsupported source type: {source_type}")
