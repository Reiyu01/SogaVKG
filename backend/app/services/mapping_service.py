from contextlib import contextmanager
from copy import deepcopy
from functools import lru_cache, wraps
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import local
from datetime import datetime, timezone
from typing import Any, NamedTuple
import os

import yaml
from app.semantic.model_revision import definitions_fingerprint


def mapping_manifest(directory: Path) -> tuple:
    files = []
    for path in sorted(directory.glob("*.yaml")):
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        files.append((path, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    return tuple(files)


@lru_cache(maxsize=4096)
def _parsed_mapping(path, inode, size, modified, changed):
    with path.open("r", encoding="utf-8") as source:
        return yaml.load(source, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


def load_mapping_file(revision):
    return deepcopy(_parsed_mapping(*revision))


class MappingCatalogEntry(NamedTuple):
    entity: str
    label: str
    table: str
    source_id: str | None
    primary_key: str | None
    relation_count: int
    revision: tuple


@lru_cache(maxsize=16)
def mapping_catalog(manifest):
    """Index project definitions while retaining file revisions for page details."""
    entries = []
    definitions = []
    for revision in manifest:
        try:
            mapping = _parsed_mapping(*revision)
        except FileNotFoundError:
            continue
        if not mapping:
            continue
        entity = mapping.get("entity")
        if not entity:
            raise ValueError(f"Mapping file '{revision[0]}' does not define 'entity'")
        ingestion = mapping.get("ingestion") or {}
        label = mapping.get("label") or entity
        table = ingestion.get("source_table") or (mapping.get("source") or {}).get("table") or ""
        entries.append(MappingCatalogEntry(
            entity, label, table, ingestion.get("source_id"), ingestion.get("primary_key"),
            len(mapping.get("relations") or {}), revision,
        ))
        definitions.append(mapping)
    return tuple(entries), definitions_fingerprint(definitions)


_mapping_locks = local()


@contextmanager
def mapping_write_lock(directory: Path, *, lock_name: str = ".mapping.lock"):
    """Serialize updates within a directory across threads and processes."""
    path = directory.resolve() / lock_name
    held = getattr(_mapping_locks, "paths", None)
    if held is None:
        held = _mapping_locks.paths = set()
    if path in held:
        yield
        return
    directory.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        held.add(path)
        try:
            yield
        finally:
            held.remove(path)
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _mapping_write(method):
    @wraps(method)
    def locked(self, *args, **kwargs):
        with mapping_write_lock(self.mapping_dir):
            return method(self, *args, **kwargs)
    return locked


def validate_entity_name(entity: Any) -> str:
    """Reject Entity names that cannot be used safely as a mapping file name."""
    if not isinstance(entity, str) or not entity.strip():
        raise ValueError("mapping.entity is required")
    if (
        entity != entity.strip()
        or entity.startswith(".")
        or any(character in entity for character in ("/", "\\"))
        or any(ord(character) < 32 for character in entity)
    ):
        raise ValueError(f"Invalid entity name: {entity!r}")
    return entity


class MappingService:
    def __init__(self, mapping_dir: str | Path):
        self.mapping_dir = Path(mapping_dir)
        self.mapping_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

    def _mapping_path(self, entity: Any) -> Path:
        """Return the YAML file for ``entity``, kept inside this mapping directory.

        Entity names come from API requests and become file names, so a name
        such as ``../../other-project/mappings/x`` must never leave the project.
        """
        validate_entity_name(entity)
        path = self.mapping_dir / f"{entity.lower()}.yaml"
        if path.resolve().parent != self.mapping_dir.resolve():
            raise ValueError(f"Invalid entity name: {entity!r}")
        return path

    def list_mappings(self) -> list[dict[str, Any]]:
        result = []

        for revision in mapping_manifest(self.mapping_dir):
            try:
                data = load_mapping_file(revision)
            except FileNotFoundError:
                continue
            if data:
                result.append(data)

        return result

    def get_mapping(
        self,
        entity: str,
    ) -> dict[str, Any] | None:

        try:
            file_path = self._mapping_path(entity)
        except ValueError:
            return None

        if not file_path.exists():
            return None

        with open(
            file_path,
            "r",
            encoding="utf-8",
        ) as f:
            return yaml.safe_load(f)

    @_mapping_write
    def save_mapping(
        self,
        mapping: dict[str, Any],
        *,
        assign_created_at: bool = True,
        preserve_graph_group: bool = False,
        saved: dict[str, Any] | None = None,
    ) -> Path:

        entity = mapping.get("entity")
        file_path = self._mapping_path(entity)

        # The concept's creation time belongs to its first Mapping record.
        # Updating its label, columns, or relations must never reset that time.
        current = None
        file_existed = file_path.exists()
        if file_existed:
            with open(file_path, "r", encoding="utf-8") as f:
                current = yaml.safe_load(f) or {}
        current_metadata = (current or {}).get("metadata") or {}
        current_created_at = current_metadata.get("created_at") if isinstance(current_metadata, dict) else None
        supplied_metadata = mapping.get("metadata")
        metadata = dict(supplied_metadata) if isinstance(supplied_metadata, dict) else {}
        if preserve_graph_group and isinstance(current_metadata, dict) and "graph_group" in current_metadata:
            metadata.setdefault("graph_group", current_metadata["graph_group"])
        # A graph folder is the person's own layout choice: keep it through
        # Builder saves and rebuilds unless the caller sets it explicitly.
        # ``graph_folder: None`` takes the concept out of its folder.
        if "graph_folder" not in metadata and isinstance(current_metadata, dict) and current_metadata.get("graph_folder"):
            metadata["graph_folder"] = current_metadata["graph_folder"]
        if metadata.get("graph_folder") is None:
            metadata.pop("graph_folder", None)
        if current_created_at:
            metadata["created_at"] = current_created_at
        elif metadata.get("created_at"):
            pass  # Preserve timestamps carried by mapping-version snapshots.
        elif assign_created_at and not file_existed:
            metadata["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        saved_mapping = dict(mapping)
        if saved_mapping.get("description") is None and isinstance(current, dict) and current.get("description"):
            saved_mapping["description"] = current["description"]
        elif saved_mapping.get("description") is not None:
            saved_mapping["description"] = str(saved_mapping["description"]).strip()[:1200]
        if metadata:
            saved_mapping["metadata"] = metadata
        else:
            saved_mapping.pop("metadata", None)

        temporary_path = None
        try:
            with NamedTemporaryFile("w", encoding="utf-8", dir=file_path.parent, delete=False) as output:
                temporary_path = Path(output.name)
                yaml.safe_dump(saved_mapping, output, allow_unicode=True, sort_keys=False)
            temporary_path.replace(file_path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        if saved is not None:
            saved.update(saved_mapping)

        return file_path

    @_mapping_write
    def delete_mapping(
        self,
        entity: str,
    ) -> bool:

        try:
            file_path = self._mapping_path(entity)
        except ValueError:
            return False

        if not file_path.exists():
            return False

        file_path.unlink()

        return True

    @_mapping_write
    def replace_all(self, mappings: list[dict[str, Any]], *, preserve_graph_group: bool = False) -> None:
        """Replace the editable draft with an immutable version's contents."""
        existing = {mapping.get("entity"): mapping for mapping in self.list_mappings()}
        prepared = []
        for mapping in mappings:
            item = dict(mapping)
            entity = item.get("entity")
            if item.get("description") is None and (existing.get(entity) or {}).get("description"):
                item["description"] = existing[entity]["description"]
            supplied_metadata = item.get("metadata")
            metadata = dict(supplied_metadata) if isinstance(supplied_metadata, dict) else {}
            existing_metadata = (existing.get(entity) or {}).get("metadata") or {}
            existing_created_at = existing_metadata.get("created_at") if isinstance(existing_metadata, dict) else None
            if existing_created_at:
                metadata["created_at"] = existing_created_at
            elif metadata.get("created_at"):
                pass
            elif entity not in existing:
                # A new Entity introduced by this batch receives its timestamp.
                pass
            else:
                # Legacy mappings have no reliable historical creation time;
                # do not claim that a batch edit is their creation date.
                metadata.pop("created_at", None)
            if metadata:
                item["metadata"] = metadata
            else:
                item.pop("metadata", None)
            prepared.append((item, entity not in existing or bool(metadata.get("created_at"))))
        # Check every name before writing so a bad one cannot leave a half-replaced draft.
        paths = [self._mapping_path(mapping.get("entity")) for mapping, _ in prepared]
        desired_files = {path.name for path in paths}
        for (mapping, assign_created_at), file_path in zip(prepared, paths):
            if existing.get(mapping["entity"]) != mapping or not file_path.exists():
                self.save_mapping(mapping, assign_created_at=assign_created_at, preserve_graph_group=preserve_graph_group)
        for file_path in self.mapping_dir.glob("*.yaml"):
            if file_path.name not in desired_files:
                file_path.unlink()
