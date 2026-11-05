"""
此程式碼負責將YAML映射轉換成AI看的說明文字
"""

from app.semantic.mapper import SemanticMapper


def build_schema_description(mapper: SemanticMapper, entity_alignments: list[dict] | None = None, mapping_relations: list[dict] | None = None) -> str:
    """
    把所有已載入的語義映射，轉成給 AI 看的純文字說明，
    讓 AI 知道有哪些 entity、property、relation 可以查詢。
    """
    lines = []

    for entity, mapping in mapper.mappings.items():
        label = mapping.get("label", entity)
        lines.append(f"## Entity: {entity}（顯示名稱：{label}；工具參數 entity 必須只填 {entity}）")
        description = str(mapping.get("description") or "").strip()
        if description:
            lines.append(f"語意描述：{description}")
        created_at = (mapping.get("metadata") or {}).get("created_at")
        if created_at:
            lines.append(f"概念節點建立時間（第一次加入此專案的 Mapping）：{created_at}")

        properties = mapping.get("properties", {})
        if properties:
            lines.append("屬性欄位（properties）：")
            for name, info in properties.items():
                prop_label = info.get("label", name)
                prop_type = info.get("type", "string")
                lines.append(f"  - {name}（{prop_label}, type={prop_type}）")

        relations = dict(mapping.get("relations", {}))
        for rule in mapping_relations or []:
            if rule["source_entity"] == entity:
                relations[rule["relation_name"]] = {
                    "label": f"{rule['relation_name']} (relation_id={rule.get('id', 'mapping-relation')})", "target": {"entity": rule["target_entity"]},
                }
        if relations:
            lines.append("Mapping 關係（可供圖譜展開與查詢 handoff 使用）：")
            for name, info in relations.items():
                rel_label = info.get("label", name)
                target_entity = info["target"]["entity"]
                lines.append(
                    f"  - {name}（{rel_label}, 關聯到 {target_entity}）"
                )

        lines.append("")  # 空行分隔

    if entity_alignments:
        lines.append("## 概念對應（不是資料列關係）")
        for alignment in entity_alignments:
            lines.append(
                f"  - {alignment['source_entity']} 與 {alignment['target_entity']} 是同一概念的不同來源版本"
                f"（{alignment['source_column']} = {alignment['target_column']}，{alignment['label']}）。"
                "需要比對個別資料時，使用此欄位規則；保留兩邊來源資料，不可自行覆寫衝突值。"
            )
        lines.append("")

    if mapping_relations:
        lines.append("## Mapping 關係（自適應 handoff）")
        lines.append("多步查詢時，先查詢持有使用者指定名稱或識別資訊的 Entity；後續步驟可沿下列 Mapping 關係正向或反向 handoff。關聯鍵可重複；若有多筆符合，應保留所有符合的目標資料。")
        for rule in mapping_relations:
            target_column = rule.get("target_column", "未設定")
            source_column = rule.get("source_column", "未設定")
            lines.append(
                f"  - relation_id={rule.get('id')}: 可雙向 handoff；"
                f"{rule['target_entity']}.{target_column} 可連到 {rule['source_entity']}.{source_column}，"
                f"反向亦可。關聯鍵若重複，保留所有符合的資料列。"
            )
        lines.append("")
    return "\n".join(lines)
