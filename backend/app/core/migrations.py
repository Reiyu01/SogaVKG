"""Bring the platform metadata database to the latest schema revision."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import BACKEND_ROOT
from app.core.database import get_engine

MIGRATIONS_DIR = BACKEND_ROOT / "migrations"

_upgraded: set[str] = set()
_upgrade_lock = Lock()
# Distinct from the repository's write lock so start-up never waits on it.
_MIGRATION_LOCK_KEY = 0x50_67_56_4D


def alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    return config


@contextmanager
def _sqlite_file_lock(database: str | None):
    if not database or database == ":memory:":
        yield
        return
    try:
        import fcntl
    except ImportError:  # Windows development machines: a single process is assumed.
        yield
        return
    lock_path = Path(database).with_name(Path(database).name + ".migrate.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def upgrade_platform_schema(url: str) -> None:
    """Run pending migrations once per process for ``url``.

    The API, the automation worker and CLI tools may start together, so the
    upgrade holds a database-level lock (PostgreSQL advisory lock, or a lock
    file next to the SQLite database).
    """
    with _upgrade_lock:
        # A SQLite file can be deleted and created again under the same path
        # (tests, local resets), so only PostgreSQL results are remembered.
        if url in _upgraded:
            return
        engine = get_engine(url)
        config = alembic_config()
        if engine.dialect.name == "postgresql":
            with engine.connect() as connection:
                connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": _MIGRATION_LOCK_KEY})
                try:
                    connection.commit()
                    config.attributes["connection"] = connection
                    command.upgrade(config, "head")
                    connection.commit()
                finally:
                    connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": _MIGRATION_LOCK_KEY})
                    connection.commit()
        else:
            with _sqlite_file_lock(make_url(url).database):
                with engine.connect() as connection:
                    config.attributes["connection"] = connection
                    command.upgrade(config, "head")
                    connection.commit()
            return
        _upgraded.add(url)


def forget_upgraded(url: str) -> None:
    """Test hook: make the next repository on ``url`` run migrations again."""
    with _upgrade_lock:
        _upgraded.discard(url)
