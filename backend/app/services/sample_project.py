"""Definition of the one-click sample project: a small campus asset database with ready-made mappings."""
from typing import Any

from app.core.config import BACKEND_ROOT

SAMPLE_DATABASE = BACKEND_ROOT / "data" / "demo_campus_assets.db"
SAMPLE_NAME = "校園資產管理（範例）"
SAMPLE_DESCRIPTION = "範例資料：校內設備、存放位置、分類、借用與維修紀錄。可以直接探索圖譜或試問 AI，熟悉後再接上自己的資料。"


def _entity(entity: str, label: str, table: str, description: str, display: str,
            properties: list[tuple[str, str, str]], relations: dict[str, tuple[str, str, str]] | None = None) -> dict[str, Any]:
    return {
        "entity": entity,
        "label": label,
        "description": description,
        "source": {"node_label": entity},
        "ingestion": {"source_type": "sqlite", "source_table": table, "primary_key": "id"},
        "properties": {name: {"column": name, "type": kind, "label": prop_label, "vocabulary_index": False}
                       for name, kind, prop_label in properties},
        "display_property": display,
        "relations": {
            name: {
                "label": rel_label, "relationship_type": f"HAS_{target.upper()}",
                "ingestion": {"foreign_key": foreign_key, "target_key": "id"},
                "target": {"entity": target}, "display": {"property": "name"},
            }
            for name, (target, foreign_key, rel_label) in (relations or {}).items()
        },
    }


SAMPLE_MAPPINGS: list[dict[str, Any]] = [
    _entity("Location", "存放位置", "locations", "校內實驗室、教室與資訊中心等設備存放地點。", "name", [
        ("id", "number", "編號"), ("building", "string", "大樓"), ("room", "string", "教室"),
        ("name", "string", "名稱"), ("manager", "string", "管理人"),
    ]),
    _entity("Category", "設備分類", "categories", "設備的類別，例如感測器、網路、運算與多媒體。", "name", [
        ("id", "number", "編號"), ("name", "string", "名稱"), ("description", "string", "說明"),
    ]),
    _entity("Asset", "設備", "assets", "學校擁有的設備，包含狀態（可借用、借出、維修中、報廢）、數量與購買日期。", "name", [
        ("id", "number", "編號"), ("asset_code", "string", "財產編號"), ("name", "string", "名稱"),
        ("brand", "string", "品牌"), ("model", "string", "型號"), ("quantity", "number", "數量"),
        ("status", "string", "狀態"), ("purchase_date", "string", "購買日期"),
        ("category_id", "number", "分類編號"), ("location_id", "number", "位置編號"), ("note", "string", "備註"),
    ], {"category": ("Category", "category_id", "屬於分類"), "location": ("Location", "location_id", "存放於")}),
    _entity("BorrowRecord", "借用紀錄", "borrow_records", "設備借用紀錄，包含借用人、單位、借出與歸還時間。", "borrower_name", [
        ("id", "number", "編號"), ("asset_id", "number", "設備編號"), ("borrower_name", "string", "借用人"),
        ("borrower_department", "string", "借用單位"), ("borrowed_at", "string", "借出時間"),
        ("due_at", "string", "應歸還時間"), ("returned_at", "string", "歸還時間"), ("purpose", "string", "用途"),
    ], {"asset": ("Asset", "asset_id", "借用設備")}),
    _entity("MaintenanceRecord", "維修紀錄", "maintenance_records", "設備維修紀錄，包含報修時間、廠商、費用與處理狀態。", "description", [
        ("id", "number", "編號"), ("asset_id", "number", "設備編號"), ("reported_at", "string", "報修時間"),
        ("completed_at", "string", "完成時間"), ("vendor", "string", "廠商"), ("cost", "number", "費用"),
        ("status", "string", "狀態"), ("description", "string", "問題描述"),
    ], {"asset": ("Asset", "asset_id", "維修設備")}),
]
