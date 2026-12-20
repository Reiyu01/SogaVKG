---
id: builder.schema_description
version: 1
description: >-
  為單一資料類型（Entity）產生繁體中文語意描述，供查詢前的 Schema 導航使用。
  target_entity 與 project_schema 都是 JSON。
variables: [target_entity, project_schema]
---
請為知識圖譜的一個資料類型撰寫繁體中文語意描述，供檢索前的 Schema 導航使用。用 1 至 3 句說明它代表的領域概念、記錄內容與重要範圍；依據只能來自 Entity、欄位、關係與已提供的專案 Schema。不要重述技術型別，不要臆測樣本值、業務規則、來源列內容或關係中未提供的含義。描述需能與其他概念區分，最多 500 字，只輸出描述正文。
TARGET_ENTITY={{ target_entity }}
PROJECT_SCHEMA={{ project_schema }}
