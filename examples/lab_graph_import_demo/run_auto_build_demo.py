"""Run the lab graph demo against a SogaVKG server using its external API."""

import base64
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
BASE_URL = os.environ["SOGAVKG_BASE_URL"].rstrip("/")
PROJECT_ID = os.environ["SOGAVKG_PROJECT_ID"]
API_KEY = os.environ["SOGAVKG_API_KEY"]
ENDPOINT = f"{BASE_URL}/api/v1/projects/{PROJECT_ID}/auto-build"


def upload_source(ref: str, filename: str) -> dict:
    path = HERE / filename
    return {
        "ref": ref,
        "name": f"實驗室 Demo · {path.stem}",
        "source_type": "uploaded_file",
        "filename": path.name,
        "file_base64": base64.b64encode(path.read_bytes()).decode("ascii"),
        "tables": [path.stem],
    }


def call_api(payload: dict) -> dict:
    request = Request(
        ENDPOINT,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=180) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code}: {detail}") from error
    except URLError as error:
        raise RuntimeError(f"無法連線到 SogaVKG：{error.reason}") from error


def retry_with_confirmed_relations(payload: dict, result: dict) -> dict:
    while result.get("status") == "review_required":
        candidates = result.get("relations_for_review", [])
        if not candidates:
            break
        plans = result.get("tables", [])
        details = {}
        for plan in plans:
            details.update({item["candidate_id"]: item for item in plan.get("relation_candidates", [])})
        confirmed = []
        print("\nAI 找到下列可能關聯，請確認後才發布：")
        for relation in candidates:
            candidate_id = relation["candidate_id"]
            detail = details.get(candidate_id, {})
            print(
                f"- {relation.get('table')}.{detail.get('source_column')} -> "
                f"{detail.get('target_entity') or detail.get('target_table')}.{detail.get('target_column')} "
                f"(目標唯一鍵={detail.get('target_column_is_primary_key')})"
            )
            if input("  確認此關聯？[y/N] ").strip().lower() == "y":
                confirmed.append(candidate_id)
        if not confirmed:
            print("未確認關聯；Mapping 尚未發布。")
            return result

        sources_by_ref = {source["ref"]: source for source in payload["sources"]}
        retry_sources = []
        for saved in result.get("sources", []):
            original = sources_by_ref[saved["ref"]]
            registered_tables = saved.get("tables") or []
            if registered_tables and isinstance(registered_tables[0], dict):
                for table_source in registered_tables:
                    retry_sources.append({
                        "ref": f"{saved['ref']}:{table_source['table']}",
                        "source_id": table_source["source_id"],
                        "tables": [table_source["table"]],
                    })
            elif saved.get("source_id"):
                retry_sources.append({
                    "ref": saved["ref"], "source_id": saved["source_id"],
                    "tables": original["tables"],
                })
        payload = {
            "sources": retry_sources,
            "include_samples": payload.get("include_samples", True),
            "confirmed_relation_ids": confirmed,
        }
        result = call_api(payload)
        print(f"重試結果：{result.get('status')}")
    return result


def run_stage(title: str, sources: list[dict]) -> dict:
    print(f"\n=== {title} ===")
    result = call_api({"sources": sources, "include_samples": True})
    print(f"第一次回應：{result.get('status')}")
    if result.get("status") == "changes_required":
        print(json.dumps(result.get("required_changes", []), ensure_ascii=False, indent=2))
        return result
    result = retry_with_confirmed_relations({"sources": sources, "include_samples": True}, result)
    print(json.dumps({key: result.get(key) for key in ("status", "entities", "mapping_version", "job_id", "notice")}, ensure_ascii=False, indent=2))
    return result


def main() -> None:
    initial = run_stage("第一批：設備 + 維護工單", [
        upload_source("assets", "Assets.csv"),
        upload_source("maintenance", "MaintenanceTickets.csv"),
    ])
    if initial.get("status") != "published":
        print("第一批尚未發布。請先依回應處理，再重跑腳本或手動呼叫 API。")
        return

    run_stage("第二批：加入新校正紀錄表，連回既有設備 Mapping", [
        upload_source("calibrations", "CalibrationRecords.csv"),
    ])


if __name__ == "__main__":
    main()
