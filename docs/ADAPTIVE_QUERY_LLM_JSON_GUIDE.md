# 自適應 AI 查詢：LLM 工具 JSON 格式與範例

本文件說明 AI 查詢時，LLM 如何透過工具呼叫提出資料查詢步驟。它描述的是目前程式的實際格式，不是 SQL，也不是一次產生完整多步計畫的 JSON。

## 一、查詢流程概觀

LLM 每次只提出一個下一步，後端驗證並執行後，再把安全摘要交回 LLM。LLM 依摘要決定是否繼續 handoff，或呼叫完成工具。

```text
使用者問題
    ↓
LLM 呼叫 propose_next_query_step（一次一個 step）
    ↓
後端依 Mapping 驗證、執行查詢並回傳摘要
    ↓
LLM 判斷：需要跨 Entity 查詢 → 再提出下一步
          已足以回答       → 呼叫 finish_adaptive_query
```

LLM 不會自行產生 SQL，也不會拿到 handoff 的原始鍵值集合。來源表、實際資料庫欄位、關聯鍵和值由後端依 Mapping 解析和執行。

## 二、工具格式

### 1. 提出一個查詢步驟

工具名稱：`propose_next_query_step`

其 `arguments` 是一個 JSON 物件：

```json
{
  "id": "step1",
  "entity": "Assets",
  "operation": "records",
  "fields": ["asset_code", "name"],
  "filters": [
    {
      "field": "name",
      "operator": "LIKE",
      "value": "高階光達感測器"
    }
  ]
}
```

| 欄位 | 必要 | 意義與限制 |
|---|---:|---|
| `id` | 是（工具 schema） | 模型可提供任意字串，但目前伺服器會忽略它，改用 `step-1`、`step-2` 等 ID。後續 handoff 必須引用執行摘要中的伺服器 ID。 |
| `entity` | 是 | Mapping 中的 Entity 名稱。必須使用 schema 提供的名稱，而不是資料表名稱或顯示文字以外的別名。 |
| `operation` | 是 | `records` 回傳欄位資料；`count` 計算符合條件的有效紀錄總數；`group_count` 依前一步 Mapping 關係，計算每筆前置資料各自關聯的目標紀錄數。 |
| `fields` | 否 | 要回傳的 Mapping property 名稱陣列。不是來源資料表欄位名稱。省略或空陣列時，後端預設使用該 Entity 的全部 Mapping properties。`count` 不需要輸出欄位；`group_count` 的結果列會顯示前一步選取的欄位及 `related_count`。 |
| `filters` | 否 | 篩選條件陣列；省略等同 `[]`。每個條件的 `field` 必須是該 Entity 的 Mapping property 名稱。 |
| `input` | 否 | 只有後續步驟（handoff）需要；第一步不可填。格式見下方。 |

目前支援的 filter operator：

| Operator | 意義 | `value` 範例 |
|---|---|---|
| `=` | 相等 | `"open"` |
| `!=` | 不相等 | `"resolved"` |
| `IN` | 符合任一值 | `["open", "in_progress"]` |
| `LIKE` | 不區分大小寫的包含搜尋 | `"%ESP32-CAM%"` 或 `"ESP32-CAM"` |
| `>`、`>=`、`<`、`<=` | 數值或日期等比較 | `100`、`"2026-04-01"` |

`LIKE` 的 `%` 可用於表示包含式搜尋；目前實作會將它視為搜尋字串的一部分提示並做包含比對。請不要使用 SQL 函式或自行提供 SQL 片段。

### 2. handoff 的 `input`

第二步以後必須提供 `input`，讓後端知道要沿哪個 Mapping 關係延續：

```json
"input": {
  "from_step": "step-1",
  "relation_id": "mapping:MaintenanceTickets:related_to"
}
```

| 欄位 | 意義 |
|---|---|
| `from_step` | 前一個已執行步驟的伺服器 step ID，從 executor 摘要的 `step_id` 複製；不是模型原先提供的 `id`。 |
| `relation_id` | schema 中列出的 Mapping relation ID，必須逐字使用。 |

後端會依 relation 定義決定正向或反向關聯及兩側 key。不要在 JSON 自行傳入資料庫欄位、key 值或 `keys` 清單。

### 3. 完成回答

工具名稱：`finish_adaptive_query`

當最後結果已足以回答原問題時，LLM 呼叫：

```json
{
  "answer": "共有 42 筆符合條件的資料。"
}
```

`answer` 必須是自然語言字串。需要先成功執行至少一個查詢步驟，才能完成資料查詢回答。一般非資料問題則可直接用聊天文字回答，不需要查詢工具。

## 三、常見情境範例

以下 Entity、property 與 relation ID 是示範值；實際查詢時必須改用該專案 Mapping schema 中提供的名稱。範例中的 JSON 是每次工具呼叫的 `arguments`，不是完整 Chat Completions HTTP request。

### 情境 1：單一 Entity 查詢紀錄

使用者：「有哪些狀態為 open 的維護工單？」

LLM 第一次呼叫 `propose_next_query_step`：

```json
{
  "id": "任意值即可，後端會覆寫",
  "entity": "MaintenanceTickets",
  "operation": "records",
  "fields": ["ticket_no", "asset_name", "priority", "status"],
  "filters": [
    {"field": "status", "operator": "=", "value": "open"}
  ]
}
```

若這個結果已回答問題，LLM 接著呼叫 `finish_adaptive_query`：

```json
{"answer": "找到符合條件的 open 維護工單，詳情如下。"}
```

### 情境 2：不帶篩選條件，列出某 Entity

使用者：「列出 iAI 檔案管理列表。」

```json
{
  "id": "step1",
  "entity": "iAI檔案管理列表",
  "operation": "records",
  "fields": ["project_id", "name", "分類"]
}
```

未提供 `filters` 等同沒有條件。實際可用 property 必須以該 Entity 的 Mapping 為準；若欄位不存在，驗證會拒絕這個步驟。

### 情境 3：精確計數

使用者：「iAI 檔案管理列表共有幾筆資料？」

```json
{
  "id": "step1",
  "entity": "iAI檔案管理列表",
  "operation": "count",
  "filters": []
}
```

若要只計算特定分類，可以加 Mapping property 篩選：

```json
{
  "id": "step1",
  "entity": "iAI檔案管理列表",
  "operation": "count",
  "filters": [
    {"field": "分類", "operator": "=", "value": "使用系統"}
  ]
}
```

Count 是終止操作，不可在它之後再接另一個查詢步驟。SQLite／PostgreSQL 會在來源端執行 `COUNT(*)`；Google Sheets 等沒有 SQL count 能力的來源會由 adapter 讀取資料後計數。此數字代表符合條件且 Mapping 主鍵非空的紀錄，不一定等於試算表中所有非空白列。

完成工具範例：

```json
{"answer": "iAI 檔案管理列表共有 42 筆有效資料。"}
```

### 情境 4：每筆 A 資料各自關聯幾筆 B

使用者：「A 表每筆資料各有幾筆 B 明細？」

第一步查詢 A，選擇要在最終統計表中顯示的欄位：

```json
{
  "id": "step1",
  "entity": "A",
  "operation": "records",
  "fields": ["id", "name"]
}
```

假設 Mapping 在 B Entity 上定義了指回 A 的關係（例如 B 的 `a_id` 對應 A 的 `id`），relation ID 為 `mapping:B:a_relation`；後端摘要提供 `step_id: "step-1"` 後，第二步由 LLM 提出：

```json
{
  "id": "step2",
  "entity": "B",
  "operation": "group_count",
  "filters": [],
  "input": {
    "from_step": "step-1",
    "relation_id": "mapping:B:a_relation"
  }
}
```

`group_count` 不接受模型自訂的資料庫 `group_by` 欄位；分組鍵由後端從 Mapping relation 推導。結果是 A 的欄位加上 `related_count`，例如：

```json
{
  "data": [
    {"id": 1, "name": "Sensor", "related_count": 3},
    {"id": 2, "name": "Camera", "related_count": 5},
    {"id": 3, "name": "Pump", "related_count": 0}
  ],
  "count": 3,
  "aggregation": {
    "operation": "group_count",
    "value": 3,
    "exact": true,
    "total_related_count": 8
  }
}
```

若只問「Sensor 關聯 B 總共有幾筆」，用單筆 `count` handoff 即可；`group_count` 是針對多筆 A 各自產生一個數字。

### 情境 5：跨 Entity／跨來源兩步查詢

使用者：「高階光達感測器有哪些維護工單？」

假設 `Assets` 有 `name`、`asset_code` properties，`MaintenanceTickets` 有工單資訊，而 Mapping schema 列出 relation `mapping:MaintenanceTickets:related_to`，其關聯鍵可讓查詢由 Assets 反向找到 MaintenanceTickets。

第一步先查持有名稱的 Entity：

```json
{
  "id": "step1",
  "entity": "Assets",
  "operation": "records",
  "fields": ["asset_code", "name"],
  "filters": [
    {"field": "name", "operator": "LIKE", "value": "高階光達感測器"}
  ]
}
```

假設後端執行後的摘要提供 `step_id` 為 `step-1`，且結果中包含符合資料。LLM 再提出第二步，引用該摘要 ID 與 Mapping relation：

```json
{
  "id": "step2",
  "entity": "MaintenanceTickets",
  "operation": "records",
  "fields": ["ticket_no", "asset_code", "issue_type", "priority", "status"],
  "filters": [],
  "input": {
    "from_step": "step-1",
    "relation_id": "mapping:MaintenanceTickets:related_to"
  }
}
```

第二步的實際 asset code handoff 值由後端保存在 session 中並套用到 MaintenanceTickets 查詢；LLM 不需要、也不應把那些 key 值直接複製到 `input`。第二步結果足以回答後，LLM 呼叫 `finish_adaptive_query`。

### 情境 6：多條件查詢

使用者：「找出 2026 年 4 月 1 日後仍未解決的 critical 工單。」

```json
{
  "id": "step1",
  "entity": "MaintenanceTickets",
  "operation": "records",
  "fields": ["ticket_no", "priority", "status", "reported_at"],
  "filters": [
    {"field": "reported_at", "operator": ">=", "value": "2026-04-01"},
    {"field": "priority", "operator": "=", "value": "critical"},
    {"field": "status", "operator": "!=", "value": "resolved"}
  ]
}
```

不同 filter 會以 AND 條件套用。每個 `field` 都必須是 `MaintenanceTickets` 的 Mapping property。

### 情境 7：IN 多值篩選

使用者：「列出 open 或 in_progress 的工單。」

```json
{
  "id": "step1",
  "entity": "MaintenanceTickets",
  "operation": "records",
  "fields": ["ticket_no", "status"],
  "filters": [
    {"field": "status", "operator": "IN", "value": ["open", "in_progress"]}
  ]
}
```

### 情境 8：反向關聯，從一筆資料找多個關聯實例

使用者：「UCL 的 record_id 184 關聯到哪些 iAI 項目？」

第一步查 UCL：

```json
{
  "id": "step1",
  "entity": "UCL入口指引",
  "operation": "records",
  "fields": ["record_id", "名稱"],
  "filters": [
    {"field": "record_id", "operator": "=", "value": 184}
  ]
}
```

假設 Mapping relation ID 是 `mapping:UCL入口指引:iai_items`，下一步查目標 Entity：

```json
{
  "id": "step2",
  "entity": "iAI檔案管理列表",
  "operation": "records",
  "fields": ["project_id", "名稱", "連結網址"],
  "filters": [],
  "input": {
    "from_step": "step-1",
    "relation_id": "mapping:UCL入口指引:iai_items"
  }
}
```

若多筆目標資料具有相同的對應 key，relation handoff 可返回多筆相關實例，而非只挑第一筆。

## 四、錯誤或不建議的 JSON

### 錯誤：使用來源資料表欄位名，而非 Mapping property

```json
{
  "id": "step1",
  "entity": "MaintenanceTickets",
  "operation": "records",
  "filters": [
    {"field": "maintenance_tickets.status", "operator": "=", "value": "open"}
  ]
}
```

`field` 應使用 schema 列出的 property，例如 `status`，不能加資料表前綴或猜測實體欄位名。

### 錯誤：自創 operator

```json
{"field": "status", "operator": "contains", "value": "open"}
```

`contains` 不在允許清單；使用 `LIKE`。

### 錯誤：handoff 使用模型自訂 ID 或沒有 relation

```json
{
  "id": "step2",
  "entity": "MaintenanceTickets",
  "operation": "records",
  "input": {
    "from_step": "step2",
    "relation_id": "related_to"
  }
}
```

`from_step` 必須是前一步 executor 摘要回傳的 ID（例如 `step-1`）；`relation_id` 必須是完整 Mapping relation ID（例如 `mapping:MaintenanceTickets:related_to`）。

### 不建議：用 records 取回資料再自行數列數

```json
{
  "id": "step1",
  "entity": "iAI檔案管理列表",
  "operation": "records",
  "fields": ["project_id"]
}
```

若使用者問「共有幾筆」，應改用 `"operation": "count"`。`records` 受每步輸出限制，不適合用來計算全體總數。

## 五、LLM 工具 JSON 與 API 回應 JSON 的差別

LLM 的工具參數只表達「下一個查詢步驟」或「最終自然語言回答」。它不是 `/query/ask` 的 HTTP request body，也不是一次性的完整計畫。

後端把每個已執行步驟累積到最終 API 回應的 `translated_query.steps`。例如跨來源查詢完成後，概念上會是：

```json
{
  "success": true,
  "type": "query",
  "reply": "找到符合條件的維護工單。",
  "result": {
    "data": [
      {"ticket_no": "MT-2026-003", "asset_code": "UCL-SEN-001", "status": "open"}
    ],
    "count": 1,
    "lineage": {}
  },
  "translated_query": {
    "steps": [
      {
        "id": "step-1",
        "entity": "Assets",
        "operation": "records",
        "fields": ["asset_code", "name"],
        "filters": [{"field": "name", "operator": "LIKE", "value": "高階光達感測器"}]
      },
      {
        "id": "step-2",
        "entity": "MaintenanceTickets",
        "operation": "records",
        "fields": ["ticket_no", "asset_code", "status"],
        "filters": [],
        "input": {
          "from_step": "step-1",
          "relation_id": "mapping:MaintenanceTickets:related_to"
        }
      }
    ]
  },
  "adaptive_summaries": []
}
```

Count 結果會有 aggregate，而不是列資料：

```json
{
  "result": {
    "data": [],
    "count": 42,
    "aggregation": {"operation": "row_count", "value": 42, "exact": true},
    "lineage": {}
  }
}
```

## 六、目前執行限制摘要

- 每個工具呼叫只提出一個查詢步驟；LLM 根據執行摘要逐步決定下一步。
- 最多執行 5 個查詢步驟；`count` 和 `group_count` 必須是最後一步。`group_count` 必須沿 Mapping relation handoff，且前一步需為 `records`。
- 第一個步驟不可帶 `input`；後續步驟必須帶有效 Mapping relation handoff。
- Entity、property、relation ID 必須取自目前專案 schema，不可自行猜測。
- 一般記錄查詢有每步輸出筆數上限；總計數使用 `count`，逐筆關聯計數使用 `group_count`，不必下載所有 B 明細列。
- executor 摘要包含步驟 ID、Entity、來源、結果筆數與可用關係；原始 handoff keys 保存在後端，不會放入摘要供 LLM 操作。
