"""Small SQLAlchemy Core helpers shared by the relational source adapters."""

from __future__ import annotations

from collections import OrderedDict
import ipaddress
import os
from pathlib import Path
import socket
from threading import Lock
from typing import Any

from sqlalchemy import MetaData, String, Table, cast, create_engine, func, select
from sqlalchemy.engine import Engine, URL


_engine_lock = Lock()
_sqlite_engines: OrderedDict[str, Engine] = OrderedDict()
_postgres_engines: OrderedDict[tuple[str, str, int, str, str, str], Engine] = OrderedDict()
_SQLITE_ENGINE_CACHE_SIZE = 16
_POSTGRES_ENGINE_CACHE_SIZE = 8


def resolve_postgres_host(host: str) -> str:
    """Resolve a PostgreSQL host once and reject unsafe addresses by default.

    Public addresses are accepted. Private, loopback, link-local, and other
    non-global ranges require an explicit deployment CIDR allowlist. The
    returned address is passed as libpq's hostaddr so the connection uses the
    address that was checked rather than resolving the hostname again.
    """
    raw_host = str(host).strip().strip("[]")
    if not raw_host:
        raise ValueError("PostgreSQL host is empty")
    try:
        addresses = [ipaddress.ip_address(raw_host)]
    except ValueError:
        try:
            resolved = socket.getaddrinfo(raw_host, None, type=socket.SOCK_STREAM)
        except OSError as error:
            raise ValueError("PostgreSQL host could not be resolved") from error
        addresses = list(dict.fromkeys(ipaddress.ip_address(item[4][0]) for item in resolved))
    if not addresses:
        raise ValueError("PostgreSQL host did not resolve to an IP address")

    allowed_networks = []
    for value in os.getenv("SOGAVKG_POSTGRES_ALLOWED_CIDRS", "").split(","):
        value = value.strip()
        if value:
            try:
                allowed_networks.append(ipaddress.ip_network(value, strict=False))
            except ValueError as error:
                raise ValueError("SOGAVKG_POSTGRES_ALLOWED_CIDRS contains an invalid CIDR") from error

    for address in addresses:
        comparable = getattr(address, "ipv4_mapped", None) or address
        allowed = any(comparable.version == network.version and comparable in network for network in allowed_networks)
        if not comparable.is_global and not allowed:
            raise ValueError(
                "PostgreSQL host resolves to a private or reserved network; "
                "add only the required network to SOGAVKG_POSTGRES_ALLOWED_CIDRS"
            )
    return str(addresses[0])


def _cached_engine(cache: OrderedDict, key: Any, max_entries: int, factory) -> Engine:
    """Keep a bounded process-local pool registry and close idle pools on eviction."""
    with _engine_lock:
        engine = cache.get(key)
        if engine is not None:
            cache.move_to_end(key)
            return engine
        engine = factory()
        cache[key] = engine
        while len(cache) > max_entries:
            _, evicted = cache.popitem(last=False)
            evicted.dispose()
        return engine


def sqlite_engine(path: str) -> Engine:
    """Reuse a bounded process-local Engine for a SQLite source file."""
    resolved_path = str(Path(path).expanduser().resolve())
    return _cached_engine(
        _sqlite_engines,
        resolved_path,
        _SQLITE_ENGINE_CACHE_SIZE,
        lambda: create_engine(
            URL.create("sqlite", database=resolved_path),
            pool_pre_ping=True,
            pool_size=1,
            max_overflow=0,
            pool_timeout=10,
        ),
    )


def postgres_engine(host: str, port: int, database: str, username: str, password: str) -> Engine:
    """Reuse a bounded Engine per PostgreSQL credential set."""
    hostaddr = resolve_postgres_host(host)
    key = (host, hostaddr, port, database, username, password)

    def create_postgres_engine() -> Engine:
        url = URL.create(
            "postgresql+psycopg",
            username=username,
            password=password,
            host=host,
            port=port,
            database=database,
        )
        return create_engine(
            url,
            pool_pre_ping=True,
            pool_recycle=1800,
            pool_size=1,
            max_overflow=1,
            pool_timeout=10,
            connect_args={"connect_timeout": 10, "hostaddr": hostaddr},
        )

    return _cached_engine(
        _postgres_engines,
        key,
        _POSTGRES_ENGINE_CACHE_SIZE,
        create_postgres_engine,
    )


def _table(engine: Engine, name: str, schema: str | None = None) -> Table:
    return Table(name, MetaData(), schema=schema, autoload_with=engine)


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
    schema: str | None = None,
) -> list[dict[str, Any]]:
    table = _table(engine, table_name, schema)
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


def count_rows(engine: Engine, table_name: str, *, primary_key: str, filters: list[dict[str, Any]] | None = None,
               schema: str | None = None) -> int:
    table = _table(engine, table_name, schema)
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
    schema: str | None = None,
) -> list[dict[str, Any]]:
    """Return exact per-value counts using source-side SQL aggregation."""
    table = _table(engine, table_name, schema)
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
