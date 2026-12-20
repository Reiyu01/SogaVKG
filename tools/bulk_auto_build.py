#!/usr/bin/env python3
"""Build SogaVKG mappings in batches from an XLSX/CSV inventory.

The inventory contains one row per worksheet. Secrets are read from environment
variables and are never written into the run checkpoint.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


API_PATH = "/api/v1/projects/{project_id}/auto-build"
MAX_TABLES_PER_REQUEST = 20
MAX_SOURCES_PER_REQUEST = 20
RETRYABLE_HTTP = {429, 502, 503, 504}
ALIASES = {
    "project_id": {"project_id", "專案id", "專案 ID", "project id"},
    "topic": {"topic", "主題", "分類", "批次"},
    "source_name": {"source_name", "來源名稱", "試算表名稱", "名稱"},
    "spreadsheet_id": {"spreadsheet_id", "試算表id", "試算表 ID", "試算表網址", "試算表連結", "sheet id", "google sheet id"},
    "worksheet_name": {"worksheet_name", "工作表名稱", "分頁名稱", "工作表", "sheet name"},
    "credential_file": {"credential_file", "憑證檔案", "憑證json", "服務帳戶json", "service account json"},
    "source_id": {"source_id", "來源設定id", "來源設定 ID", "既有來源id"},
    "enabled": {"enabled", "啟用", "納入", "處理"},
    "include_samples": {"include_samples", "傳送樣本", "提供樣本"},
}


def _normal_header(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()


def _canonical_headers(headers: list[Any]) -> dict[str, int]:
    aliases = {_normal_header(alias): key for key, values in ALIASES.items() for alias in values}
    result: dict[str, int] = {}
    for index, header in enumerate(headers):
        canonical = aliases.get(_normal_header(header))
        if canonical and canonical not in result:
            result[canonical] = index
    return result


def _extract_spreadsheet_id(value: str) -> str:
    match = re.search(r"/spreadsheets/d/([^/?#]+)", value)
    return match.group(1) if match else value.strip()


def read_inventory(path: Path) -> list[dict[str, str]]:
    suffix = path.suffix.casefold()
    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
    elif suffix in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook
        except ImportError as error:
            raise RuntimeError("讀取 Excel 需要 openpyxl。請在執行腳本的 Python 環境安裝 openpyxl。") from error
        workbook = load_workbook(path, read_only=True, data_only=True)
        sheet_name = os.getenv("SOGAVKG_INVENTORY_WORKSHEET", "").strip()
        default_sheet = next((name for name in ("清單", "Manifest", "manifest") if name in workbook.sheetnames), None)
        selected_sheet = sheet_name if sheet_name in workbook.sheetnames else default_sheet
        sheet = workbook[selected_sheet] if selected_sheet else workbook.active
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        workbook.close()
    else:
        raise RuntimeError("清單格式需為 .xlsx、.xlsm 或 .csv。")

    if len(rows) < 2:
        raise RuntimeError("清單需要標題列和至少一筆資料。")
    columns = _canonical_headers(rows[0])
    project_override = os.getenv("SOGAVKG_PROJECT_ID", "").strip()
    required = {"spreadsheet_id"} | (set() if project_override else {"project_id"})
    missing = sorted(required - columns.keys())
    if missing:
        raise RuntimeError("缺少必要欄位：" + ", ".join(missing) + "。請參考 tools/auto_build_manifest_template.csv。")

    result: list[dict[str, str]] = []
    for line_number, values in enumerate(rows[1:], start=2):
        if not values or not any(str(value or "").strip() for value in values):
            continue

        def cell(field: str, default: str = "") -> str:
            index = columns.get(field)
            if index is None or index >= len(values):
                return default
            return str(values[index] if values[index] is not None else "").strip()

        enabled = cell("enabled", "yes").casefold()
        if enabled in {"0", "no", "false", "n", "否", "停用", "跳過"}:
            continue
        row = {
            "project_id": project_override or cell("project_id"),
            "topic": cell("topic", "未分類") or "未分類",
            "source_name": cell("source_name"),
            "spreadsheet_id": _extract_spreadsheet_id(cell("spreadsheet_id")),
            "worksheet_name": cell("worksheet_name"),
            "credential_file": cell("credential_file"),
            "source_id": cell("source_id"),
            "include_samples": cell("include_samples").casefold() in {"1", "yes", "true", "y", "是"},
            "line": str(line_number),
        }
        if not row["project_id"] or not row["spreadsheet_id"]:
            raise RuntimeError(f"第 {line_number} 列缺少 project_id 或 spreadsheet_id。")
        result.append(row)

    if not result:
        raise RuntimeError("清單中沒有啟用的資料列。")
    return result


def load_dotenv_files() -> None:
    candidates = [Path.cwd() / "tools" / ".env", Path.cwd() / ".env", Path.cwd() / "backend" / ".env"]
    for dotenv_path in candidates:
        if not dotenv_path.is_file():
            continue
        try:
            lines = dotenv_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("export "):
                stripped = stripped[7:].lstrip()
            if "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            key, value = key.strip(), value.strip()
            if not key or key in os.environ:
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            os.environ[key] = value


def state_base() -> Path:
    """Folder next to the scripts that keeps run records, scan lists and reports."""
    return Path(__file__).resolve().parent / "auto_build_state"


def legacy_state_base() -> Path:
    base = Path(os.getenv("XDG_STATE_HOME", str(Path.home() / ".local" / "state")))
    return base / "sogavkg-auto-build"


def adopt_legacy_state() -> None:
    """Copy records from the old per-user folder once, so earlier runs can still be resumed."""
    target, legacy = state_base(), legacy_state_base()
    if target.exists() or not legacy.is_dir() or legacy.resolve() == target:
        return
    shutil.copytree(legacy, target, ignore=shutil.ignore_patterns("*.lock", "*.tmp"))
    print(f"已把舊的執行紀錄從 {legacy} 複製到 {target}；舊資料夾保留未刪，確認無誤後可自行刪除。")


def state_root() -> Path:
    return state_base() / "runs"


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(temporary, 0o600)
    except OSError:
        pass
    temporary.replace(path)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass


def api_key_for(project_id: str) -> str:
    raw_map = os.getenv("SOGAVKG_API_KEYS_JSON", "").strip()
    if raw_map:
        try:
            values = json.loads(raw_map)
        except json.JSONDecodeError as error:
            raise RuntimeError("SOGAVKG_API_KEYS_JSON 不是有效 JSON。") from error
        key = str(values.get(project_id, "")).strip()
        if key:
            return key
        raise RuntimeError(f"SOGAVKG_API_KEYS_JSON 中沒有專案 {project_id} 的 API Key。")
    key = os.getenv("SOGAVKG_API_KEY", "").strip()
    if key:
        return key
    raise RuntimeError(f"找不到專案 {project_id} 的 API Key。請設定 SOGAVKG_API_KEY（單一專案）或 SOGAVKG_API_KEYS_JSON（多專案）。")


def api_base_url() -> str:
    value = (os.getenv("SOGAVKG_BASE_URL") or os.getenv("SOGAVKG_API_BASE_URL") or "").strip().rstrip("/")
    if not value:
        raise RuntimeError("請先設定 SOGAVKG_BASE_URL，例如 https://vkg.example.edu。")
    return value


def request_auto_build(project_id: str, api_key: str, body: dict[str, Any], timeout: int) -> tuple[int, dict[str, Any]]:
    url = api_base_url() + API_PATH.format(project_id=project_id)
    request = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
                status = response.status
            return status, json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as error:
            raw = error.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"detail": raw[:2000]}
            if error.code in RETRYABLE_HTTP and attempt < 4:
                delay = min(60, 2 ** attempt * 3)
                print(f"  服務暫時回應 HTTP {error.code}，{delay} 秒後重試（第 {attempt + 2}/5 次）")
                time.sleep(delay)
                continue
            return error.code, payload
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            if attempt < 4:
                delay = min(60, 2 ** attempt * 3)
                print(f"  連線暫時失敗，{delay} 秒後重試（第 {attempt + 2}/5 次）：{error}")
                time.sleep(delay)
                continue
            return 0, {"detail": str(error)}
    return 0, {"detail": "重試次數已用完。"}


def source_key(row: dict[str, str]) -> str:
    if row["source_id"]:
        return "saved:" + row["source_id"]
    return "sheet:" + row["spreadsheet_id"]


def _credential_candidates(credentials_dir: Path, requested_file: str = "") -> list[Path]:
    if requested_file:
        filename = Path(requested_file)
        if filename.name != requested_file or filename.suffix.casefold() != ".json":
            raise RuntimeError("credential_file 請填憑證資料夾內的 JSON 檔名，不可填資料夾路徑。")
        path = credentials_dir / filename
        if not path.is_file():
            raise RuntimeError(f"找不到 Google 憑證檔：{path}")
        return [path]
    candidates = sorted(credentials_dir.glob("*.json")) if credentials_dir.is_dir() else []
    if not candidates:
        raise RuntimeError(f"憑證資料夾 {credentials_dir} 中找不到 JSON 檔。請將 Google Service Account JSON 放入該資料夾。")
    return candidates


def discover_spreadsheet(spreadsheet_id: str, credentials_dir: Path, requested_file: str = "") -> tuple[str, list[str], str]:
    try:
        import gspread
        from google.oauth2.service_account import Credentials
    except ImportError as error:
        raise RuntimeError("自動讀取 Google 分頁需要 gspread 與 google-auth。請在執行腳本的 Python 環境安裝這兩個套件。") from error
    candidates = _credential_candidates(credentials_dir, requested_file)
    errors: list[str] = []
    for path in candidates:
        try:
            credentials = Credentials.from_service_account_file(
                str(path), scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"]
            )
            client = gspread.authorize(credentials)
            spreadsheet = client.open_by_key(spreadsheet_id)
            names = [worksheet.title for worksheet in spreadsheet.worksheets()]
            if not names:
                raise RuntimeError("試算表沒有可讀取的工作表。")
            return spreadsheet.title, names, path.name
        except Exception as error:
            # Do not print credential content or auth headers; only the file
            # name and provider's short error are shown to help select a key.
            errors.append(f"{path.name}: {str(error)[:240]}")
    raise RuntimeError(
        f"無法讀取試算表 {spreadsheet_id} 的分頁。請確認 Service Account 有該試算表的檢視權限。嘗試結果："
        + "；".join(errors)
    )


def expand_groups_with_tabs(groups: list[dict[str, Any]], credentials_dir: Path) -> None:
    for group in groups:
        if group.get("source_id") and group["tables"] and "" not in group["tables"]:
            continue
        title, all_tabs, credential_filename = discover_spreadsheet(
            group["spreadsheet_id"], credentials_dir, group.get("credential_file", "")
        )
        group["name"] = group.get("name") or title
        group["credential_file"] = credential_filename
        requested = list(group["tables"])
        if not requested or "" in requested:
            # A blank worksheet_name means all tabs in that spreadsheet.
            requested = all_tabs
        missing = [name for name in requested if name not in all_tabs]
        if missing:
            raise RuntimeError(f"試算表「{group['name']}」找不到工作表：{', '.join(missing)}。目前分頁：{', '.join(all_tabs)}")
        group["tables"] = list(dict.fromkeys(requested))


def build_source_groups(rows: list[dict[str, str]], state: dict[str, Any], project_id: str) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row["project_id"] != project_id:
            continue
        key = source_key(row)
        group = groups.get(key)
        if group is None:
            existing_id = row["source_id"] or state.get("source_ids", {}).get(f"{project_id}:{key}")
            group = {
                "key": key,
                "ref": "sheet-" + re.sub(r"[^A-Za-z0-9_-]", "-", row["spreadsheet_id"])[-60:] if not row["source_id"] else "source-" + row["source_id"][:48],
                "name": row["source_name"] or "",
                "spreadsheet_id": row["spreadsheet_id"],
                "source_id": existing_id,
                "credential_file": row["credential_file"],
                "tables": [],
                "sample": False,
            }
            groups[key] = group
        elif not group["name"] and row["source_name"]:
            group["name"] = row["source_name"]
        elif row["source_name"] and group["name"] != row["source_name"]:
            print(f"  注意：同一份試算表 {row['spreadsheet_id']} 的名稱不一致，採用「{group['name']}」。")
        if row["credential_file"]:
            if group["credential_file"] and group["credential_file"] != row["credential_file"]:
                raise RuntimeError(f"同一份試算表 {row['spreadsheet_id']} 指定了不同的憑證 JSON 檔。")
            group["credential_file"] = row["credential_file"]
        if row["source_id"] and group["source_id"] and group["source_id"] != row["source_id"]:
            raise RuntimeError(f"同一試算表 {row['spreadsheet_id']} 指定了不同的 source_id。")
        if row["worksheet_name"] not in group["tables"]:
            group["tables"].append(row["worksheet_name"])
        group["sample"] = group["sample"] or row["include_samples"]
    return list(groups.values())


def make_batches(groups: list[dict[str, Any]], batch_size: int) -> list[list[dict[str, Any]]]:
    batches: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    table_count = 0
    for group in groups:
        for start in range(0, len(group["tables"]), batch_size):
            chunk = dict(group)
            chunk["tables"] = group["tables"][start : start + batch_size]
            if current and (table_count + len(chunk["tables"]) > batch_size or len(current) >= MAX_SOURCES_PER_REQUEST):
                batches.append(current)
                current, table_count = [], 0
            current.append(chunk)
            table_count += len(chunk["tables"])
    if current:
        batches.append(current)
    return batches


def api_source(group: dict[str, Any], credentials_dir: Path) -> dict[str, Any]:
    item: dict[str, Any] = {"ref": group["ref"], "tables": group["tables"]}
    if group.get("source_id"):
        item["source_id"] = group["source_id"]
    else:
        credential_path = _credential_candidates(credentials_dir, group.get("credential_file", ""))[0]
        try:
            credential_info = json.loads(credential_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"Google 憑證檔「{credential_path.name}」無法讀取或不是有效 JSON。") from error
        if not isinstance(credential_info, dict) or credential_info.get("type") != "service_account":
            raise RuntimeError(f"Google 憑證檔「{credential_path.name}」不是 Service Account JSON。")
        item.update({
            "name": group["name"],
            "source_type": "google_sheets",
            "config": {"spreadsheet_id": group["spreadsheet_id"], "service_account_json": json.dumps(credential_info, ensure_ascii=False)},
        })
    return item


def record_sources(state: dict[str, Any], project_id: str, payload: dict[str, Any]) -> None:
    for source in payload.get("sources", []) if isinstance(payload.get("sources"), list) else []:
        ref, source_id = source.get("ref"), source.get("source_id")
        if ref and source_id:
            state.setdefault("source_ids", {})[f"{project_id}:sheet:{ref.removeprefix('sheet-')}"] = source_id
            # Preserve the exact ref -> ID mapping for resume in this run.
            state.setdefault("source_ids_by_ref", {})[f"{project_id}:{ref}"] = source_id


def attach_saved_source_ids(batch: list[dict[str, Any]], state: dict[str, Any], project_id: str) -> None:
    for group in batch:
        if group.get("source_id"):
            continue
        exact = state.get("source_ids_by_ref", {}).get(f"{project_id}:{group['ref']}")
        fallback = state.get("source_ids", {}).get(f"{project_id}:{group['key']}")
        if exact or fallback:
            group["source_id"] = exact or fallback


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def describe_blockers(payload: dict[str, Any]) -> None:
    status = payload.get("status")
    if status == "changes_required":
        print("\n需要先修改來源資料，Mapping 尚未發布：")
        for change in _as_list(payload.get("required_changes")):
            print(f"\n  工作表：{change.get('table', '（未提供名稱）')}")
            primary = change.get("primary_key") or {}
            print(f"  主鍵建議：{primary.get('reason') or primary.get('suggested_column_name') or '請檢查欄位與穩定識別方式。'}")
            for instruction in _as_list(change.get("instructions")):
                if isinstance(instruction, dict):
                    print(f"  下一步：{instruction.get('action', '')} {instruction.get('reason', '')}".strip())
        return
    if status == "review_required":
        print("\n有關係需要使用者確認：")
        details = _as_list(payload.get("relations_for_review"))
        table_candidates: dict[str, dict[str, dict[str, Any]]] = {}
        for table in _as_list(payload.get("tables")):
            table_name = str((table.get("profile") or {}).get("table") or "")
            table_candidates[table_name] = {item.get("candidate_id"): item for item in _as_list(table.get("relation_candidates"))}
        for relation in details:
            table_name = str(relation.get("table") or "")
            candidate = table_candidates.get(table_name, {}).get(relation.get("candidate_id"), {})
            print(f"\n  工作表：{table_name}")
            print(f"  關係：{candidate.get('source_column', '?')} → {candidate.get('target_table', '?')}.{candidate.get('target_column', '?')}")
            print(f"  理由：{relation.get('reason', '請確認是否符合實際業務關係。')}")
            print(f"  候選 ID：{relation.get('candidate_id', '')}")
        return
    print("\n此批次尚未完成：")
    print("  " + str(payload.get("notice") or payload.get("detail") or status or "API 未回傳可識別狀態。"))


def print_automatic_relation_summary(outcomes: list[dict[str, Any]]) -> None:
    created = sum(item.get("status") == "created" for item in outcomes)
    skipped = sum(item.get("status") == "skipped" for item in outcomes)
    print(f"  自動關聯：建立 {created} 組，略過 {skipped} 組。詳細理由已保存至執行紀錄。")


def format_error(status_code: int, payload: dict[str, Any]) -> None:
    detail = payload.get("detail", payload)
    if isinstance(detail, dict):
        print(f"  API 錯誤：{detail.get('message') or detail.get('detail') or json.dumps(detail, ensure_ascii=False)}")
        if detail.get("action"):
            print(f"  處理方式：{detail['action']}")
        if detail.get("error_id"):
            print(f"  參考編號：{detail['error_id']}")
    else:
        print(f"  API 錯誤：{detail}")
    if status_code:
        print(f"  HTTP：{status_code}")


def save_state(state: dict[str, Any], path: Path) -> None:
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    atomic_write_json(path, state)


def print_resume(run_id: str, manifest: Path | str | None = None) -> None:
    print("\n進度已保存。修改資料或排除問題後，使用這行接續：")
    suffix = f" --manifest {manifest}" if manifest else ""
    print(f"  python tools/bulk_auto_build.py --resume {run_id}{suffix}")


def process_run(state: dict[str, Any], state_path: Path, timeout: int) -> int:
    run_id = state["run_id"]
    batches: list[dict[str, Any]] = state["batches"]
    index = int(state.get("next_batch", 0))
    project_override = os.getenv("SOGAVKG_PROJECT_ID", "").strip()
    if project_override:
        print(f"本次清單全部使用同一個 Project ID：{project_override}")
    project_ids = {batch["project_id"] for batch in batches[index:]}
    if len(project_ids) > 1 and not os.getenv("SOGAVKG_API_KEYS_JSON", "").strip():
        print("這個執行紀錄的待處理批次包含多個不同的 project_id：")
        for project_id in sorted(project_ids):
            print(f"  • {project_id}")
        print("若目前 CSV 才是正確清單，請在續跑時重新載入它；已完成的批次會保留：")
        print(f"  python {Path(__file__).name} --resume {run_id} --manifest .\\你的清單.csv")
        print("只有清單確實包含多個專案時，才需要設定 SOGAVKG_API_KEYS_JSON 為每個專案提供 API Key。")
        return 2
    while index < len(batches):
        entry = batches[index]
        project_id = entry["project_id"]
        groups = entry["sources"]
        attach_saved_source_ids(groups, state, project_id)
        credentials_dir = Path(state.get("credentials_dir", "tools/google_credentials"))
        if entry.get("status") in {"running", "error"} and any(not group.get("source_id") for group in groups):
            print("\n上一輪在來源 ID 回傳前中斷，無法判斷伺服器是否已建立來源；為避免重複新增，腳本先暫停。")
            print("請先查看專案的資料來源清單。若已建立來源，將其 ID 填回原 Excel 的 source_id 欄；若沒有新增來源，直接續跑即可。")
            print_resume(run_id)
            return 2
        try:
            key = api_key_for(project_id)
            sources = [api_source(group, credentials_dir) for group in groups]
        except RuntimeError as error:
            print(f"\n專案 {project_id}：{error}")
            return 2
        include_samples = bool(entry.get("include_samples", False))
        body: dict[str, Any] = {"sources": sources, "include_samples": include_samples, "confirmed_relation_ids": []}
        topic = str(entry.get("topic") or "").strip()
        if topic and topic != "未分類":
            body["graph_group"] = {"kind": "sheets", "key": topic, "label": topic}
        auto_relations = state.get("build_mode") == "auto_relations"
        if auto_relations:
            body["build_mode"] = "auto_relations"
        entry["status"] = "running"
        save_state(state, state_path)
        print(f"\n[{index + 1}/{len(batches)}] 專案 {project_id}｜主題 {entry['topic']}｜{sum(len(g['tables']) for g in groups)} 張表")
        for group in groups:
            for table in group["tables"]:
                print(f"  • {group.get('name') or group.get('source_id') or group['spreadsheet_id']} / {table}")

        status_code, payload = request_auto_build(project_id, key, body, timeout)
        record_sources(state, project_id, payload)
        for group in groups:
            ref_id = state.get("source_ids_by_ref", {}).get(f"{project_id}:{group['ref']}")
            if ref_id:
                group["source_id"] = ref_id
                state.setdefault("source_ids", {})[f"{project_id}:{group['key']}"] = ref_id
        save_state(state, state_path)

        if status_code < 200 or status_code >= 300:
            entry["status"] = "error"
            entry["last_error"] = {"http_status": status_code, "message": "請參考本次終端機輸出的錯誤與參考編號。"}
            save_state(state, state_path)
            format_error(status_code, payload)
            missing_source_ids = [group for group in groups if not group.get("source_id")]
            if missing_source_ids:
                print("  這次錯誤回應沒有附來源 ID。若來源已出現在專案的資料來源清單，請把該 ID 填回原 Excel 的 source_id 欄，再用下方命令續跑，避免重複新增來源。")
                print_resume(run_id)
            else:
                print_resume(run_id)
            return 1

        response_status = payload.get("status")
        if auto_relations and payload.get("build_mode") != "auto_relations":
            print("  後端未回報 auto_relations 模式。請確認後端已更新；已發布的結果會保留。")
            if response_status == "review_required":
                entry["status"] = "needs_relation_decision"
                save_state(state, state_path)
                print_resume(run_id)
                return 2
        if response_status == "review_required":
            if auto_relations:
                entry["status"] = "needs_relation_decision"
                save_state(state, state_path)
                print("  自動關聯模式收到非預期的確認要求，已保存供檢查。")
                print_resume(run_id)
                return 2
            describe_blockers(payload)
            approvals: list[str] = []
            for relation in _as_list(payload.get("relations_for_review")):
                candidate_id = str(relation.get("candidate_id", ""))
                answer = input(f"\n確認建立候選關係 {candidate_id}？請先核對上方欄位與理由 [y/N]：").strip().casefold()
                if answer in {"y", "yes", "是", "確認"}:
                    approvals.append(candidate_id)
                else:
                    print("目前 API 只接受確認的關係，沒有『拒絕此候選後仍發布』的參數；已暫停此批次，未替你確認關係。")
                    entry["status"] = "needs_relation_decision"
                    entry["pending_relations"] = payload.get("relations_for_review", [])
                    save_state(state, state_path)
                    print_resume(run_id)
                    return 2
            if approvals:
                # The first call may have registered new sources. Reuse those
                # saved source IDs so candidate IDs remain tied to the same
                # source profiles on the confirmation call.
                attach_saved_source_ids(groups, state, project_id)
                body["sources"] = [api_source(group, credentials_dir) for group in groups]
                body["confirmed_relation_ids"] = approvals
                save_state(state, state_path)
                status_code, payload = request_auto_build(project_id, key, body, timeout)
                record_sources(state, project_id, payload)
                if status_code < 200 or status_code >= 300:
                    entry["status"] = "error"
                    entry["last_error"] = {"http_status": status_code, "message": "請參考本次終端機輸出的錯誤與參考編號。"}
                    save_state(state, state_path)
                    format_error(status_code, payload)
                    print_resume(run_id)
                    return 1
                response_status = payload.get("status")

        if response_status != "published":
            entry["status"] = str(response_status or "unknown")
            if response_status == "review_required":
                entry["pending_relation_ids"] = [item.get("candidate_id") for item in _as_list(payload.get("relations_for_review"))]
            save_state(state, state_path)
            describe_blockers(payload)
            print_resume(run_id)
            return 2

        entry["status"] = "published"
        entry["result"] = {
            "entities": payload.get("entities", []),
            "mapping_version": payload.get("mapping_version"),
            "job_id": payload.get("job_id"),
            "notice": payload.get("notice"),
        }
        if payload.get("build_mode") == "auto_relations":
            entry["result"]["automatic_relations"] = _as_list(payload.get("automatic_relations"))
            print_automatic_relation_summary(entry["result"]["automatic_relations"])
        state["next_batch"] = index + 1
        save_state(state, state_path)
        entities = payload.get("entities", [])
        print("  狀態：已發布")
        published_index = 0
        for group in groups:
            for table in group["tables"]:
                entity = entities[published_index] if published_index < len(entities) else "已建立"
                print(f"  ✓ {group.get('name') or group.get('source_id') or group['spreadsheet_id']} / {table} → {entity}")
                published_index += 1
        index += 1

    state["status"] = "completed"
    save_state(state, state_path)
    print(f"\n全部完成。執行編號：{run_id}")
    print("已發布批次：" + str(sum(batch.get("status") == "published" for batch in batches)))
    print("每個批次的 Entity、Mapping 版本和 Job ID 已保存於本機執行紀錄。")
    return 0


def new_run(manifest: Path, include_samples: bool, batch_size: int, credentials_dir: Path) -> dict[str, Any]:
    rows = read_inventory(manifest)
    state: dict[str, Any] = {
        "run_id": uuid.uuid4().hex[:12],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "manifest": str(manifest.resolve()),
        "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "project_id_override": os.getenv("SOGAVKG_PROJECT_ID", "").strip(),
        "credentials_dir": str(credentials_dir.resolve()),
        "batch_size": batch_size,
        "include_samples": include_samples,
        "status": "running",
        "next_batch": 0,
        "source_ids": {},
        "source_ids_by_ref": {},
        "batches": [],
    }
    projects: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        projects.setdefault(row["project_id"], []).append(row)
    for project_id, project_rows in projects.items():
        topics: dict[str, list[dict[str, str]]] = {}
        for row in project_rows:
            topics.setdefault(row["topic"], []).append(row)
        for topic, topic_rows in topics.items():
            groups = build_source_groups(topic_rows, state, project_id)
            expand_groups_with_tabs(groups, credentials_dir)
            for batch in make_batches(groups, batch_size):
                state["batches"].append({
                    "project_id": project_id,
                    "topic": topic,
                    "sources": batch,
                    "include_samples": include_samples or any(group["sample"] for group in batch),
                    "status": "pending",
                })
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description="依 Excel/CSV 工作表清單批次執行 SogaVKG Auto-build")
    parser.add_argument("manifest", nargs="?", help="Excel (.xlsx) 或 CSV 清單；每列代表一張 Google 試算表工作表")
    parser.add_argument("--manifest", dest="updated_manifest", help="續跑時可提供修正後的清單；已完成批次不會重跑")
    parser.add_argument("--resume", metavar="RUN_ID", help="接續上次暫停的執行；直接帶入保存的來源 ID")
    parser.add_argument("--include-samples", action="store_true", help="明確允許把少量樣本值提供給 AI 分析")
    parser.add_argument("--auto-relations", action="store_true", help="略過 AI 整理建議，只自動建立通過驗證的關聯")
    parser.add_argument("--batch-size", type=int, default=5, help="每次處理的工作表數，預設 5，上限 20")
    parser.add_argument("--timeout", type=int, default=600, help="每次 API 呼叫的逾時秒數，預設 600 秒")
    parser.add_argument("--credentials-dir", help="Google Service Account JSON 資料夾；也可由 SOGAVKG_GOOGLE_CREDENTIALS_DIR 設定")
    args = parser.parse_args()
    load_dotenv_files()
    adopt_legacy_state()
    if not 1 <= args.batch_size <= MAX_TABLES_PER_REQUEST:
        parser.error("--batch-size 必須介於 1 到 20。")

    if args.resume:
        state_path = state_root() / f"{args.resume}.json"
        if not state_path.is_file():
            print(f"找不到執行紀錄：{state_path}", file=sys.stderr)
            return 2
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("status") == "completed":
            print("這個執行已全部完成，無需續跑。")
            return 0
        if args.updated_manifest:
            manifest = Path(args.updated_manifest).expanduser().resolve()
            if not manifest.is_file():
                print(f"找不到清單檔案：{manifest}", file=sys.stderr)
                return 2
            try:
                credentials_dir = Path(args.credentials_dir or os.getenv("SOGAVKG_GOOGLE_CREDENTIALS_DIR") or state.get("credentials_dir") or "tools/google_credentials").expanduser()
                refreshed = new_run(
                    manifest,
                    bool(args.include_samples or state.get("include_samples")),
                    int(state.get("batch_size", args.batch_size)),
                    credentials_dir,
                )
            except (RuntimeError, OSError) as error:
                print(str(error), file=sys.stderr)
                return 2
            completed = state["batches"][: int(state.get("next_batch", 0))]
            # Keep prior source IDs so pending chunks reuse the same saved
            # source profiles instead of registering duplicates.
            refreshed["source_ids"] = state.get("source_ids", {})
            refreshed["source_ids_by_ref"] = state.get("source_ids_by_ref", {})
            pending = refreshed["batches"]
            old_pending = state["batches"][int(state.get("next_batch", 0)):]
            if pending and old_pending and old_pending[0].get("status") in {"running", "error"}:
                # Preserve the safety guard for a request interrupted before
                # the server returned its newly created source ID.
                pending[0]["status"] = old_pending[0]["status"]
            state["batches"] = completed + refreshed["batches"]
            state["manifest"] = str(manifest)
            state["manifest_sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
            state["project_id_override"] = os.getenv("SOGAVKG_PROJECT_ID", "").strip()
            state["credentials_dir"] = str(credentials_dir.resolve())
            state["include_samples"] = bool(args.include_samples or state.get("include_samples"))
            state["status"] = "running"
            save_state(state, state_path)
            print(f"已自動重新讀取清單：{manifest.name}")
        project_override = os.getenv("SOGAVKG_PROJECT_ID", "").strip()
        if project_override:
            pending = state["batches"][int(state.get("next_batch", 0)):]
            conflicting_saved_sources = [
                group.get("source_id")
                for batch in pending
                for group in batch.get("sources", [])
                if (
                    batch.get("project_id") != project_override
                    and (
                        group.get("source_id")
                        or any(
                            key.endswith(":" + str(group.get("ref", "")))
                            and not key.startswith(project_override + ":")
                            for key in state.get("source_ids_by_ref", {})
                        )
                    )
                )
            ]
            if conflicting_saved_sources:
                print("續跑批次已有在其他專案建立的來源設定，不能直接切換 Project ID。請沿用原專案 ID。", file=sys.stderr)
                return 2
            for batch in pending:
                batch["project_id"] = project_override
            state["project_id_override"] = project_override
            save_state(state, state_path)
    else:
        manifest_value = args.manifest or os.getenv("SOGAVKG_MANIFEST", "").strip()
        if not manifest_value:
            parser.error("請提供清單檔案，或使用 --resume RUN_ID。")
        manifest = Path(manifest_value).expanduser().resolve()
        if not manifest.is_file():
            print(f"找不到清單檔案：{manifest}", file=sys.stderr)
            return 2
        try:
            credentials_dir = Path(args.credentials_dir or os.getenv("SOGAVKG_GOOGLE_CREDENTIALS_DIR") or "tools/google_credentials").expanduser()
            state = new_run(manifest, args.include_samples, args.batch_size, credentials_dir)
        except (RuntimeError, OSError) as error:
            print(str(error), file=sys.stderr)
            return 2
        state_path = state_root() / f"{state['run_id']}.json"
        save_state(state, state_path)
        print(f"已建立執行紀錄：{state['run_id']}")
        print(f"本次共 {len(state['batches'])} 個批次；清單秘密資料不會寫入執行紀錄。")

    if args.auto_relations:
        state["build_mode"] = "auto_relations"
        save_state(state, state_path)

    try:
        api_base_url()
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2
    return process_run(state, state_path, max(30, args.timeout))


if __name__ == "__main__":
    raise SystemExit(main())
