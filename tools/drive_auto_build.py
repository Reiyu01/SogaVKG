#!/usr/bin/env python3
"""Inventory Drive CSV and XLSX files, then publish selected folders through Auto-build."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from http.client import HTTPException as HttpTransportError
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlsplit

from bulk_auto_build import (
    API_PATH, api_base_url, api_key_for, atomic_write_json, load_dotenv_files,
    adopt_legacy_state, print_automatic_relation_summary, state_root,
)

DRIVE_API = "https://www.googleapis.com/drive/v3/files"
DRIVE_FOLDER = "application/vnd.google-apps.folder"
DRIVE_SHORTCUT = "application/vnd.google-apps.shortcut"
MAX_FILE = 20 * 1024 * 1024
MAX_BATCH = 50 * 1024 * 1024
BATCH_TABLES = 20  # Default tables per Auto-build request; the API accepts at most 20.
MAX_WORKSHEETS_PER_BATCH = 20
DOWNLOAD_WORKERS = 4
DONE_STATUSES = {"published", "verified_published", "skipped", "split"}
SPLITTABLE_HTTP = {400, 413, 422}
FILE_EXTENSIONS = {".csv", ".xlsx"}
RUN_ROOT = state_root().parent / "drive"
TOOLS_DIR = Path(__file__).resolve().parent


def display(value):
    return "".join(ch if ch.isprintable() else " " for ch in str(value))


def state_path(kind, run_id):
    if not re.fullmatch(r"[0-9a-f]{12}", run_id):
        raise ValueError("執行 ID 格式不符，請複製掃描或建置時顯示的 ID。")
    return RUN_ROOT / kind / f"{run_id}.json"


def load_state(kind, run_id):
    path = state_path(kind, run_id)
    if not path.is_file():
        raise ValueError(f"找不到 {run_id} 的{'掃描' if kind == 'scans' else '建置'}紀錄。")
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def build_lock():
    """Lock per machine and user, with OS cleanup if the process exits."""
    RUN_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (RUN_ROOT / "build.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            lock = lambda: msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            lock = lambda: fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            lock()
        except OSError as error:
            raise ValueError("已有另一個 Drive 批次正在執行。") from error
        yield


def drive_get(session, file_id=None, **params):
    from requests.exceptions import ConnectionError, Timeout

    url = DRIVE_API if file_id is None else f"{DRIVE_API}/{quote(file_id, safe='')}"
    for attempt in range(4):
        try:
            response = session.get(url, params={"supportsAllDrives": "true", **params}, timeout=(10, 60), stream=True)
        except (ConnectionError, Timeout) as error:
            if attempt == 3:
                raise ValueError("Drive 連線暫時失敗，請稍後再試。") from error
            time.sleep(2 ** attempt)
            continue
        if response.ok:
            return response
        with response:
            status = response.status_code
            try:
                reason = response.json()["error"]["errors"][0]["reason"]
            except (ValueError, IndexError, KeyError, TypeError):
                reason = ""
        if attempt < 3 and (status in {429, 500, 502, 503, 504} or reason in {"rateLimitExceeded", "userRateLimitExceeded"}):
            time.sleep(2 ** attempt)
            continue
        raise ValueError(f"Drive 讀取失敗（HTTP {status}）。請確認 Drive API、分享權限或下載限制。")


def open_drive(root_id, credential_name=None):
    try:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2.service_account import Credentials
    except ImportError as error:
        raise ValueError("請先安裝 google-auth 與 requests。") from error
    directory = Path(os.getenv("SOGAVKG_GOOGLE_CREDENTIALS_DIR", str(TOOLS_DIR / "google_credentials")))
    if not directory.is_absolute():
        directory = TOOLS_DIR.parent / directory
    paths = sorted(directory.glob("*.json"))
    if credential_name:
        paths = [path for path in paths if path.name == credential_name]
    failures = []
    for path in paths:
        session = None
        try:
            credentials = Credentials.from_service_account_file(
                str(path), scopes=["https://www.googleapis.com/auth/drive.readonly"],
            )
            session = AuthorizedSession(credentials)
            with drive_get(session, root_id, fields="id,name,mimeType,driveId") as response:
                root = response.json()
            if root.get("mimeType") == DRIVE_FOLDER:
                return session, root, path.name
            failures.append(f"{path.name}：目標不是資料夾")
        except Exception as error:
            reason = str(error) if isinstance(error, ValueError) and str(error).startswith("Drive ") else type(error).__name__
            failures.append(f"{path.name}：{reason}")
        if session is not None:
            session.close()
    details = "；".join(failures[:5])
    raise ValueError(f"在 {directory} 找不到可讀取目標資料夾的 Service Account JSON。{details}")


def scan_drive(session, root):
    folders = []
    files = []
    warnings = []
    root_id = root["id"]
    queue = deque([(root_id, [], root_id)])
    seen = {root_id}
    while queue:
        folder_id, parent_path, category_id = queue.popleft()
        folders.append({"id": folder_id, "path": parent_path, "category_id": category_id})
        params = {
            "q": f"'{folder_id}' in parents and trashed = false",
            "includeItemsFromAllDrives": "true", "pageSize": 1000,
            "fields": "nextPageToken,incompleteSearch,files(id,name,mimeType,size,modifiedTime,capabilities(canDownload))",
        }
        if root.get("driveId"):
            params.update(corpora="drive", driveId=root["driveId"])
        while True:
            try:
                with drive_get(session, **params) as response:
                    page = response.json()
            except Exception:
                warnings.append("無法完整列出 " + ("/".join(parent_path) or root["name"]))
                break
            if page.get("incompleteSearch"):
                warnings.append("Drive 回報清單不完整 " + ("/".join(parent_path) or root["name"]))
            for item in page.get("files", []):
                file_id, name = item["id"], item["name"]
                if file_id in seen:
                    continue
                seen.add(file_id)
                path = [*parent_path, name]
                if item["mimeType"] == DRIVE_FOLDER:
                    queue.append((file_id, path, file_id if folder_id == root_id else category_id))
                elif item["mimeType"] == DRIVE_SHORTCUT:
                    warnings.append("略過捷徑 " + "/".join(path))
                elif Path(name).suffix.casefold() in FILE_EXTENSIONS:
                    size = int(item["size"]) if item.get("size") is not None else None
                    can_download = item.get("capabilities", {}).get("canDownload")
                    problem = ("禁止下載" if can_download is False else
                               "空檔" if size == 0 else "超過 20 MB" if size and size > MAX_FILE else "")
                    files.append({"id": file_id, "path": path, "category_id": category_id, "size": size,
                                  "modified_time": item.get("modifiedTime"), "problem": problem})
            if not page.get("nextPageToken"):
                break
            params["pageToken"] = page["nextPageToken"]
    folders.sort(key=lambda x: (tuple(p.casefold() for p in x["path"]), x["id"]))
    files.sort(key=lambda x: (tuple(p.casefold() for p in x["path"]), x["id"]))
    return folders, files, warnings


def write_inventory(scan):
    path = state_path("scans", scan["id"])
    atomic_write_json(path, scan)
    listing = path.with_suffix(".csv")
    with listing.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["分類", "完整路徑", "Drive 檔案 ID", "位元組", "修改時間", "問題"])
        for item in scan["files"]:
            parts = item["path"]
            writer.writerow([sheet_cell(parts[0] if len(parts) > 1 else "根目錄"),
                             sheet_cell("/".join(parts)), item["id"], item["size"],
                             item["modified_time"], item["problem"]])
    return listing


def sheet_cell(text):
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def print_tree(scan):
    print(display(scan["root"]["name"]))
    counts = Counter(tuple(item["path"][:-1]) for item in scan["files"])
    for folder in scan["folders"]:
        path = folder["path"]
        if path:
            print(f"{'  ' * (len(path) - 1)}└─ {display(path[-1])}（直屬資料檔 {counts[tuple(path)]} 份）")
    if counts[()]:
        print(f"根目錄資料檔 {counts[()]} 份")
    blocked = sum(bool(item["problem"]) for item in scan["files"])
    print(f"共 {len(scan['folders']) - 1} 個子資料夾、{len(scan['files'])} 份 CSV／XLSX，其中 {blocked} 份不可納入。")
    for message in scan["warnings"]:
        print(f"  注意：{display(message)}")


def choose_categories(scan, *, all_categories=False):
    counts = Counter(item["category_id"] for item in scan["files"] if not item["problem"])
    folders = [folder for folder in scan["folders"] if len(folder["path"]) <= 1 and counts[folder["id"]]]
    if not folders:
        raise ValueError("掃描沒有找到可納入建置的 CSV 或 XLSX。")
    if all_categories:
        return [folder["id"] for folder in folders]
    for index, folder in enumerate(folders, 1):
        print(f"  {index}. {display('/'.join(folder['path']) or '根目錄')}（{counts[folder['id']]} 份檔案）")
    selection = input("輸入分類編號（可用逗號分隔，all 表示全部，Enter 取消）：").strip()
    if not selection:
        return []
    if selection.casefold() == "all":
        return [folder["id"] for folder in folders]
    try:
        indexes = list(dict.fromkeys(int(value.strip()) for value in selection.split(",")))
        if not all(1 <= index <= len(folders) for index in indexes):
            raise ValueError
    except ValueError as error:
        raise ValueError("請輸入清單中的分類編號。") from error
    return [folders[index - 1]["id"] for index in indexes]


def plan_batches(scan, categories, batch_size=BATCH_TABLES):
    """Pack CSV and XLSX files of each category into batches of up to ``batch_size`` tables.

    XLSX worksheet counts are unknown until download; each workbook counts as one table here
    and ``assign_batch_tables`` moves overflow into a following batch at run time.
    """
    batches = []
    folders = {folder["id"]: folder["path"] for folder in scan["folders"]}
    for category in categories:
        folder_path = folders[category]
        group = {"kind": "drive", "key": category, "label": folder_path[0] if folder_path else "根目錄直屬檔案"}
        current, size = [], 0
        for item in scan["files"]:
            if item["category_id"] != category or item["problem"]:
                continue
            item_size = item["size"] if item["size"] is not None else MAX_FILE
            if current and (len(current) >= batch_size or size + item_size > MAX_BATCH):
                batches.append({"files": current, "status": "pending", "graph_group": group})
                current, size = [], 0
            current.append(item)
            size += item_size
        if current:
            batches.append({"files": current, "status": "pending", "graph_group": group})
    return batches


def download_file(session, item, max_size):
    content = bytearray()
    with drive_get(session, item["id"], alt="media") as response:
        for chunk in response.iter_content(128 * 1024):
            if len(content) + len(chunk) > max_size:
                raise ValueError("檔案超過單檔 20 MB 或已超過本批剩餘容量。")
            content.extend(chunk)
    if not content:
        raise ValueError("檔案為空。")
    return content


class Prefetcher:
    """Download batch files on worker threads so Drive transfers overlap Auto-build requests."""

    def __init__(self, session, workers=DOWNLOAD_WORKERS):
        self._credentials = getattr(session, "credentials", None)
        self._fallback = session
        self._local = threading.local()
        self._sessions = []
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="drive-download")
        self._futures = {}

    def _session(self):
        if self._credentials is None:
            return self._fallback
        session = getattr(self._local, "session", None)
        if session is None:
            from google.auth.transport.requests import AuthorizedSession
            session = AuthorizedSession(self._credentials)
            self._local.session = session
            with self._lock:
                self._sessions.append(session)
        return session

    def _download(self, item):
        started = time.perf_counter()
        content = download_file(self._session(), item, MAX_FILE)
        return content, time.perf_counter() - started

    def prefetch(self, batch):
        for item in batch.get("files", []):
            if item["id"] not in self._futures:
                self._futures[item["id"]] = self._pool.submit(self._download, item)

    def get(self, item):
        """Return (content, seconds spent waiting here) for one file."""
        self.prefetch({"files": [item]})
        waited = time.perf_counter()
        content, _ = self._futures[item["id"]].result()
        return content, time.perf_counter() - waited

    def keep_only(self, file_ids):
        for file_id in list(self._futures):
            if file_id not in file_ids:
                future = self._futures.pop(file_id)
                future.cancel()

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._futures.clear()
        for session in self._sessions:
            session.close()


def upload_source_name(item, tables):
    # Auto-build appends " · <table>" before saving each source profile.
    width = 120 - len(" · ") - max(map(len, tables))
    label = display("/".join(item["path"]))
    if len(label) <= width:
        return label
    return "…" + label[-(width - 1):] if width > 1 else "…"


def is_workbook(item):
    return Path(item["path"][-1]).suffix.casefold() == ".xlsx"


def csv_table_name(item):
    stable = hashlib.sha256(item["id"].encode()).hexdigest()[:12]
    stem = re.sub(r"[\\/%\x00-\x1f\x7f]", "_", item["path"][-1][:-4]).strip(". ")[:100] or "table"
    return f"{stem}__{stable}"


def workbook_sheet_names(content):
    try:
        from openpyxl import load_workbook
    except ImportError as error:
        raise ValueError("讀取 XLSX 需要 openpyxl，請執行 python -m pip install openpyxl。") from error
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
        try:
            worksheets = [sheet.title for sheet in workbook.worksheets]
        finally:
            workbook.close()
    except Exception as error:
        raise ValueError("Excel 活頁簿無法開啟，請確認是有效且未加密的 XLSX。") from error
    if not worksheets:
        raise ValueError("Excel 活頁簿沒有工作表。")
    return worksheets


def upgrade_batch(batch):
    """Convert a batch saved by an older version (one workbook per batch) to the mixed layout."""
    if batch.pop("workbook", False):
        worksheets = batch.pop("worksheets", None)
        if worksheets is not None:
            batch["worksheets_by_file"] = {batch["files"][0]["id"]: worksheets}
            batch["planned"] = True


def record_skip(batch, item, tables, code, message):
    batch.setdefault("skipped", []).append({
        "file_id": item["id"], "path": "/".join(item["path"]), "tables": list(tables), "code": code or "",
        "message": display(message)[:350], "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })


def assign_batch_tables(state, batch, index, contents, sheets, batch_size):
    """Fix which files and worksheets this batch sends, moving overflow into following batches."""
    files, assigned = batch["files"], batch.setdefault("worksheets_by_file", {})
    group = {"graph_group": batch["graph_group"]} if batch.get("graph_group") else {}
    if batch.get("planned"):
        for item in files:
            if item["id"] in assigned and item["id"] in contents:
                missing = set(assigned[item["id"]]) - set(sheets[item["id"]])
                if missing:
                    names = "、".join(sorted(missing))
                    record_skip(batch, item, sorted(missing), "WORKSHEET_RENAMED",
                                "原建置工作表已更名或移除，請恢復原工作表名稱：" + names)
                    assigned[item["id"]] = [name for name in assigned[item["id"]] if name not in missing]
                    if not assigned[item["id"]]:
                        contents.pop(item["id"])
        return
    kept, total, inserts = [], 0, []
    for position, item in enumerate(files):
        if item["id"] not in contents:
            kept.append(item)  # Skipped or unreadable; nothing is sent for it.
            continue
        file_sheets = sheets.get(item["id"])
        count = len(file_sheets) if file_sheets is not None else 1
        if total + count <= batch_size:
            kept.append(item)
            total += count
            if file_sheets is not None:
                assigned[item["id"]] = file_sheets
            continue
        if total == 0:
            # A single workbook larger than one batch: send its worksheets in chunks.
            chunks = [file_sheets[start:start + batch_size] for start in range(0, len(file_sheets), batch_size)]
            kept.append(item)
            assigned[item["id"]] = chunks[0]
            inserts.extend({"files": [item], "status": "pending", "planned": True,
                            "worksheets_by_file": {item["id"]: chunk}, **group} for chunk in chunks[1:])
            rest = files[position + 1:]
        else:
            rest = files[position:]
        for moved in rest:
            contents.pop(moved["id"], None)
        if rest:
            inserts.append({"files": rest, "status": "pending", **group})
        break
    batch["files"] = kept
    batch["planned"] = True
    state["batches"][index:index] = inserts


def prepare_batch_sources(batch, contents):
    """Build Auto-build sources for every downloaded CSV and assigned XLSX worksheet."""
    previous = batch.get("source_state", {})
    current, sources, refs = {}, [], {}
    changed = False
    for item in batch["files"]:
        if item["id"] not in contents:
            continue
        content = contents[item["id"]]
        digest = hashlib.sha256(content).hexdigest()
        file_hash = hashlib.sha256(item["id"].encode()).hexdigest()[:12]
        if is_workbook(item):
            upload_ref = f"drive-xlsx-{file_hash}"
            refs[upload_ref] = item
            pending_tables = []
            for table in batch["worksheets_by_file"][item["id"]]:
                ref = f"{upload_ref}-{hashlib.sha256(table.encode()).hexdigest()[:12]}"
                saved = previous.get(ref, {})
                source_id = saved.get("source_id") if saved.get("digest") == digest else None
                changed |= bool(saved) and saved.get("digest") != digest
                current[ref] = {"digest": digest, "table": table, "source_id": source_id, "upload_ref": upload_ref}
                refs[ref] = item
                if source_id:
                    sources.append({"ref": ref, "source_id": source_id, "tables": [table]})
                else:
                    pending_tables.append(table)
            if pending_tables:
                stem = re.sub(r"[\\/%\x00-\x1f\x7f]", "_", item["path"][-1][:-5]).strip(". ")[:100] or "workbook"
                sources.append({
                    "ref": upload_ref, "name": upload_source_name(item, pending_tables),
                    "source_type": "uploaded_file", "filename": f"{stem}__{file_hash}.xlsx",
                    "file_base64": base64.b64encode(content).decode("ascii"), "tables": pending_tables,
                })
            continue
        table = csv_table_name(item)
        ref = f"drive-{file_hash}"
        refs[ref] = item
        saved = previous.get(ref, {})
        source_id = saved.get("source_id") if saved.get("digest") == digest else None
        changed |= bool(saved) and saved.get("digest") != digest
        current[ref] = {"digest": digest, "table": table, "source_id": source_id}
        source = {"ref": ref, "tables": [table]}
        if source_id:
            source["source_id"] = source_id
        else:
            source.update(source_type="uploaded_file", filename=f"{table}.csv",
                          name=upload_source_name(item, [table]),
                          file_base64=base64.b64encode(content).decode("ascii"))
        sources.append(source)
    batch["ref_files"] = {ref: item["id"] for ref, item in refs.items()}
    return sources, current, changed


def download_batch(batch, prefetcher):
    """Download the batch, skipping unreadable files and deferring files past the 50 MB budget.

    Returns (contents, sheet names per workbook, deferred files, seconds spent waiting).
    """
    contents, sheets, deferred, waited, remaining = {}, {}, [], 0.0, MAX_BATCH
    for item in batch["files"]:
        try:
            content, seconds = prefetcher.get(item)
            waited += seconds
            if is_workbook(item):
                sheets[item["id"]] = workbook_sheet_names(content)
        except Exception as error:
            message = str(error) if isinstance(error, ValueError) else type(error).__name__
            if not is_permanent_download_error(error):
                raise ValueError(f"{display('/'.join(item['path']))}：{display(message)}") from error
            record_skip(batch, item, [], "DRIVE_FILE_UNREADABLE", message)
            continue
        if len(content) > remaining and contents:
            deferred.append(item)
            continue
        remaining -= len(content)
        contents[item["id"]] = content
    return contents, sheets, deferred, waited


def is_permanent_download_error(error):
    message = str(error)
    return isinstance(error, ValueError) and any(text in message for text in ("超過", "為空", "活頁簿", "openpyxl"))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send_request(request):
    opener = urllib.request.build_opener(NoRedirect())
    for attempt in range(3):
        try:
            try:
                with opener.open(request, timeout=600) as response:
                    status, raw = response.status, response.read()
            except urllib.error.HTTPError as error:
                with error:
                    status, raw = error.code, error.read()
                    delay = error.headers.get("Retry-After", "")
                if status == 429 and attempt < 2:
                    time.sleep(max(1, min(60, int(delay))) if delay.isdecimal() else 5)
                    continue
            break
        except (OSError, HttpTransportError):
            return 0, {}
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        payload = {}
    return status, payload if isinstance(payload, dict) else {}


def submit(project_id, base_url, key, data, attempt_id=None):
    url = base_url + API_PATH.format(project_id=quote(project_id, safe=""))
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}
    if attempt_id:
        headers["Idempotency-Key"] = attempt_id
    return send_request(urllib.request.Request(url, data=data, headers=headers, method="POST"))


def lookup_attempt(state, key, attempt_id):
    url = state["base_url"] + API_PATH.format(project_id=quote(state["project_id"], safe=""))
    request = urllib.request.Request(f"{url}/attempts/{quote(attempt_id, safe='')}",
                                     headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    code, payload = send_request(request)
    if (code == 200 and payload.get("status") == "finished"
            and isinstance(payload.get("http_status"), int) and isinstance(payload.get("response"), dict)):
        return "finished", payload["http_status"], payload["response"]
    if code == 404 and payload.get("detail") == {"code": "AUTO_BUILD_ATTEMPT_NOT_FOUND"}:
        return "not_found", code, payload
    return "unknown", code, payload


def apply_result(batch, http_status, payload):
    status = payload.get("status")
    batch["http_status"] = http_status
    if http_status == 0 or http_status >= 500 or (200 <= http_status < 300 and status not in {
        "published", "changes_required", "review_required", "ai_unavailable", "skipped",
    }):
        batch["status"] = "unknown"
        return
    if not 200 <= http_status < 300:
        batch["status"] = "api_error"
        detail = payload.get("detail")
        batch["error_code"] = detail.get("code") if isinstance(detail, dict) else None
        message = detail.get("message") if isinstance(detail, dict) else detail
        batch["error_message"] = display(message)[:350] if isinstance(message, str) else ""
        return

    for source in payload.get("sources", []):
        ref = source.get("ref")
        # First upload returns a list of registered tables; source reuse
        # returns source_id directly.
        by_table = {item["table"]: item.get("source_id") for item in source.get("tables", []) if isinstance(item, dict)}
        for source_ref, saved in batch["source_state"].items():
            if ref == source_ref or (ref and ref == saved.get("upload_ref")):
                source_id = source.get("source_id") or by_table.get(saved["table"])
                if source_id:
                    saved["source_id"] = source_id

    files_by_id = {item["id"]: item for item in batch["files"]}
    ref_files = batch.get("ref_files", {})
    for entry in payload.get("skipped_tables", []) or []:
        item = files_by_id.get(ref_files.get(entry.get("ref")))
        if item is None:
            continue
        tables = [str(table) for table in entry.get("tables", [])]
        if not is_workbook(item):
            tables = []
        record_skip(batch, item, tables, str(entry.get("code") or ""), str(entry.get("message") or ""))
    batch["header_repairs"] = []
    for source in payload.get("sources", []):
        item = files_by_id.get(ref_files.get(source.get("ref")))
        for repair in source.get("header_repairs", []) or []:
            if item is not None and isinstance(repair, dict):
                table = repair.get("table") if is_workbook(item) else ""
                batch["header_repairs"].append({"path": "/".join(item["path"]), "table": str(table or ""),
                                                "changes": repair.get("changes", [])})

    batch["status"] = status
    batch["entities"] = payload.get("entities", [])
    batch["mapping_version"] = payload.get("mapping_version")
    batch["job_id"] = payload.get("job_id")
    batch["build_mode"] = payload.get("build_mode")
    batch["automatic_relations"] = payload.get("automatic_relations", [])
    batch["relation_analysis_status"] = payload.get("relation_analysis_status")
    batch["snapshot_identities"] = payload.get("snapshot_identities", [])
    batch["review"] = []
    batch["changes"] = []
    candidate_by_id = {
        item["candidate_id"]: item for table in payload.get("tables", [])
        for item in table.get("relation_candidates", [])
    }
    for relation in payload.get("relations_for_review", []):
        candidate = candidate_by_id.get(relation.get("candidate_id"), {})
        batch["review"].append({
            "id": relation.get("candidate_id"),
            "table": relation.get("table"),
            "column": candidate.get("source_column"),
            "target": candidate.get("target_entity") or candidate.get("target_table"),
            "target_column": candidate.get("target_column"),
            "reason": str(relation.get("reason") or "")[:350],
        })
    for change in payload.get("required_changes", []):
        primary_key = change.get("primary_key") or {}
        batch["changes"].append({
            "table": change.get("table"),
            "suggestion": primary_key.get("suggested_column_name") or primary_key.get("column"),
            "reason": str(primary_key.get("reason") or "")[:350],
            "instructions": [str(item.get("action") or "")[:300] for item in change.get("instructions", [])[:5]],
        })


def print_batch_result(batch):
    status = batch["status"]
    for entry in batch.get("skipped", []):
        tables = f"（{display('、'.join(entry['tables']))}）" if entry["tables"] else ""
        print(f"  略過 {display(entry['path'])}{tables}：{display(entry['message'])}")
    repaired = sum(len(item["changes"]) for item in batch.get("header_repairs", []))
    if repaired:
        print(f"  已自動修正 {repaired} 個空白或重複欄名，明細見欄名修正報告。")
    if status == "skipped":
        print("  本批資料表都無法處理，已略過並記錄。")
    elif status == "published":
        print("  已發布 " + display("、".join(batch.get("entities", []))))
        if batch.get("build_mode") == "auto_relations":
            print_automatic_relation_summary(batch["automatic_relations"])
        if batch.get("relation_analysis_status") == "unavailable":
            print("  AI 關聯服務不可用，基本 Mapping 已發布。")
        for snapshot in batch.get("snapshot_identities", []):
            print(f"  {display(snapshot['table'])}：已建置固定快照，使用 {display(snapshot['primary_key'])}。")
    elif status == "changes_required":
        print("  請在 Drive 修正原檔後續跑：")
        for change in batch.get("changes", []):
            print(f"    {display(change['table'])}｜{display(change['suggestion'] or '請檢查主鍵')}｜{display(change['reason'])}")
            for instruction in change.get("instructions", []):
                if instruction:
                    print(f"      {display(instruction)}")
    elif status == "review_required":
        print("  有關係需要確認。續跑時會列出候選供你確認。")
    elif status == "unknown":
        print("  發布結果待核對。請先查看 SogaVKG 的資料模型或發布紀錄。")
    elif status == "api_error":
        print(f"  Auto-build HTTP {batch['http_status']} {display(batch.get('error_code') or '')}。")
        if batch.get("error_message"):
            print(f"    {batch['error_message']}")
    elif status == "ai_unavailable":
        print("  Auto-build 的 AI 建議服務目前不可用。")
    elif status == "drive_error":
        print(f"  {batch['message']}")
    elif status == "recorded_failure":
        print(f"  後端紀錄此批失敗（HTTP {batch['http_status']}）。")


def review_confirmations(batch):
    if batch["status"] != "review_required":
        return []
    review = batch.get("review", [])
    for item in review:
        print(f"  {display(item['table'])}.{display(item['column'])} → {display(item['target'])}.{display(item['target_column'])}")
        print(f"    {display(item['reason'])}")
    if review and all(item["id"] for item in review):
        answer = input("以上關係均可建立時輸入 yes，Enter 暫留此批：").strip().casefold()
        if answer == "yes":
            return [item["id"] for item in review]
    return None


def reset_missing_sources(batch, status, payload):
    detail = payload.get("detail")
    if status != 404 or not isinstance(detail, dict) or detail.get("code") != "AUTO_BUILD_SOURCE_NOT_FOUND":
        return False
    refs = detail.get("missing_sources")
    if not isinstance(refs, list) or not refs:
        return False
    saved = batch.get("source_state", {})
    missing = []
    for item in refs:
        if not isinstance(item, dict) or not item.get("source_id"):
            return False
        source = saved.get(item.get("ref"))
        if source is None or source.get("source_id") != item["source_id"]:
            return False
        missing.append(source)
    for source in missing:
        source["source_id"] = None
    names = "、".join(display(source["table"]) for source in missing)
    print(f"  舊來源已不存在，將重新上傳：{names}")
    batch["status"] = "pending"
    return True


def execute_batch(state, path, prefetcher, key, batch, index, retry_attempt):
    auto_relations = state.get("build_mode") == "auto_relations"
    unattended = state.get("unattended", False)
    batch_size = int(state.get("batch_size") or BATCH_TABLES)
    upgrade_batch(batch)
    for recovery in range(2):
        batch["skipped"] = []
        download_started = time.perf_counter()
        try:
            contents, sheets, deferred, waited = download_batch(batch, prefetcher)
            if deferred:
                batch["files"] = [item for item in batch["files"] if item not in deferred]
                state["batches"][index:index] = [{"files": deferred, "status": "pending",
                                                  **({"graph_group": batch["graph_group"]} if batch.get("graph_group") else {})}]
            assign_batch_tables(state, batch, index, contents, sheets, batch_size)
            atomic_write_json(path, state)
            for item in batch["files"]:
                if item["id"] in batch.get("worksheets_by_file", {}) and item["id"] in contents:
                    print(f"  {display(item['path'][-1])} 工作表：" + display("、".join(batch["worksheets_by_file"][item["id"]])))
            sources, source_state, changed = prepare_batch_sources(batch, contents)
            del contents
        except (ValueError, OSError) as error:
            # Keep the previous review state until the download recovers.
            print(f"  讀取失敗：{display(error)}")
            batch["message"] = display(error)
            if not retry_attempt and batch["status"] != "review_required":
                batch["status"] = "drive_error"
            atomic_write_json(path, state)
            return False
        timings = {"download_wait": round(waited, 3), "prepare": round(time.perf_counter() - download_started, 3)}
        if not sources:
            batch["status"] = "skipped"
            batch["timings"] = timings
            atomic_write_json(path, state)
            write_reports(state)
            print("  本批檔案都無法讀取，已略過並記錄。")
            return False

        if changed and not retry_attempt:
            batch["status"] = "pending"
            print("  檔案內容有變更，將以最新版本重新分析。")
        confirmed = [] if auto_relations else review_confirmations(batch)
        if confirmed is None:
            return False
        data = json.dumps({
            "sources": sources, "include_samples": state["include_samples"], "confirmed_relation_ids": confirmed,
            "header_policy": "repair", "on_table_error": "skip",
            **({"build_mode": "auto_relations"} if auto_relations else {}),
            **({"graph_group": batch["graph_group"]} if batch.get("graph_group") else {}),
        }, ensure_ascii=False).encode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        if retry_attempt and digest != batch.get("attempt_hash"):
            # The backend reported that it never received the old attempt, so a new one is safe.
            print("  檔案或設定已變更，以新的批次 ID 重新送出。")
            retry_attempt = None
        attempt_id = retry_attempt or (uuid.uuid4().hex if unattended else None)
        if attempt_id:
            batch.update(attempt_id=attempt_id, attempt_hash=digest)
        else:
            batch.pop("attempt_id", None)
            batch.pop("attempt_hash", None)
        batch["source_state"] = source_state
        batch["status"] = "in_flight"
        batch.pop("message", None)
        atomic_write_json(path, state)
        request_started = time.perf_counter()
        status, payload = submit(state["project_id"], state["base_url"], key, data, attempt_id)
        timings["request"] = round(time.perf_counter() - request_started, 3)
        apply_result(batch, status, payload)
        if unattended and attempt_id and status in {409, 429}:
            batch["status"] = "unknown"
        if unattended and attempt_id and batch["status"] == "unknown":
            lookup, code, result = lookup_attempt(state, key, attempt_id)
            if lookup == "finished":
                status, payload = code, result
                apply_result(batch, code, result)
                if code >= 500:
                    batch["status"] = "recorded_failure"
        if recovery == 0 and reset_missing_sources(batch, status, payload):
            retry_attempt = None
            atomic_write_json(path, state)
            continue
        batch["timings"] = {**timings, "server": payload.get("timings") if isinstance(payload.get("timings"), dict) else {}}
        split = unattended and split_failed_batch(state, batch, index, status)
        atomic_write_json(path, state)
        write_reports(state)
        print_batch_result(batch)
        print_timings(batch["timings"])
        if split:
            return False
        if auto_relations and 200 <= status < 300 and payload.get("build_mode") != "auto_relations":
            print("  後端未回報 auto_relations 模式。請確認後端已更新，再用原執行 ID 續跑。")
            return True
        return status in {401, 403, 429} or (not unattended and batch["status"] in {"unknown", "ai_unavailable"})
    return False


def batch_units(batch):
    """List what a failed batch can be split into: (file, worksheets or None)."""
    units = []
    for item in batch["files"]:
        worksheets = batch.get("worksheets_by_file", {}).get(item["id"])
        if worksheets:
            units.extend((item, [sheet]) for sheet in worksheets)
        elif not is_workbook(item):
            units.append((item, None))
    return units


def split_failed_batch(state, batch, index, status):
    """Split a rejected batch in two so one bad file cannot block the rest; skip a single bad table."""
    if not ((batch["status"] == "api_error" and status in SPLITTABLE_HTTP) or batch["status"] == "recorded_failure"):
        return False
    units = batch_units(batch)
    if not units:
        return False
    if len(units) == 1:
        item, worksheets = units[0]
        record_skip(batch, item, worksheets or [csv_table_name(item)], batch.get("error_code") or f"HTTP_{status}",
                    batch.get("error_message") or "後端無法處理這張表。")
        batch["status"] = "skipped"
        return False
    halves = [units[:len(units) // 2], units[len(units) // 2:]]
    new_batches = []
    for half in halves:
        files, worksheets_by_file = [], {}
        for item, worksheets in half:
            if item not in files:
                files.append(item)
            if worksheets:
                worksheets_by_file.setdefault(item["id"], []).extend(worksheets)
        new_batches.append({"files": files, "status": "pending", "planned": True, "worksheets_by_file": worksheets_by_file,
                            **({"graph_group": batch["graph_group"]} if batch.get("graph_group") else {})})
    batch["status"] = "split"
    state["batches"][index:index] = new_batches
    print(f"  這批有表無法處理，拆成 {len(halves[0])} 張與 {len(halves[1])} 張重新送出以找出問題檔案。")
    return True


TIMING_LABELS = (
    ("uploads", "上傳解析"), ("profile", "表格分析"), ("relation_ranking", "關聯排序"),
    ("relation_sampling", "關聯抽樣"), ("ai", "AI"), ("relation_verification", "關聯驗證"),
    ("validation", "驗證"), ("publish", "發布"), ("graph_schema", "概念圖"), ("finalize", "索引排程"),
)


def print_timings(timings):
    server = timings.get("server") or {}
    parts = [f"等待下載 {timings.get('download_wait', 0):.1f}s"]
    if "request" in timings:
        parts.append(f"請求來回 {timings['request']:.1f}s")
    parts.extend(f"{label} {server[name]:.1f}s" for name, label in TIMING_LABELS if isinstance(server.get(name), (int, float)))
    print("  耗時：" + "｜".join(parts))


def skipped_rows(state):
    rows, seen = [], set()
    for batch in state["batches"]:
        for entry in batch.get("skipped", []):
            key = (entry["file_id"], tuple(entry["tables"]), entry["code"])
            if key not in seen and not entry.get("retried"):
                seen.add(key)
                rows.append(entry)
    return rows


def write_reports(state):
    """Write the skipped-table and header-repair CSV reports next to the run record."""
    directory = RUN_ROOT / "runs"
    with (directory / f"{state['id']}-skipped.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["時間", "檔案路徑", "Drive 檔案 ID", "工作表", "原因代碼", "說明"])
        for entry in skipped_rows(state):
            writer.writerow([entry["at"], sheet_cell(entry["path"]), entry["file_id"],
                             sheet_cell("、".join(entry["tables"])), entry["code"], sheet_cell(entry["message"])])
    repairs = [(batch, repair) for batch in state["batches"] for repair in batch.get("header_repairs", [])]
    if repairs:
        with (directory / f"{state['id']}-header-repairs.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["檔案路徑", "工作表", "欄位位置", "原欄名", "處理", "新欄名"])
            for _, repair in repairs:
                for change in repair["changes"]:
                    writer.writerow([sheet_cell(repair["path"]), sheet_cell(repair["table"]), change.get("position"),
                                     sheet_cell(str(change.get("original") or "")), change.get("action"),
                                     sheet_cell(str(change.get("name") or ""))])


def run_relation_backfill(state, path, key, *, repeat=False):
    progress = state.get("relation_backfill")
    if not progress or (repeat and progress["status"] == "completed"):
        progress = {"status": "pending", "after": None, "analyzed": 0, "created": 0, "skipped": 0}
        state["relation_backfill"] = progress
        atomic_write_json(path, state)
    if progress["status"] == "completed":
        return 0

    print("\n第二輪關聯探索：比對此專案已發布的 Mapping。")
    url = state["base_url"] + API_PATH.format(project_id=quote(state["project_id"], safe="")) + "/relations"
    report_dir = RUN_ROOT / "relations" / state["id"]
    print(f"關聯報告：{report_dir}")
    while True:
        cursor = progress["after"]
        request = urllib.request.Request(
            url, data=json.dumps({"after": cursor, "limit": 8}).encode(),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        status, payload = send_request(request)
        if status != 200 or payload.get("status") != "completed":
            detail = payload.get("detail")
            detail = detail.get("message") if isinstance(detail, dict) else detail
            if payload.get("status") == "ai_unavailable":
                detail = "AI 關聯服務不可用"
            print(f"  關聯探索暫停（HTTP {status}）：{display(detail or '請確認後端版本與連線')}。可用原執行 ID 續跑。")
            return 1
        after = payload.get("next_after")
        entities = payload.get("analyzed_entities")
        outcomes = payload.get("automatic_relations")
        if (not isinstance(entities, list) or not isinstance(outcomes, list)
                or (after is not None and (not isinstance(after, str) or after <= (cursor or "")))):
            print("  後端回傳的關聯進度格式有誤，請確認後端版本。")
            return 1
        counts = Counter(item["status"] for item in outcomes)
        page_id = hashlib.sha256((cursor or "").encode()).hexdigest()[:12]
        atomic_write_json(report_dir / f"{page_id}.json", payload)
        progress["after"] = after
        progress["analyzed"] += len(entities)
        progress["created"] += counts["created"]
        progress["skipped"] += counts["skipped"]
        progress["status"] = "completed" if after is None else "pending"
        atomic_write_json(path, state)
        print(f"  已比對 {progress['analyzed']} 個 Entity，建立 {progress['created']} 組，略過 {progress['skipped']} 組。")
        if after is None:
            return 0


def iter_batches_to_run(batches):
    # XLSX preparation can insert more batches immediately after the current
    # one. Walk the original list so its indexes remain valid for those inserts.
    visited = set()
    for pending_only in (True, False):
        for index, batch in enumerate(batches, 1):
            if id(batch) in visited or batch["status"] in DONE_STATUSES:
                continue
            if pending_only and batch["status"] != "pending":
                continue
            visited.add(id(batch))
            yield index, batch, pending_only


def next_pending_batch(batches, current):
    found = False
    for batch in batches:
        if found and batch["status"] == "pending":
            return batch
        found = found or batch is current
    return None


def run_batches(state, path, session, key):
    prefetcher = Prefetcher(session)
    try:
        return _run_batches(state, path, prefetcher, key)
    finally:
        prefetcher.close()


def _run_batches(state, path, prefetcher, key):
    unattended = state.get("unattended", False)
    retry_phase = False
    started = time.perf_counter()
    finished = 0
    for index, batch, is_pending in iter_batches_to_run(state["batches"]):
        upgrade_batch(batch)
        upcoming = next_pending_batch(state["batches"], batch)
        prefetcher.keep_only({item["id"] for item in batch["files"] + (upcoming["files"] if upcoming else [])})
        prefetcher.prefetch(batch)
        if upcoming:
            prefetcher.prefetch(upcoming)
        if not is_pending and not retry_phase:
            print("\n尚未執行的批次已處理，開始重試先前失敗或待核對的批次。")
            retry_phase = True
        print(f"\n第 {index}/{len(state['batches'])} 批")
        for item in batch["files"]:
            print(f"  {display('/'.join(item['path']))}")
        retry_attempt = None
        if batch["status"] in {"in_flight", "unknown"}:
            if batch.get("attempt_id"):
                lookup, code, result = lookup_attempt(state, key, batch["attempt_id"])
                if lookup == "finished":
                    apply_result(batch, code, result)
                    if code >= 500:
                        batch["status"] = "recorded_failure"
                    if reset_missing_sources(batch, code, result):
                        atomic_write_json(path, state)
                        if execute_batch(state, path, prefetcher, key, batch, index, None):
                            break
                    else:
                        atomic_write_json(path, state)
                        write_reports(state)
                        print_batch_result(batch)
                    continue
                if lookup == "not_found":
                    retry_attempt = batch["attempt_id"]
                else:
                    print(f"  後端結果尚未確認，先處理下一批。批次 ID：{batch['attempt_id']}")
                    continue
            elif unattended:
                print("  舊紀錄未保存後端批次 ID，列入待核對並繼續下一批。")
                continue
            else:
                answer = input("核對後輸入 published（已發布）或 retry（確定未發布），Enter 暫留此批：").strip().casefold()
                if answer == "published":
                    batch["status"] = "verified_published"
                    atomic_write_json(path, state)
                    continue
                if answer != "retry":
                    continue
                batch["status"] = "pending"
                atomic_write_json(path, state)
        if execute_batch(state, path, prefetcher, key, batch, index, retry_attempt):
            break
        finished += 1
        remaining = sum(item["status"] == "pending" for item in state["batches"])
        elapsed = time.perf_counter() - started
        if remaining:
            print(f"  進度：本次已處理 {finished} 批，尚有 {remaining} 批待執行，"
                  f"平均每批 {elapsed / finished:.1f} 秒，預估還需 {elapsed / finished * remaining / 60:.0f} 分鐘。")

    counts = Counter(batch["status"] for batch in state["batches"])
    completed = sum(counts[status] for status in DONE_STATUSES)
    print(f"\n完成 {completed}/{len(state['batches'])} 批。執行 ID：{state['id']}")
    for status, count in sorted(counts.items()):
        print(f"  {status}：{count}")
    skipped = skipped_rows(state)
    if skipped:
        print(f"略過 {len(skipped)} 筆檔案或工作表，清單：{RUN_ROOT / 'runs' / (state['id'] + '-skipped.csv')}")
        print(f"修正原檔後可用：python tools/drive_auto_build.py --resume {state['id']} --retry-skipped")
    if completed != len(state["batches"]):
        print(f"續跑：python tools/drive_auto_build.py --resume {state['id']}")
        return 1
    return run_relation_backfill(state, path, key) if state.get("build_mode") == "auto_relations" else 0


def repack_pending(state):
    """Merge consecutive never-sent batches (e.g. from an older run) into batches of ``batch_size`` files."""
    size = int(state.get("batch_size") or BATCH_TABLES)
    repacked, run = [], []

    def mergeable(batch):
        upgrade_batch(batch)
        return (batch["status"] == "pending" and not batch.get("planned") and not batch.get("source_state")
                and not batch.get("attempt_id"))

    def flush():
        current, total = None, 0
        for batch in run:
            for item in batch["files"]:
                item_size = item["size"] if item.get("size") is not None else MAX_FILE
                if (current is None or len(current["files"]) >= size or total + item_size > MAX_BATCH
                        or current.get("graph_group") != batch.get("graph_group")):
                    current = {"files": [], "status": "pending",
                               **({"graph_group": batch["graph_group"]} if batch.get("graph_group") else {})}
                    repacked.append(current)
                    total = 0
                current["files"].append(item)
                total += item_size
        run.clear()

    before = len(state["batches"])
    for batch in state["batches"]:
        if mergeable(batch):
            run.append(batch)
            continue
        flush()
        repacked.append(batch)
    flush()
    state["batches"] = repacked
    if len(repacked) < before:
        print(f"已把尚未執行的批次重新合併：{before} 批 → {len(repacked)} 批（每批最多 {size} 張表）。")


def retry_skipped(state):
    """Queue previously skipped files, or only their skipped worksheets, as new batches."""
    whole_files, worksheets = {}, {}
    for batch in state["batches"]:
        for entry in batch.get("skipped", []):
            if entry.get("retried"):
                continue
            entry["retried"] = True
            item = next((value for value in batch["files"] if value["id"] == entry["file_id"]), None)
            if item is None:
                continue
            group = batch.get("graph_group")
            if is_workbook(item) and entry["tables"]:
                files = worksheets.setdefault(item["id"], (group, item, []))[2]
                files.extend(table for table in entry["tables"] if table not in files)
            else:
                files = whole_files.setdefault(json.dumps(group, sort_keys=True), (group, []))[1]
                if item not in files:
                    files.append(item)
    size = int(state.get("batch_size") or BATCH_TABLES)
    for group, files in whole_files.values():
        for start in range(0, len(files), size):
            state["batches"].append({"files": files[start:start + size], "status": "pending",
                                     **({"graph_group": group} if group else {})})
    for group, item, tables in worksheets.values():
        for start in range(0, len(tables), size):
            state["batches"].append({"files": [item], "status": "pending", "planned": True,
                                     "worksheets_by_file": {item["id"]: tables[start:start + size]},
                                     **({"graph_group": group} if group else {})})
    count = sum(len(files) for _, files in whole_files.values()) + sum(len(tables) for _, _, tables in worksheets.values())
    print(f"已將 {count} 筆先前略過的檔案或工作表重新排入批次。" if count else "沒有可重試的略過檔案。")


def configured_root():
    root = os.getenv("SOGAVKG_DRIVE_ROOT", "").strip()
    match = re.search(r"/folders/([\w-]+)", root, re.ASCII)
    root = match.group(1) if match else root
    if not re.fullmatch(r"[A-Za-z0-9_-]+", root):
        raise ValueError("請在 tools/.env 設定 SOGAVKG_DRIVE_ROOT 為 Drive 根資料夾網址或 ID。")
    return root


def start_scan():
    session, root, credential_name = open_drive(configured_root())
    with session:
        folders, files, warnings = scan_drive(session, root)
    scan = {"id": uuid.uuid4().hex[:12], "root": root, "credential_name": credential_name,
            "folders": folders, "files": files, "warnings": warnings}
    listing = write_inventory(scan)
    print_tree(scan)
    print(f"\n清單：{listing}")
    print(f"建置：python tools/drive_auto_build.py --build {scan['id']}")


def exclude_existing_runs(scan, base_url, project_id, *, include_samples=False, auto_relations=False, unattended=False):
    scanned_ids = {item["id"] for item in scan["files"]}
    used_ids = set()
    matches = []
    for path in sorted((RUN_ROOT / "runs").glob("*.json")):
        run = json.loads(path.read_text(encoding="utf-8"))
        if run["base_url"] != base_url or run["project_id"] != project_id:
            continue
        matched_ids, pending_ids = set(), set()
        for batch in run["batches"]:
            batch_ids = {item["id"] for item in batch["files"]} & scanned_ids
            matched_ids.update(batch_ids)
            if batch["status"] not in DONE_STATUSES:
                pending_ids.update(batch_ids)
        if matched_ids:
            used_ids.update(matched_ids)
            matches.append((path.stem, len(matched_ids - pending_ids), len(pending_ids)))

    scan["files"] = [item for item in scan["files"] if item["id"] not in used_ids]
    if not matches:
        return False, False
    mode = " --unattended" if unattended else " --auto-relations" if auto_relations else ""
    suffix = mode + (" --include-samples" if include_samples else "")
    print(f"這次掃描有 {len(used_ids)} 份檔案已排入此專案的既有建置：")
    for run_id, published, pending in matches:
        print(f"  {run_id}｜已完成 {published} 份｜待完成 {pending} 份")
        if pending:
            print(f"    續跑：python tools/drive_auto_build.py --resume {run_id}{suffix}")
    return True, any(pending for _, _, pending in matches)


def main():
    parser = argparse.ArgumentParser(description="先掃描 Google Drive，再按第一層資料夾批次建置 CSV 與 XLSX。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", metavar="SCAN_ID", help="根據掃描清單選擇分類並開始建置")
    mode.add_argument("--resume", metavar="RUN_ID", help="接續已保存的建置")
    parser.add_argument("--include-samples", action="store_true", help="建置時允許把少量樣本值交給 AI")
    parser.add_argument("--auto-relations", action="store_true", help="略過 AI 整理建議，只自動建立通過驗證的關聯")
    parser.add_argument("--relations-only", action="store_true", help="只分析已發布的 Mapping 並補關聯")
    parser.add_argument("--batch-size", type=int, metavar="N",
                        help=f"每批最多幾張表（1–20，預設 {BATCH_TABLES}）；續跑時只影響尚未分配的批次")
    parser.add_argument("--retry-skipped", action="store_true", help="續跑時把先前略過的檔案重新排入批次")
    execution = parser.add_mutually_exclusive_group()
    execution.add_argument("--unattended", action="store_true", help="建置所有分類或續跑，不等待人工確認")
    execution.add_argument("--interactive", action="store_true", help="續跑時可人工核對舊批次")
    args = parser.parse_args()
    if args.include_samples and not (args.build or args.resume):
        parser.error("--include-samples 請與 --build 或 --resume 一起使用。")
    if args.auto_relations and not (args.build or args.resume):
        parser.error("--auto-relations 請與 --build 或 --resume 一起使用。")
    if args.batch_size is not None and not 1 <= args.batch_size <= 20:
        parser.error("--batch-size 需介於 1 到 20。")
    if args.retry_skipped and not args.resume:
        parser.error("--retry-skipped 請與 --resume 一起使用。")
    if args.relations_only and not args.resume:
        parser.error("--relations-only 請與 --resume 一起使用。")
    if (args.unattended or args.interactive) and not (args.build or args.resume):
        parser.error("請與 --build 或 --resume 一起使用。")
    # Resolve the existing .env convention even when launched from tools/ or elsewhere.
    cwd = Path.cwd()
    try:
        os.chdir(TOOLS_DIR.parent)
        load_dotenv_files()
    finally:
        os.chdir(cwd)
    adopt_legacy_state()

    try:
        if not (args.build or args.resume):
            start_scan()
            return 0

        with build_lock():
            run_id = args.build or args.resume
            path = state_path("runs", run_id)
            if args.build:
                if path.exists():
                    raise ValueError(f"此掃描清單已開始建置。請使用 --resume {run_id}。")
                scan = load_state("scans", run_id)
                project_id = os.getenv("SOGAVKG_PROJECT_ID", "").strip()
                if not project_id:
                    raise ValueError("請設定 SOGAVKG_PROJECT_ID。")
                base_url = api_base_url()
                key = api_key_for(project_id)
                existing_files, pending_files = exclude_existing_runs(
                    scan, base_url, project_id, include_samples=args.include_samples, auto_relations=args.auto_relations,
                    unattended=args.unattended,
                )
                if existing_files and not any(not item["problem"] for item in scan["files"]):
                    print("這份掃描清單沒有可開始新建置的檔案。")
                    return 1 if pending_files else 0
                categories = choose_categories(scan, all_categories=args.unattended)
                if not categories:
                    return 0
                state = {"id": run_id, "project_id": project_id, "base_url": base_url,
                         "root_id": scan["root"]["id"], "credential_name": scan["credential_name"],
                         "include_samples": args.include_samples, "batch_size": args.batch_size or BATCH_TABLES,
                         "batches": plan_batches(scan, categories, args.batch_size or BATCH_TABLES)}
            else:
                state = load_state("runs", run_id)
                if os.getenv("SOGAVKG_PROJECT_ID", "").strip() != state["project_id"] or api_base_url() != state["base_url"]:
                    raise ValueError("目前設定的 SogaVKG 專案或網址和原執行不同。")
                key = api_key_for(state["project_id"])

            if args.batch_size:
                state["batch_size"] = args.batch_size
            if args.unattended or args.interactive:
                state["unattended"] = args.unattended
            if args.auto_relations or state.get("unattended"):
                state["build_mode"] = "auto_relations"
            if args.include_samples:
                state["include_samples"] = True
            url = urlsplit(state["base_url"])
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError("SOGAVKG_BASE_URL 必須是服務網址，不可含帳密、查詢參數或片段。")
            if args.relations_only:
                return run_relation_backfill(state, path, key, repeat=True)
            if args.retry_skipped:
                retry_skipped(state)
            repack_pending(state)
            if args.resume and all(batch["status"] in DONE_STATUSES for batch in state["batches"]):
                print("這個執行的資料表已全部發布。")
                if state.get("build_mode") == "auto_relations":
                    return run_relation_backfill(state, path, key)
                return 0
            session, _, _ = open_drive(state["root_id"], state["credential_name"])
            with session:
                atomic_write_json(path, state)
                return run_batches(state, path, session, key)
    except (ValueError, RuntimeError, OSError, EOFError) as error:
        print(display(error) or "輸入已結束。", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已停止。若已開始建置，使用原執行 ID 續跑。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
