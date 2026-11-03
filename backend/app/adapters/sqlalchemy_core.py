"""Small SQLAlchemy Core helpers shared by the relational source adapters."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import MetaData, String, Table, cast, create_engine, func, select
from sqlalchemy.engine import Engine, URL


@lru_cache(maxsize=128)
def sqlite_engine(path: str) -> Engine:
    """Reuse a process-local pooled Engine for a SQLite source file."""
    return create_engine(URL.create("sqlite", database=str(Path(path).expanduser().resolve())), pool_pre_ping=True)


@lru_cache(maxsize=128)
def postgres_engine(host: str, port: int, database: str, username: str, password: str) -> Engine:
    """Reuse an Engine per PostgreSQL credential set without parsing secrets from a URL string."""
    url = URL.create(
        "postgresql+psycopg",
        username=username,
        password=password,
        host=host,
        port=port,
        database=database,
    )
    return create_engine(url, pool_pre_ping=True, pool_recycle=1800)


def _table(engine: Engine, name: str) -> Table:
    return Table(name, MetaData(), autoload_with=engine)


def _filter_expression(column: Any, operator: str, value: Any):
    if operator == "=": return column == value
    if operator == "!=": return column != value
    if operator == "IN": return column.in_(value) if isinstance(value, list) and value else column.in_([None])
    if operator == "LIKE":
        needle = str(value).replace("%", "").replace("\\", "\\\\").replace("_", "\\_")
        return func.lower(cast(column, String)).like(f"%{needle.lower()}%", escape="\\")
    if operator == ">": return column > value
    if operator == ">=": return column >= value
    if operator == "<": return column < value
    if operator == "<=": return column <= value
    raise ValueError(f"Unsupported query operator: {operator}")


def query_rows(
    engine: Engine,
    table_name: str,
    *,
    columns: set[str],
    filters: list[dict[str, Any]] | None = None,
    order_by: tuple[str, str] | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    table = _table(engine, table_name)
    requested = set(columns) | {item["column"] for item in (filters or [])}
    if order_by:
        requested.add(order_by[0])
    if not columns or not requested <= set(table.c.keys()) or limit < 1 or offset < 0:
        raise ValueError("Invalid query projection, filter, order, limit, or offset")
    statement = select(*(table.c[name] for name in sorted(columns)))
    if filters:
        statement = statement.where(*(_filter_expression(table.c[item["column"]], item["operator"], item.get("value")) for item in filters))
    if order_by:
        column, direction = order_by
        if direction not in {"ASC", "DESC"}:
            raise ValueError("Order direction must be ASC or DESC")
        expression = table.c[column].asc() if direction == "ASC" else table.c[column].desc()
        statement = statement.order_by(expression)
    statement = statement.limit(limit).offset(offset)
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(statement).mappings()]


def count_rows(engine: Engine, table_name: str, *, primary_key: str, filters: list[dict[str, Any]] | None = None) -> int:
    table = _table(engine, table_name)
    requested = {primary_key} | {item["column"] for item in (filters or [])}
    if not requested <= set(table.c.keys()):
        raise ValueError("Invalid count table or Mapping column")
    statement = select(func.count()).select_from(table).where(table.c[primary_key].is_not(None))
    statement = statement.where(func.trim(cast(table.c[primary_key], String)) != "")
    if filters:
        statement = statement.where(*(_filter_expression(table.c[item["column"]], item["operator"], item.get("value")) for item in filters))
    with engine.connect() as connection:
        return int(connection.execute(statement).scalar_one())


def group_value_counts(
    engine: Engine,
    table_name: str,
    *,
    primary_key: str,
    group_column: str,
    filters: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return exact per-value counts using source-side SQL aggregation."""
    table = _table(engine, table_name)
    requested = {primary_key, group_column} | {item["column"] for item in (filters or [])}
    if not requested <= set(table.c.keys()):
        raise ValueError("Invalid grouped count table or Mapping column")
    statement = select(
        table.c[group_column].label("value"),
        func.count().label("count"),
    ).where(table.c[primary_key].is_not(None))
    statement = statement.where(func.trim(cast(table.c[primary_key], String)) != "")
    if filters:
        statement = statement.where(*(
            _filter_expression(table.c[item["column"]], item["operator"], item.get("value"))
            for item in filters
        ))
    statement = statement.group_by(table.c[group_column]).order_by(func.count().desc())
    with engine.connect() as connection:
        return [{"value": row["value"], "count": int(row["count"])} for row in connection.execute(statement).mappings()]
