"""Read cache for immutable project uploads, preserving source row order and types."""

from contextlib import closing
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

from app.services.mapping_service import mapping_write_lock


_TEMPORAL_TYPES = {item.__name__: item for item in (datetime, date, time)}


def _encode_cell(value):
    if isinstance(value, (datetime, date, time)):
        kind = "datetime" if isinstance(value, datetime) else type(value).__name__
        return {"type": kind, "value": value.isoformat()}
    if isinstance(value, timedelta):
        return {"type": "timedelta", "value": [value.days, value.seconds, value.microseconds]}
    if hasattr(value, "item"):
        return value.item()
    raise TypeError(f"Unsupported uploaded cell type: {type(value).__name__}")


def _decode_cell(value):
    kind = value["type"]
    if kind == "timedelta":
        return timedelta(*value["value"])
    return _TEMPORAL_TYPES[kind].fromisoformat(value["value"])


class UploadSnapshot:
    def __init__(self, path: Path, tables: dict):
        self.path = path
        self.tables = tables

    @staticmethod
    def _read_connection(path: Path):
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)

    @classmethod
    def _load(cls, path: Path, signature: str, table_name: str | None):
        if not path.is_file():
            return None
        try:
            with closing(cls._read_connection(path)) as connection:
                stored_signature, definitions = connection.execute(
                    "SELECT signature, definitions FROM upload_info"
                ).fetchone()
            if stored_signature != signature:
                return None
            tables = json.loads(definitions)
            if not isinstance(tables, dict):
                return None
            if table_name is not None:
                if table_name not in tables:
                    return None
                tables = {table_name: tables[table_name]}
            return cls(path, tables)
        except (sqlite3.DatabaseError, ValueError, TypeError):
            return None

    @classmethod
    def open(cls, original: Path, table_name: str | None, build):
        directory = original.parent.parent
        full_path = directory / "upload-rows-v1.sqlite"
        # A legacy workbook can materialize a single sheet without reading its other sheets.
        selected_path = full_path
        if table_name is not None:
            digest = sha256(table_name.encode()).hexdigest()
            selected_path = directory / f"upload-rows-v1-{digest}.sqlite"

        def signature():
            stat = original.stat()
            return f"{stat.st_size}:{stat.st_mtime_ns}"

        def existing(revision):
            return cls._load(full_path, revision, table_name) or (
                cls._load(selected_path, revision, table_name) if selected_path != full_path else None
            )

        if snapshot := existing(signature()):
            return snapshot, "hit"
        with mapping_write_lock(directory, lock_name=".upload-snapshot.lock"):
            revision = signature()
            if snapshot := existing(revision):
                return snapshot, "hit"
            definitions = {}
            with NamedTemporaryFile(dir=directory, prefix=".upload-rows-", delete=False) as handle:
                temporary = Path(handle.name)
            try:
                with closing(sqlite3.connect(temporary)) as connection, connection:
                    connection.execute("CREATE TABLE upload_info (signature TEXT, definitions TEXT)")
                    connection.execute("""CREATE TABLE upload_rows (
                        sheet INTEGER, position INTEGER, payload TEXT, PRIMARY KEY (sheet, position)
                    ) WITHOUT ROWID""")
                    for sheet, (name, columns, headers, row_count, types, rows) in enumerate(build()):
                        definitions[name] = {
                            "id": sheet, "columns": columns, "headers": headers, "row_count": row_count, "types": types,
                        }
                        inserts = ((sheet, position, json.dumps(row, ensure_ascii=False, default=_encode_cell))
                                   for position, row in enumerate(rows))
                        connection.executemany("INSERT INTO upload_rows VALUES (?, ?, ?)", inserts)
                    connection.execute("INSERT INTO upload_info VALUES (?, ?)", (revision, json.dumps(definitions)))
                if signature() != revision:
                    raise ValueError("Uploaded file changed while preparing its query snapshot")
                temporary.replace(selected_path)
            finally:
                temporary.unlink(missing_ok=True)
            return cls(selected_path, definitions), "built"

    def read(self, table: str, *, offset: int = 0, limit: int = -1):
        sheet = self.tables[table]["id"]
        with closing(self._read_connection(self.path)) as connection:
            rows = connection.execute(
                "SELECT payload FROM upload_rows WHERE sheet=? AND position>=? ORDER BY position LIMIT ?",
                (sheet, offset, limit),
            )
            for payload, in rows:
                yield json.loads(payload, object_hook=_decode_cell)
