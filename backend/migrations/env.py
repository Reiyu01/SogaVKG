"""Alembic environment for the platform metadata database.

The application runs migrations itself on start-up
(``app.core.migrations.upgrade_platform_schema``) and passes its connection in
``config.attributes["connection"]``. From the command line, run
``alembic upgrade head`` inside ``backend/``; the database comes from
``SOGAVKG_DATABASE_URL`` or, when unset, the default SQLite file.
"""

from alembic import context

from app.core.config import PLATFORM_STATE_DATABASE_URL
from app.core.database import get_engine

config = context.config


def run_migrations_offline() -> None:
    context.configure(url=PLATFORM_STATE_DATABASE_URL, literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        context.configure(connection=connection, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    with get_engine(PLATFORM_STATE_DATABASE_URL).connect() as connection:
        context.configure(connection=connection, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
