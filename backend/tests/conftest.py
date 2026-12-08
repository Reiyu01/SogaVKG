"""Run the platform repository against PostgreSQL when requested.

By default every test uses its own temporary SQLite file. When
``SOGAVKG_TEST_DATABASE_URL`` points at a PostgreSQL database, each platform
database path a test opens is mapped to its own fresh schema in that database
instead, so the whole suite exercises PostgreSQL with the same isolation.

    SOGAVKG_TEST_DATABASE_URL=postgresql+psycopg://sogavkg:sogavkg@localhost/sogavkg_test pytest
"""

import hashlib
import os
from pathlib import Path
from urllib.parse import quote

import pytest

from app.core import database

TEST_DATABASE_URL = os.getenv("SOGAVKG_TEST_DATABASE_URL", "").strip()
POSTGRES_MODE = bool(TEST_DATABASE_URL) and database.is_postgres_url(database.normalize_database_url(TEST_DATABASE_URL))

if POSTGRES_MODE:
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import NullPool

    _original_normalize = database.normalize_database_url
    _base_url = _original_normalize(TEST_DATABASE_URL)
    _admin = create_engine(_base_url, poolclass=NullPool)
    _schemas: dict[str, str] = {}

    def _schema_url(target):
        if isinstance(target, Path) or "://" not in str(target):
            key = str(Path(target).expanduser().resolve())
            schema = _schemas.get(key)
            if schema is None:
                schema = "t_" + hashlib.sha256(key.encode()).hexdigest()[:20]
                with _admin.begin() as connection:
                    connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
                    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
                _schemas[key] = schema
            separator = "&" if "?" in _base_url else "?"
            return f"{_base_url}{separator}options={quote('-csearch_path=' + schema)}"
        return _original_normalize(target)

    database.normalize_database_url = _schema_url

    @pytest.fixture(autouse=True)
    def _release_postgres_connections():
        yield
        for url in list(database._engines):
            if database.is_postgres_url(url):
                database.dispose_engine(url)

    def pytest_sessionfinish(session, exitstatus):
        with _admin.connect() as connection:
            managed = [row[0] for row in connection.execute(text(
                "SELECT nspname FROM pg_namespace WHERE nspname LIKE 'pd\\_%' OR nspname LIKE 'doc\\_%'"
            ))]
        for schema in [*_schemas.values(), *managed]:
            with _admin.begin() as connection:
                connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        _admin.dispose()


def pytest_collection_modifyitems(config, items):
    if not POSTGRES_MODE:
        return
    skip = pytest.mark.skip(reason="inspects the SQLite platform file directly")
    for item in items:
        if item.get_closest_marker("sqlite_only"):
            item.add_marker(skip)


def pytest_configure(config):
    config.addinivalue_line("markers", "sqlite_only: test reads the SQLite platform database file directly")
