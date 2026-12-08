"""Connections to the platform metadata database (SQLite or PostgreSQL).

The platform keeps its own state (accounts, projects, sources, versions,
automation, notifications) in one relational database. SQLite remains the
zero-configuration default; setting ``SOGAVKG_DATABASE_URL`` to a
``postgresql+psycopg://`` URL moves that state to PostgreSQL.

Repository code is written once with ``?`` placeholders. ``PlatformConnection``
adapts each statement to the active driver so the same SQL text runs on both.
"""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
import os
from pathlib import Path
import sqlite3
from threading import Lock
from typing import Any, Iterable, Iterator, Sequence

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.pool import NullPool

try:  # psycopg is a hard dependency, but keep SQLite-only tooling importable.
    import psycopg
    from psycopg import errors as _pg_errors
    from psycopg.pq import TransactionStatus as _PgTransactionStatus
except ImportError:  # pragma: no cover - exercised only without psycopg installed
    psycopg = None
    _pg_errors = None
    _PgTransactionStatus = None


DATABASE_URL_ENV = "SOGAVKG_DATABASE_URL"

# Integrity violations from either driver, for callers that turn a duplicate
# insert into a ``None`` result.
IntegrityError: tuple[type[BaseException], ...] = (sqlite3.IntegrityError,) + (
    (_pg_errors.IntegrityError,) if _pg_errors is not None else ()
)
DatabaseError: tuple[type[BaseException], ...] = (sqlite3.Error,) + (
    (psycopg.Error,) if psycopg is not None else ()
)

# One process-wide key for statements that used SQLite's BEGIN IMMEDIATE to
# serialize a read-check-write sequence. PostgreSQL takes a transaction-scoped
# advisory lock instead, which gives the same "one writer at a time" behaviour
# for those sequences without blocking unrelated reads.
_WRITE_LOCK_KEY = 0x50_67_56_4B  # "SgVK"


def sqlite_url(path: Path | str) -> str:
    return URL.create("sqlite", database=str(Path(path).expanduser())).render_as_string(hide_password=False)


def normalize_database_url(target: Path | str) -> str:
    """Accept a filesystem path (SQLite) or a SQLAlchemy URL and return a URL string."""
    if isinstance(target, Path):
        return sqlite_url(target)
    text = str(target)
    if "://" not in text:
        return sqlite_url(text)
    url = make_url(text)
    if url.drivername in {"postgres", "postgresql", "postgresql+psycopg2"}:
        url = url.set(drivername="postgresql+psycopg")
    return url.render_as_string(hide_password=False)


def platform_database_url(default_sqlite_path: Path) -> str:
    """The configured platform database, or the SQLite file at ``default_sqlite_path``."""
    configured = os.getenv(DATABASE_URL_ENV, "").strip()
    return normalize_database_url(configured) if configured else sqlite_url(default_sqlite_path)


def is_postgres_url(url: str) -> bool:
    return make_url(url).get_backend_name() == "postgresql"


def redact_url(url: str) -> str:
    return make_url(url).render_as_string(hide_password=True)


_engine_lock = Lock()
_engines: dict[str, Engine] = {}
_active_platform_url: str | None = None


def set_active_platform_url(url: str) -> None:
    """Remember the platform database opened by this process.

    Platform-managed data tables (see ``app.services.managed_tables``) live in
    the same PostgreSQL database; source adapters find it through here.
    """
    global _active_platform_url
    _active_platform_url = url


def active_platform_url() -> str | None:
    return _active_platform_url


def get_engine(url: str) -> Engine:
    """Return one shared engine (and connection pool) per database URL."""
    with _engine_lock:
        engine = _engines.get(url)
        if engine is None:
            if is_postgres_url(url):
                engine = create_engine(
                    url,
                    pool_pre_ping=True,
                    pool_size=int(os.getenv("SOGAVKG_DATABASE_POOL_SIZE", "5")),
                    max_overflow=int(os.getenv("SOGAVKG_DATABASE_MAX_OVERFLOW", "10")),
                    connect_args={"connect_timeout": int(os.getenv("SOGAVKG_DATABASE_CONNECT_TIMEOUT_SECONDS", "10"))},
                )
            else:
                database = make_url(url).database
                if database and database != ":memory:":
                    Path(database).parent.mkdir(parents=True, exist_ok=True)
                # A fresh connection per unit of work matches the original
                # sqlite3.connect() usage and keeps files closable on Windows.
                engine = create_engine(url, poolclass=NullPool)
            _engines[url] = engine
        return engine


def dispose_engine(url: str) -> None:
    with _engine_lock:
        engine = _engines.pop(url, None)
    if engine is not None:
        engine.dispose()


class Row(tuple):
    """A tuple that also supports ``row["column"]`` and ``dict(row)``, like sqlite3.Row."""

    __slots__ = ()
    _columns: tuple[str, ...] = ()

    def keys(self) -> list[str]:
        return list(self._columns)

    def __getitem__(self, key):  # type: ignore[override]
        if isinstance(key, str):
            try:
                return tuple.__getitem__(self, self._columns.index(key))
            except ValueError:
                raise IndexError(f"No column named {key!r}") from None
        return tuple.__getitem__(self, key)


def _pg_row_factory(cursor):
    description = cursor.description
    if description is None:
        return tuple
    row_type = type("Row", (Row,), {"__slots__": (), "_columns": tuple(column.name for column in description)})
    return lambda values: row_type(values)


@lru_cache(maxsize=4096)
def to_postgres_sql(sql: str) -> str:
    """Rewrite SQLite-flavoured SQL for psycopg.

    * ``?`` placeholders become ``%s`` (outside string literals and quoted identifiers);
    * literal ``%`` is doubled, because psycopg parses the whole statement for placeholders;
    * ``LIKE`` becomes ``ILIKE`` because SQLite's LIKE ignores ASCII case and callers rely on it.
    """
    out: list[str] = []
    index, length = 0, len(sql)
    quote: str | None = None
    while index < length:
        char = sql[index]
        if quote:
            if char == "%":
                out.append("%%")
            else:
                out.append(char)
                if char == quote:
                    if index + 1 < length and sql[index + 1] == quote:
                        out.append(quote)
                        index += 1
                    else:
                        quote = None
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            out.append(char)
        elif char == "?":
            out.append("%s")
        elif char == "%":
            out.append("%%")
        elif (
            char in "Ll"
            and sql[index:index + 4].upper() == "LIKE"
            and (index == 0 or not (sql[index - 1].isalnum() or sql[index - 1] == "_"))
            and (index + 4 >= length or not (sql[index + 4].isalnum() or sql[index + 4] == "_"))
        ):
            out.append("ILIKE")
            index += 4
            continue
        else:
            out.append(char)
        index += 1
    return "".join(out)


def _pg_param(value: Any) -> Any:
    # SQLite compares values by column affinity: an integer parameter matches a
    # TEXT column holding the same digits, and a flag written as True lands in
    # an INTEGER column as 1. PostgreSQL refuses ``text = bigint`` and has no
    # implicit boolean -> integer cast. Numbers are therefore sent as untyped
    # literals so the server reads them as the type of the column they meet.
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    return value


def _pg_params(params: Sequence[Any] | None) -> list[Any]:
    return [_pg_param(value) for value in (params or ())]


class PlatformConnection:
    """One unit of work on the platform database with sqlite3-compatible methods."""

    def __init__(self, raw_connection, dialect: str):
        self._raw = raw_connection
        self._driver = raw_connection.driver_connection
        self.dialect = dialect
        if dialect == "sqlite":
            self._driver.row_factory = sqlite3.Row

    @property
    def is_postgres(self) -> bool:
        return self.dialect == "postgresql"

    def execute(self, sql: str, params: Sequence[Any] | None = ()):
        if self.is_postgres:
            cursor = self._driver.cursor(row_factory=_pg_row_factory)
            cursor.execute(to_postgres_sql(sql), _pg_params(params))
            return cursor
        return self._driver.execute(sql, tuple(params or ()))

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]):
        if self.is_postgres:
            cursor = self._driver.cursor(row_factory=_pg_row_factory)
            cursor.executemany(to_postgres_sql(sql), [_pg_params(row) for row in rows])
            return cursor
        return self._driver.executemany(sql, [tuple(row) for row in rows])

    def begin_write(self) -> None:
        """Start a serialized read-check-write section (SQLite ``BEGIN IMMEDIATE``)."""
        if self.is_postgres:
            self.execute("SELECT pg_advisory_xact_lock(?)", (_WRITE_LOCK_KEY,))
        else:
            self._driver.execute("BEGIN IMMEDIATE")

    def tables_with_column(self, column: str) -> list[str]:
        if self.is_postgres:
            rows = self.execute(
                "SELECT table_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND column_name = ? ORDER BY table_name",
                (column,),
            ).fetchall()
            return [row[0] for row in rows]
        tables = [row[0] for row in self._driver.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'"
        ).fetchall()]
        return [
            table for table in tables
            if column in {row[1] for row in self._driver.execute(f'PRAGMA table_info("{table}")').fetchall()}
        ]

    def commit(self) -> None:
        if self.is_postgres and self._driver.info.transaction_status == _PgTransactionStatus.INERROR:
            # A statement failed and the caller handled it (e.g. a duplicate
            # insert reported as None). PostgreSQL refuses further work in the
            # transaction, so end it the only way it can end.
            self._driver.rollback()
            return
        self._driver.commit()

    def rollback(self) -> None:
        self._driver.rollback()

    def close(self) -> None:
        self._raw.close()


class PlatformDatabase:
    def __init__(self, target: Path | str):
        self.url = normalize_database_url(target)
        self.engine = get_engine(self.url)
        self.dialect = self.engine.dialect.name

    @property
    def is_postgres(self) -> bool:
        return self.dialect == "postgresql"

    @contextmanager
    def connect(self) -> Iterator[PlatformConnection]:
        connection = PlatformConnection(self.engine.raw_connection(), self.dialect)
        try:
            yield connection
        except BaseException:
            connection.rollback()
            raise
        else:
            connection.commit()
        finally:
            connection.close()
