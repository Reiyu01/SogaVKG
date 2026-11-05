from pathlib import Path
from datetime import datetime, timezone
from typing import Any

import yaml


class MappingService:
    def __init__(self, mapping_dir: str | Path):
        self.mapping_dir = Path(mapping_dir)
        self.mapping_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

    def list_mappings(self) -> list[dict[str, Any]]:
        result = []

        for file_path in sorted(
            self.mapping_dir.glob("*.yaml")
        ):
            with open(
                file_path,
                "r",
                encoding="utf-8",
            ) as f:
                data = yaml.safe_load(f)

            if data:
                result.append(data)

        return result

    def get_mapping(
        self,
        entity: str,
    ) -> dict[str, Any] | None:

        file_path = self.mapping_dir / f"{entity.lower()}.yaml"

        if not file_path.exists():
            return None

        with open(
            file_path,
            "r",
            encoding="utf-8",
        ) as f:
            return yaml.safe_load(f)

    def save_mapping(
        self,
        mapping: dict[str, Any],
        *,
        assign_created_at: bool = True,
    ) -> Path:

        entity = mapping.get("entity")

        if not entity:
            raise ValueError(
                "mapping.entity is required"
            )

        file_name = f"{entity.lower()}.yaml"
        file_path = self.mapping_dir / file_name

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

        with open(
            file_path,
            "w",
            encoding="utf-8",
        ) as f:
            yaml.safe_dump(
                saved_mapping,
                f,
                allow_unicode=True,
                sort_keys=False,
            )

        return file_path

    def delete_mapping(
        self,
        entity: str,
    ) -> bool:

        file_path = self.mapping_dir / f"{entity.lower()}.yaml"

        if not file_path.exists():
            return False

        file_path.unlink()

        return True

    def replace_all(self, mappings: list[dict[str, Any]]) -> None:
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
        for file_path in self.mapping_dir.glob("*.yaml"):
            file_path.unlink()
        for mapping, assign_created_at in prepared:
            self.save_mapping(mapping, assign_created_at=assign_created_at)
