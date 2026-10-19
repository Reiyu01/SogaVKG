"""Load declarative, domain-specific Mapping templates from data files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


TEMPLATE_DIR = Path(__file__).resolve().parents[2] / "data" / "mapping_templates"


def list_mapping_templates() -> list[dict[str, Any]]:
    templates = []
    for path in sorted(TEMPLATE_DIR.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if data.get("id") != path.stem:
            raise ValueError(f"Mapping template id must match filename: {path.name}")
        templates.append(data)
    return templates

