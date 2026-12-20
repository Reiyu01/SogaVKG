"""Versioned prompt templates for every model call the platform makes.

Each template is a Markdown file under this package (for example
``query/planner.md``) with a YAML front matter header::

    ---
    id: query.planner
    version: 1
    description: What the prompt is for.
    variables: [today, max_sub_questions]
    ---
    Prompt text with {{ today }} placeholders.

Only ``{{ name }}`` placeholders are substituted, so JSON examples with single
braces stay literal. Every placeholder must be declared in ``variables`` and
every declared variable must be supplied when rendering; a mismatch raises
``PromptTemplateError`` instead of sending a half-filled prompt to a model.

Deployments can replace a bundled template without changing code by pointing
``SOGAVKG_PROMPT_DIR`` at a directory with the same relative layout. An
override must declare the same variables as the bundled template, so a custom
prompt cannot silently drop data the calling code depends on. Templates are
re-read when their file changes, so an override takes effect on the next call.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any

import yaml

logger = logging.getLogger(__name__)

BUNDLED_PROMPT_DIR = Path(__file__).resolve().parent
PROMPT_DIR_ENV = "SOGAVKG_PROMPT_DIR"
_NAME_PATTERN = re.compile(r"^[a-z0-9_]+(?:/[a-z0-9_]+)*$")
_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_FRONT_MATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n(.*)\Z", re.DOTALL)


class PromptTemplateError(RuntimeError):
    """A template is missing, malformed, or rendered with the wrong variables."""


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    id: str
    version: str
    description: str
    variables: tuple[str, ...]
    body: str
    path: Path
    overridden: bool

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.body.encode("utf-8")).hexdigest()[:16]

    def render(self, **values: Any) -> "RenderedPrompt":
        declared = set(self.variables)
        supplied = set(values)
        missing = sorted(declared - supplied)
        unknown = sorted(supplied - declared)
        if missing or unknown:
            raise PromptTemplateError(
                f"Prompt {self.id} expects variables {sorted(declared)}; missing {missing}, unexpected {unknown}"
            )
        text = _PLACEHOLDER.sub(lambda match: str(values[match.group(1)]), self.body)
        return RenderedPrompt(text=text.strip(), template=self)


@dataclass(frozen=True)
class RenderedPrompt:
    text: str
    template: PromptTemplate

    def audit(self) -> dict[str, Any]:
        """Identify which prompt produced a model call without storing its text."""
        return {
            "id": self.template.id,
            "version": self.template.version,
            "fingerprint": self.template.fingerprint,
            "overridden": self.template.overridden,
        }


_cache: dict[Path, tuple[int, PromptTemplate]] = {}
_cache_lock = Lock()


def _override_dir() -> Path | None:
    configured = os.getenv(PROMPT_DIR_ENV, "").strip()
    return Path(configured).expanduser().resolve() if configured else None


def _parse(name: str, path: Path, overridden: bool) -> PromptTemplate:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as error:
        raise PromptTemplateError(f"Prompt template {name} cannot be read from {path}") from error
    match = _FRONT_MATTER.match(raw)
    if not match:
        raise PromptTemplateError(f"Prompt template {path} must start with a YAML front matter block")
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as error:
        raise PromptTemplateError(f"Prompt template {path} has invalid front matter") from error
    if not isinstance(meta, dict) or not meta.get("id") or meta.get("version") in (None, ""):
        raise PromptTemplateError(f"Prompt template {path} must declare id and version")
    variables = meta.get("variables") or []
    if not isinstance(variables, list) or not all(isinstance(item, str) and item for item in variables):
        raise PromptTemplateError(f"Prompt template {path} variables must be a list of names")
    body = match.group(2)
    used = set(_PLACEHOLDER.findall(body))
    undeclared = sorted(used - set(variables))
    unused = sorted(set(variables) - used)
    if undeclared or unused:
        raise PromptTemplateError(
            f"Prompt template {path} placeholders do not match its variables; undeclared {undeclared}, unused {unused}"
        )
    return PromptTemplate(
        name=name, id=str(meta["id"]), version=str(meta["version"]),
        description=str(meta.get("description") or ""), variables=tuple(variables),
        body=body, path=path, overridden=overridden,
    )


def _load_file(name: str, path: Path, overridden: bool) -> PromptTemplate:
    try:
        modified = path.stat().st_mtime_ns
    except OSError as error:
        raise PromptTemplateError(f"Prompt template {name} was not found at {path}") from error
    with _cache_lock:
        cached = _cache.get(path)
        if cached and cached[0] == modified:
            return cached[1]
    template = _parse(name, path, overridden)
    with _cache_lock:
        _cache[path] = (modified, template)
    return template


def load_prompt(name: str) -> PromptTemplate:
    """Load a template by its path relative to the prompt folder, without ``.md``."""
    if not _NAME_PATTERN.match(name):
        raise PromptTemplateError(f"Invalid prompt template name: {name!r}")
    bundled = _load_file(name, BUNDLED_PROMPT_DIR / f"{name}.md", overridden=False)
    override_root = _override_dir()
    if override_root is None:
        return bundled
    override_path = (override_root / f"{name}.md").resolve()
    if override_root not in override_path.parents or not override_path.is_file():
        return bundled
    override = _load_file(name, override_path, overridden=True)
    if set(override.variables) != set(bundled.variables):
        raise PromptTemplateError(
            f"Prompt override {override_path} must declare the same variables as the bundled template: {sorted(bundled.variables)}"
        )
    return override


def render_prompt(name: str, **values: Any) -> RenderedPrompt:
    return load_prompt(name).render(**values)


def list_prompts() -> list[PromptTemplate]:
    """Every bundled template, resolved through any configured override."""
    names = sorted(
        path.relative_to(BUNDLED_PROMPT_DIR).with_suffix("").as_posix()
        for path in BUNDLED_PROMPT_DIR.rglob("*.md")
        if path.name != "README.md"
    )
    return [load_prompt(name) for name in names]


__all__ = [
    "BUNDLED_PROMPT_DIR", "PROMPT_DIR_ENV", "PromptTemplate", "PromptTemplateError",
    "RenderedPrompt", "list_prompts", "load_prompt", "render_prompt",
]
