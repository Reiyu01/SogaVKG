"""Repair blank or duplicate header cells in an uploaded CSV/TSV/XLSX before parsing.

Auto-build callers can opt in so that imperfect spreadsheets still publish:

* a blank header over a column with no data is dropped (usually formatting residue);
* a blank header over a column with data becomes ``欄位_<position>``;
* a repeated header (compared after trimming, case-insensitively) becomes ``<name>_2``, ``<name>_3`` ...

The repair rewrites only the stored copy of the upload. Callers keep the original bytes.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Any, Iterable

from openpyxl import load_workbook

from app.services.uploaded_table_adapter import UploadedTableAdapter

BLANK_HEADER_PREFIX = "欄位"


def _header_key(value: str) -> str:
    return value.strip().casefold()


def has_header_issues(headers: list[str]) -> bool:
    keys = [_header_key(value) for value in headers if value.strip()]
    return any(not value.strip() for value in headers) or len(keys) != len(set(keys))


def plan_header_repair(headers: list[str], has_data: list[bool]) -> tuple[list[int], list[str], list[dict[str, Any]]]:
    """Return kept 0-based column indexes, their final names and a change log.

    ``has_data[i]`` tells whether column ``i`` holds any non-empty value below the header.
    Positions in the change log are 1-based, as a spreadsheet user would count them.
    """
    used: set[str] = set()
    for value in headers:
        if value.strip() and _header_key(value) not in used:
            used.add(_header_key(value))

    def unique(base: str) -> str:
        name, suffix = base, 2
        while name.casefold() in used:
            name = f"{base}_{suffix}"
            suffix += 1
        used.add(name.casefold())
        return name

    seen: set[str] = set()
    kept: list[int] = []
    names: list[str] = []
    changes: list[dict[str, Any]] = []
    for index, value in enumerate(headers):
        position = index + 1
        if not value.strip():
            if not (index < len(has_data) and has_data[index]):
                changes.append({"position": position, "original": value, "action": "dropped_empty_column"})
                continue
            name = unique(f"{BLANK_HEADER_PREFIX}_{position}")
            changes.append({"position": position, "original": value, "action": "named_blank_header", "name": name})
        elif _header_key(value) in seen:
            base, suffix = value.strip(), 2
            while f"{base}_{suffix}".casefold() in used:
                suffix += 1
            name = unique(f"{base}_{suffix}")
            changes.append({"position": position, "original": value, "action": "renamed_duplicate_header", "name": name})
        else:
            name = value
            seen.add(_header_key(value))
        kept.append(index)
        names.append(name)
    return kept, names, changes


def _non_empty(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def _data_flags(rows: Iterable[Iterable[Any]], width: int) -> list[bool]:
    flags = [False] * width
    for row in rows:
        for index, value in enumerate(row):
            if index < width and not flags[index] and _non_empty(value):
                flags[index] = True
    return flags


def _repair_delimited(path: Path, suffix: str) -> list[dict[str, Any]]:
    encoding, sample = UploadedTableAdapter._detect_encoding(path)
    delimiter = "\t" if suffix == ".tsv" else UploadedTableAdapter._detect_delimiter(sample)
    with path.open("r", encoding=encoding, newline="") as handle:
        rows = [row for row in csv.reader(handle, delimiter=delimiter)
                if row and not (len(row) == 1 and not str(row[0]).strip())]
    if not rows:
        return []
    headers = [str(value or "") for value in rows[0]]
    if not has_header_issues(headers):
        return []
    body = rows[1:]
    width = max([len(headers), *(len(row) for row in body)])
    if width > len(headers):
        # Rows wider than the header cannot be repaired safely; let the parser report them.
        return []
    kept, names, changes = plan_header_repair(headers, _data_flags(body, width))
    if not kept:
        return []
    temporary = path.with_name(path.name + ".repair")
    with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=delimiter)
        writer.writerow(names)
        for row in body:
            writer.writerow([row[index] if index < len(row) else "" for index in kept])
    os.replace(temporary, path)
    return [{"table": path.stem, "changes": changes}]


def _xlsx_sheets_with_issues(path: Path) -> list[str]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        names = []
        for worksheet in workbook.worksheets:
            raw = next(worksheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
            if has_header_issues([str(item or "") for item in raw]):
                names.append(worksheet.title)
        return names
    finally:
        workbook.close()


def _repair_xlsx(path: Path) -> list[dict[str, Any]]:
    sheets = _xlsx_sheets_with_issues(path)
    if not sheets:
        return []
    workbook = load_workbook(path, data_only=True)
    repaired = []
    try:
        for title in sheets:
            worksheet = workbook[title]
            raw = next(worksheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
            headers = [str(item or "") for item in raw]
            flags = _data_flags(worksheet.iter_rows(min_row=2, values_only=True), len(headers))
            kept, names, changes = plan_header_repair(headers, flags)
            if not kept:
                continue
            for index, name in zip(kept, names):
                worksheet.cell(row=1, column=index + 1).value = name
            for index in sorted(set(range(len(headers))) - set(kept), reverse=True):
                worksheet.delete_cols(index + 1)
            repaired.append({"table": title, "changes": changes})
        if repaired:
            temporary = path.with_name(path.name + ".repair")
            workbook.save(temporary)
            os.replace(temporary, path)
    finally:
        workbook.close()
    return repaired


def repair_upload_headers(path: Path) -> list[dict[str, Any]]:
    """Rewrite ``path`` in place when its header row has blank or duplicate names.

    Returns one entry per repaired table. CSV/TSV entries use the file stem as table name;
    callers that name the table differently should replace it.
    """
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv"}:
        return _repair_delimited(path, suffix)
    if suffix == ".xlsx":
        return _repair_xlsx(path)
    return []
