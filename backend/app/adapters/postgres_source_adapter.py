"""PostgreSQL implementation of the Builder source contract."""

import os
import uuid
from typing import Any

from app.adapters.source_adapter import SourceAdapter, quote_identifier, sql_filter_clause


class PostgreSQLSourceAdapter(SourceAdapter):
    supports_updates = True
    source_type = "postgresql"

    def __init__(self, config: dict[str, Any]):
        self.config = config

    def query_rows(self, table: str, *, columns: set[str], filters: list[dict[str, Any]] | None = None,
                   order_by: tuple[str, str] | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        from app.adapters.sqlalchemy_core import postgres_engine, query_rows
        credential_ref = self.config.get("credential_ref")
        password = self.config.get("password") or os.getenv(credential_ref or "")
        if not password:
            raise ValueError("PostgreSQL source has no saved password; enter it in the source settings or configure a credential_ref environment variable")
        engine = postgres_engine(
            str(self.config["host"]), int(self.config.get("port", 5432)), str(self.config["database"]),
            str(self.config["username"]), password,
        )
        return query_rows(engine, table, columns=columns, filters=filters, order_by=order_by, limit=limit, offset=offset)

    def _connection(self):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as error:
            raise RuntimeError("PostgreSQL support requires psycopg; install backend requirements first") from error
        credential_ref = self.config.get("credential_ref")
        password = self.config.get("password") or os.getenv(credential_ref or "")
        if not password:
            raise ValueError("PostgreSQL source has no saved password; enter it in the source settings or configure a credential_ref environment variable")
        from app.adapters.sqlalchemy_core import resolve_postgres_host
        host = str(self.config["host"])
        hostaddr = resolve_postgres_host(host)
        try:
            connect_timeout = max(1, min(int(os.getenv("SOGAVKG_SOURCE_CONNECT_TIMEOUT_SECONDS", "10")), 60))
        except ValueError:
            connect_timeout = 10
        return psycopg.connect(
            host=host,
            hostaddr=hostaddr,
            port=self.config.get("port", 5432),
            dbname=self.config["database"],
            user=self.config["username"],
            password=password,
            row_factory=dict_row,
            connect_timeout=connect_timeout,
            application_name="SogaVKG",
        )

    def inspect_schema(self) -> dict[str, Any]:
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name")
            tables = []
            for row in cursor.fetchall():
                name = row["table_name"]
                cursor.execute("SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position", (name,))
                columns = [{"name": item["column_name"], "type": item["data_type"], "nullable": item["is_nullable"] == "YES", "default": item["column_default"], "primary_key": False} for item in cursor.fetchall()]
                cursor.execute("SELECT kcu.column_name FROM information_schema.table_constraints tc JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = 'public' AND tc.table_name = %s", (name,))
                primary_keys = {item["column_name"] for item in cursor.fetchall()}
                for column in columns: column["primary_key"] = column["name"] in primary_keys
                cursor.execute("""SELECT kcu.column_name, ccu.table_name AS target_table,
                    ccu.column_name AS target_column
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
                    JOIN information_schema.constraint_column_usage ccu
                      ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
                    WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'public' AND tc.table_name = %s
                    ORDER BY kcu.ordinal_position""", (name,))
                foreign_keys = [{"column": item["column_name"], "target_table": item["target_table"], "target_column": item["target_column"]} for item in cursor.fetchall()]
                cursor.execute(f"SELECT * FROM {quote_identifier(name)} LIMIT 5"); samples = cursor.fetchall()
                tables.append({"name": name, "row_count": None, "columns": columns, "foreign_keys": foreign_keys, "sample_rows": samples})
        return {"source_type": self.source_type, "tables": tables}

    def count_table_rows(self, table: str) -> int:
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(f"SELECT COUNT(*) AS count FROM {quote_identifier(table)}")
            return int(cursor.fetchone()["count"])

    def table_columns(self, table: str) -> set[str]:
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = %s",
                (table,),
            )
            return {item["column_name"] for item in cursor.fetchall()}

    def read_rows(self, table: str) -> list[dict[str, Any]]:
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(f"SELECT * FROM {quote_identifier(table)}"); return cursor.fetchall()

    def iter_rows(self, table: str, *, columns: set[str] | None = None, batch_size: int = 1_000):
        if batch_size < 1 or batch_size > 10_000:
            raise ValueError("Row iteration batch size must be between 1 and 10000")
        available = self.table_columns(table)
        selected = columns or available
        if not selected or not selected <= available:
            raise ValueError("Invalid table columns for row iteration")
        projection = ", ".join(quote_identifier(column) for column in sorted(selected))
        cursor_name = f"sogavkg_{uuid.uuid4().hex}"
        with self._connection() as connection, connection.cursor(name=cursor_name) as cursor:
            cursor.itersize = batch_size
            cursor.execute(f"SELECT {projection} FROM {quote_identifier(table)}")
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
            sql += f" WHERE {quote_identifier(key_column)} = ANY(%s)"; params.append(list(keys))
        sql += " LIMIT %s"; params.append(limit)
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(sql, params); return cursor.fetchall()

    def count_rows(self, table: str, *, primary_key: str, filters: list[dict[str, Any]] | None = None, key_column: str | None = None, keys: set[Any] | None = None) -> int:
        if key_column is None and keys is None:
            from app.adapters.sqlalchemy_core import count_rows, postgres_engine
            credential_ref = self.config.get("credential_ref")
            password = self.config.get("password") or os.getenv(credential_ref or "")
            if not password:
                raise ValueError("PostgreSQL source has no saved password; enter it in the source settings or configure a credential_ref environment variable")
            engine = postgres_engine(
                str(self.config["host"]), int(self.config.get("port", 5432)), str(self.config["database"]),
                str(self.config["username"]), password,
            )
            return count_rows(engine, table, primary_key=primary_key, filters=filters)
        available = self.table_columns(table)
        if primary_key not in available or any(item["column"] not in available for item in (filters or [])):
            raise ValueError("Invalid count table or Mapping column")
        if key_column is not None and key_column not in available:
            raise ValueError("Invalid count handoff key column")
        if key_column is not None and keys is not None and not keys:
            return 0
        clauses = [f"{quote_identifier(primary_key)} IS NOT NULL", f"BTRIM(CAST({quote_identifier(primary_key)} AS TEXT)) <> ''"]
        params: list[Any] = []
        if key_column is not None and keys is not None:
            clauses.append(f"{quote_identifier(key_column)} = ANY(%s)"); params.append(list(keys))
        for item in filters or []:
            clause, values = sql_filter_clause(item["column"], item["operator"], item.get("value"), "%s")
            clauses.append(clause); params.extend(values)
        sql = f"SELECT COUNT(*) AS count FROM {quote_identifier(table)} WHERE {' AND '.join(clauses)}"
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(sql, params)
            return int(cursor.fetchone()["count"])

    def group_value_counts(self, table: str, *, primary_key: str, group_column: str, filters: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        from app.adapters.sqlalchemy_core import group_value_counts, postgres_engine
        credential_ref = self.config.get("credential_ref")
        password = self.config.get("password") or os.getenv(credential_ref or "")
        if not password:
            raise ValueError("PostgreSQL source has no saved password; enter it in the source settings or configure a credential_ref environment variable")
        engine = postgres_engine(str(self.config["host"]), int(self.config.get("port", 5432)), str(self.config["database"]), str(self.config["username"]), password)
        return group_value_counts(engine, table, primary_key=primary_key, group_column=group_column, filters=filters)

    def group_count_rows(self, table: str, *, primary_key: str, group_column: str, keys: set[Any], filters: list[dict[str, Any]] | None = None) -> dict[Any, int]:
        available = self.table_columns(table)
        if primary_key not in available or group_column not in available or any(item["column"] not in available for item in (filters or [])):
            raise ValueError("Invalid grouped count table or Mapping column")
        if not keys:
            return {}
        clauses = [f"{quote_identifier(primary_key)} IS NOT NULL", f"BTRIM(CAST({quote_identifier(primary_key)} AS TEXT)) <> ''", f"{quote_identifier(group_column)} = ANY(%s)"]
        params: list[Any] = [list(keys)]
        for item in filters or []:
            clause, values = sql_filter_clause(item["column"], item["operator"], item.get("value"), "%s")
            clauses.append(clause); params.extend(values)
        sql = f"SELECT {quote_identifier(group_column)} AS group_key, COUNT(*) AS row_count FROM {quote_identifier(table)} WHERE {' AND '.join(clauses)} GROUP BY {quote_identifier(group_column)}"
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(sql, params)
            return {row["group_key"]: int(row["row_count"]) for row in cursor.fetchall()}

    def search_rows(self, table: str, columns: set[str], keyword: str, limit: int = 20) -> list[dict[str, Any]]:
        available = self.table_columns(table)
        if not columns or not columns <= available or limit < 1 or limit > 100:
            raise ValueError("Invalid graph search columns or limit")
        terms = " OR ".join(f"CAST({quote_identifier(column)} AS TEXT) ILIKE %s" for column in sorted(columns))
        params = [f"%{keyword}%" for _ in columns]
        params.append(limit)
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(f"SELECT * FROM {quote_identifier(table)} WHERE {terms} LIMIT %s", params)
            return cursor.fetchall()

    def values(self, table: str, column: str) -> set[Any]:
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT DISTINCT {quote_identifier(column)} AS value FROM {quote_identifier(table)} "
                f"WHERE {quote_identifier(column)} IS NOT NULL"
            )
            return {item["value"] for item in cursor.fetchall()}

    def find_rows(self, table: str, column: str | None = None, value: Any = None, limit: int = 300, *, columns: set[str] | None = None) -> list[dict[str, Any]]:
        available = self.table_columns(table)
        selected = columns or available
        if not selected <= available:
            raise ValueError(f"Unknown projected column(s) for {table}: {sorted(selected - available)}")
        sql = f"SELECT {', '.join(quote_identifier(item) for item in sorted(selected))} FROM {quote_identifier(table)}"; params: list[Any] = []
        if column is not None: sql += f" WHERE {quote_identifier(column)} = %s"; params.append(value)
        sql += " LIMIT %s"; params.append(limit)
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(sql, params); return cursor.fetchall()

    def update_row(self, table: str, primary_key: str, key_value: Any, changes: dict[str, Any], expected: dict[str, Any] | None = None) -> dict[str, Any]:
        schema = next((item for item in self.inspect_schema()["tables"] if item["name"] == table), None)
        available = {column["name"] for column in schema["columns"]} if schema else set()
        if primary_key not in available or not changes or not set(changes) <= available:
            raise ValueError("Invalid table, primary key, or update columns")
        primary_type = next(column["type"] for column in schema["columns"] if column["name"] == primary_key)
        if primary_type == "uuid" and isinstance(key_value, str):
            key_value = uuid.UUID(key_value)
        assignments = ", ".join(f"{quote_identifier(column)} = %s" for column in changes)
        where = [f"{quote_identifier(primary_key)} = %s"]
        params: list[Any] = [*changes.values(), key_value]
        for column, value in (expected or {}).items():
            if column not in available or column == primary_key:
                raise ValueError("Invalid optimistic concurrency field")
            where.append(f"{quote_identifier(column)} IS NOT DISTINCT FROM %s")
            params.append(value)
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(f"UPDATE {quote_identifier(table)} SET {assignments} WHERE {' AND '.join(where)} RETURNING *", params)
            row = cursor.fetchone()
            if row is None:
                raise LookupError("Record was not found or changed since it was loaded")
            return row

    def duplicate_keys(self, table: str, primary_key: str) -> dict[str, Any]:
        key, table_name = quote_identifier(primary_key), quote_identifier(table)
        grouped = f"SELECT {key} AS key_value, COUNT(*) AS occurrences FROM {table_name} WHERE {key} IS NOT NULL GROUP BY {key} HAVING COUNT(*) > 1"
        with self._connection() as connection, connection.cursor() as cursor:
            cursor.execute(f"SELECT COUNT(*) AS keys, COALESCE(SUM(occurrences - 1), 0) AS rows FROM ({grouped}) grouped"); counts = cursor.fetchone()
            cursor.execute(f"{grouped} ORDER BY occurrences DESC, key_value LIMIT 20"); samples = [{"primary_key": item["key_value"], "occurrences": item["occurrences"]} for item in cursor.fetchall()]
        return {"duplicate_key_count": counts["keys"], "duplicate_row_count": counts["rows"], "samples": samples}
