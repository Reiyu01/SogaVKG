"""Copy the platform metadata database from SQLite to PostgreSQL.

Run from ``backend/`` with the API and the automation worker stopped:

    python scripts/migrate_platform_state_to_postgres.py \
        --sqlite data/platform_state.db \
        --target postgresql+psycopg://sogavkg:***@db:5432/sogavkg

Steps:
 1. Take a consistent snapshot of the SQLite file with the SQLite backup API.
 2. Bring the snapshot and the PostgreSQL database to the latest schema.
 3. Preflight: report rows PostgreSQL would reject (NULL keys, non-integer
    values in integer columns, NUL characters, e-mail addresses that differ
    only by case). Nothing is written when a problem is found.
 4. Copy every table in one transaction; the target must be empty.
 5. Verify row counts and a per-table checksum.
 6. Copy the data tables the platform wrote as SQLite files (prepared
    datasets under SOGAVKG_PROJECT_IMPORT_DIR, published document-pipeline
    records under SOGAVKG_DATA_DIR/document_pipelines) into their own
    PostgreSQL schemas, and point the copied source settings at them. The
    files stay in place; ``metadata.json`` keeps the file name so the dataset
    still opens if you switch back to SQLite.

``--check`` runs steps 1-3 only. ``--data-only`` repeats step 6 alone (it
skips anything already copied), for example after fixing a damaged file. The SQLite file is never modified, so
switching back is a matter of unsetting ``SOGAVKG_DATABASE_URL``.
"""

from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import BigInteger, Integer, MetaData, inspect, text  # noqa: E402

from app.core.config import DATA_DIR, PLATFORM_STATE_DB_PATH, PROJECT_IMPORT_ROOT  # noqa: E402
from app.core.database import get_engine, is_postgres_url, normalize_database_url, redact_url, sqlite_url  # noqa: E402
from app.core.migrations import upgrade_platform_schema  # noqa: E402
import app.semantic  # noqa: E402,F401  (load before the services below: mapping_service and app.semantic import each other)
from app.services.managed_tables import ManagedTableStore, document_pipeline_schema, prepared_dataset_schema  # noqa: E402
from app.services.prepared_dataset import prepared_dataset_directory  # noqa: E402

SKIPPED_TABLES = {"alembic_version"}
BATCH_SIZE = 1000


class MigrationProblem(Exception):
    pass


def snapshot_sqlite(source: Path, directory: Path) -> Path:
    if not source.is_file():
        raise MigrationProblem(f"SQLite file not found: {source}")
    target = directory / "platform_state.snapshot.db"
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as reader, \
            closing(sqlite3.connect(target)) as writer:
        reader.backup(writer)
    return target


def reflect(url: str) -> MetaData:
    metadata = MetaData()
    metadata.reflect(get_engine(url))
    return metadata


def _is_integer_column(column) -> bool:
    return isinstance(column.type, (Integer, BigInteger))


def preflight(snapshot: sqlite3.Connection, target_metadata: MetaData) -> list[str]:
    problems: list[str] = []
    for table in target_metadata.sorted_tables:
        if table.name in SKIPPED_TABLES:
            continue
        quoted = f'"{table.name}"'
        for column in table.columns:
            name = f'"{column.name}"'
            if not column.nullable:
                count = snapshot.execute(f"SELECT COUNT(*) FROM {quoted} WHERE {name} IS NULL").fetchone()[0]
                if count:
                    problems.append(f"{table.name}.{column.name}: {count} row(s) are NULL but the column requires a value")
            if _is_integer_column(column):
                count = snapshot.execute(
                    f"SELECT COUNT(*) FROM {quoted} WHERE {name} IS NOT NULL AND typeof({name}) != 'integer' "
                    f"AND NOT (typeof({name}) IN ('text', 'real') AND CAST(CAST({name} AS INTEGER) AS TEXT) = CAST({name} AS TEXT)) "
                    f"AND NOT (typeof({name}) = 'real' AND {name} = CAST({name} AS INTEGER))"
                ).fetchone()[0]
                if count:
                    problems.append(f"{table.name}.{column.name}: {count} row(s) hold non-integer values")
            else:
                count = snapshot.execute(f"SELECT COUNT(*) FROM {quoted} WHERE instr(CAST({name} AS TEXT), char(0)) > 0").fetchone()[0]
                if count:
                    problems.append(f"{table.name}.{column.name}: {count} row(s) contain NUL characters, which PostgreSQL text cannot store")
    duplicates = snapshot.execute(
        "SELECT LOWER(email), COUNT(*) FROM users GROUP BY LOWER(email) HAVING COUNT(*) > 1"
    ).fetchall()
    for email, count in duplicates:
        problems.append(f"users.email: {count} accounts share the address {email!r} when case is ignored; merge them first")
    return problems


def _convert(value: Any, integer: bool) -> Any:
    if integer and isinstance(value, str):
        return int(value)
    if integer and isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _checksum(rows) -> str:
    digest = hashlib.sha256()
    for row in rows:
        digest.update(json.dumps([None if value is None else str(value) for value in row], ensure_ascii=False).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def _ordered_select(table, quote_char: str = '"') -> str:
    columns = ", ".join(f'{quote_char}{column.name}{quote_char}' for column in table.columns)
    keys = [column.name for column in table.primary_key.columns] or [column.name for column in table.columns]
    order = ", ".join(f'{quote_char}{name}{quote_char}' for name in keys)
    return f'SELECT {columns} FROM {quote_char}{table.name}{quote_char} ORDER BY {order}'


def copy_tables(snapshot: sqlite3.Connection, target_url: str, target_metadata: MetaData) -> dict[str, int]:
    engine = get_engine(target_url)
    copied: dict[str, int] = {}
    with engine.begin() as connection:
        for table in target_metadata.sorted_tables:
            if table.name in SKIPPED_TABLES:
                continue
            existing = connection.execute(text(f'SELECT COUNT(*) FROM "{table.name}"')).scalar_one()
            if existing:
                raise MigrationProblem(f"Target table {table.name} already has {existing} row(s); migrate into an empty database")
        for table in target_metadata.sorted_tables:
            if table.name in SKIPPED_TABLES:
                continue
            integer_flags = [_is_integer_column(column) for column in table.columns]
            cursor = snapshot.execute(_ordered_select(table))
            total = 0
            while True:
                batch = cursor.fetchmany(BATCH_SIZE)
                if not batch:
                    break
                rows = [
                    {column.name: _convert(value, flag) for column, value, flag in zip(table.columns, row, integer_flags)}
                    for row in batch
                ]
                connection.execute(table.insert(), rows)
                total += len(rows)
            copied[table.name] = total
    return copied


def verify(snapshot: sqlite3.Connection, target_url: str, target_metadata: MetaData) -> list[str]:
    mismatches = []
    with get_engine(target_url).connect() as connection:
        for table in target_metadata.sorted_tables:
            if table.name in SKIPPED_TABLES:
                continue
            integer_flags = [_is_integer_column(column) for column in table.columns]
            source_rows = [
                [_convert(value, flag) for value, flag in zip(row, integer_flags)]
                for row in snapshot.execute(_ordered_select(table)).fetchall()
            ]
            # PostgreSQL sorts text by its collation; compare in one stable order.
            source_rows.sort(key=lambda row: json.dumps([None if value is None else str(value) for value in row]))
            target_rows = [list(row) for row in connection.execute(text(_ordered_select(table))).fetchall()]
            target_rows.sort(key=lambda row: json.dumps([None if value is None else str(value) for value in row]))
            if len(source_rows) != len(target_rows):
                mismatches.append(f"{table.name}: {len(source_rows)} row(s) in SQLite, {len(target_rows)} in PostgreSQL")
            elif _checksum(source_rows) != _checksum(target_rows):
                mismatches.append(f"{table.name}: row contents differ")
    return mismatches


def migrate_managed_data(target_url: str, import_root: Path, data_dir: Path) -> tuple[list[str], list[str]]:
    """Copy platform-written SQLite tables into PostgreSQL schemas. Returns (done, problems)."""
    store = ManagedTableStore(target_url)
    done: list[str] = []
    problems: list[str] = []
    with store.database.connect() as connection:
        sources = [dict(row) for row in connection.execute(
            "SELECT id, project_id, source_type, config_json FROM source_profiles WHERE source_type IN ('prepared_dataset', 'sqlite')"
        ).fetchall()]
    pipeline_root = (data_dir / "document_pipelines").resolve()
    for source in sources:
        config = json.loads(source["config_json"])
        try:
            if source["source_type"] == "prepared_dataset":
                directory = prepared_dataset_directory(import_root, config["project_id"], config["dataset_id"])
                metadata_path = directory / "metadata.json"
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                if metadata.get("storage") == "postgresql":
                    continue
                schema = prepared_dataset_schema(config["dataset_id"])
                count = store.copy_sqlite_table(directory / metadata["database"], metadata["table"], schema=schema,
                                                project_id=config["project_id"], kind="prepared_dataset", owner_id=config["dataset_id"])
                metadata.update({"storage": "postgresql", "schema": schema})
                temporary = metadata_path.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(metadata, ensure_ascii=False, default=str), encoding="utf-8")
                os.replace(temporary, metadata_path)
                done.append(f"prepared dataset {config['dataset_id']}: {count} row(s)")
            elif config.get("path") and not config.get("managed_schema"):
                path = Path(config["path"]).resolve()
                if path.parent.parent != pipeline_root or not source["id"].startswith("document-"):
                    continue  # a user's own SQLite source stays a file
                pipeline_id = source["id"].removeprefix("document-")
                schema = document_pipeline_schema(source["project_id"], pipeline_id)
                count = store.copy_sqlite_table(path, "document_records", schema=schema, project_id=source["project_id"],
                                                kind="document_pipeline", owner_id=pipeline_id)
                config.update({"managed_schema": schema, "managed_table": "document_records"})
                with store.database.connect() as connection:
                    connection.execute("UPDATE source_profiles SET config_json=? WHERE id=?", (json.dumps(config), source["id"]))
                done.append(f"document pipeline {pipeline_id}: {count} row(s)")
        except Exception as error:  # report every failure, keep going
            problems.append(f"source {source['id']}: {type(error).__name__}: {error}")
    return done, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sqlite", type=Path, default=PLATFORM_STATE_DB_PATH, help="platform_state.db to copy (default: %(default)s)")
    parser.add_argument("--target", default=os.getenv("SOGAVKG_DATABASE_URL", ""), help="PostgreSQL URL (default: SOGAVKG_DATABASE_URL)")
    parser.add_argument("--check", action="store_true", help="only snapshot, upgrade the snapshot and run the preflight checks")
    parser.add_argument("--data-only", action="store_true", help="only copy prepared datasets and document-pipeline tables")
    parser.add_argument("--import-root", type=Path, default=PROJECT_IMPORT_ROOT, help="project import directory (default: %(default)s)")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="platform data directory (default: %(default)s)")
    args = parser.parse_args(argv)

    if not args.target:
        parser.error("--target or SOGAVKG_DATABASE_URL is required")
    target_url = normalize_database_url(args.target)
    if not is_postgres_url(target_url):
        parser.error("--target must be a PostgreSQL URL")

    def data_step() -> int:
        done, problems = migrate_managed_data(target_url, args.import_root.expanduser(), args.data_dir.expanduser())
        print(f"Copied {len(done)} platform-written data table(s) into PostgreSQL.")
        for line in done:
            print(f"  {line}")
        if problems:
            print("Some data tables were not copied (re-run with --data-only after fixing them):")
            for problem in problems:
                print(f"  - {problem}")
            return 4
        return 0

    try:
        if args.data_only:
            upgrade_platform_schema(target_url)
            return data_step()
        with tempfile.TemporaryDirectory(prefix="sogavkg-migrate-") as directory:
            snapshot_path = snapshot_sqlite(args.sqlite.expanduser(), Path(directory))
            print(f"Snapshot of {args.sqlite} taken.")
            upgrade_platform_schema(sqlite_url(snapshot_path))
            upgrade_platform_schema(target_url)
            target_metadata = reflect(target_url)
            source_tables = set(inspect(get_engine(sqlite_url(snapshot_path))).get_table_names())
            missing = sorted(table.name for table in target_metadata.sorted_tables if table.name not in source_tables)
            if missing:
                raise MigrationProblem("Snapshot is missing tables after upgrade: " + ", ".join(missing))

            with closing(sqlite3.connect(snapshot_path)) as snapshot:
                problems = preflight(snapshot, target_metadata)
                if problems:
                    print("Preflight found problems; nothing was written:")
                    for problem in problems:
                        print(f"  - {problem}")
                    return 2
                print("Preflight passed.")
                if args.check:
                    return 0
                print(f"Copying into {redact_url(target_url)} ...")
                copied = copy_tables(snapshot, target_url, target_metadata)
                mismatches = verify(snapshot, target_url, target_metadata)
            for name, count in copied.items():
                print(f"  {name}: {count}")
            if mismatches:
                print("Verification failed:")
                for mismatch in mismatches:
                    print(f"  - {mismatch}")
                return 3
            print(f"Copied {sum(copied.values())} row(s) across {len(copied)} table(s); counts and checksums match.")
        status = data_step()
        if status == 0:
            print("Next: set SOGAVKG_DATABASE_URL for the API and the automation worker, then start them.")
        return status
    except MigrationProblem as problem:
        print(f"Migration stopped: {problem}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
