# Schema 導航與向量檢索

## 查詢流程

1. 使用者送出問題。後端只取最近少量對話作為指代脈絡，將問題送到已設定的 Embedding 服務。
2. 以 `project_id` 限定搜尋範圍，在平台自己的 SQLite 狀態資料庫內比對 Mapping Schema 向量；Entity 名稱和中文名稱也會參與詞彙比對。
3. 把相關 Entity 的欄位、description、Mapping 關係與概念對齊送給 LLM。沒有把所有專案 Schema 一次塞進提示詞。
4. 如果模型需要目前未提供的 Schema，它可以呼叫 `search_schema`。工具只在後端綁定的同一專案內做向量檢索，並回傳 canonical Mapping Schema。
5. 模型使用既有的 `search_records`、`count_records`、`group_count_records` 等唯讀工具查詢來源資料。多跳時由模型把前一步查到的關聯值帶入下一個查詢。

第一次向量索引在 Mapping 發布後排入背景更新。若服務重啟、索引尚未完成或 Mapping 以其他路徑修改，第一次查詢會增量補齊或更新索引。Embedding 服務未設定或暫時不可用時，系統回退到 Mapping 名稱、欄位與 description 的詞彙檢索；查詢仍可執行。

## Embedding 環境變數

在後端環境設定 OpenAI 相容的 Embedding 服務：

```dotenv
MY_EMBEDDING_BASE_URL=https://embedding.example/v1
MY_EMBEDDING_MODEL=your-embedding-model
MY_EMBEDDING_API_KEY=your-embedding-key
```

`MY_EMBEDDING_API_KEY` 若服務不需要金鑰可留空。`MY_EMBEDDING_BASE_URL` 與 `MY_EMBEDDING_MODEL` 未設定時使用詞彙檢索。

## 向量索引內容與範圍

每個專案、每個 Entity 儲存一筆向量。文件內容由 Mapping YAML 產生，包含 Entity 名稱與顯示名稱、description、語意欄位名稱／標籤／型別，以及關係和概念對齊。索引記錄 Embedding 模型名稱與文件指紋，Mapping 或模型改變時只更新受影響的 Entity；刪除的 Entity 會從該專案索引移除。

索引不包含來源資料列、樣本值、資料庫密碼、API Token 或來源憑證。設定 Embedding 服務後，上述 Mapping Schema 文字會送到該服務產生向量；請使用組織核准的 Embedding endpoint。

## Entity description 範例

```yaml
entity: MaintenanceTickets
label: 維護工單
description: 記錄實驗室設備的故障、校正與維修工作，包含工單狀態、優先級、負責團隊和處理說明。可透過資產代碼關聯到 Assets。
properties:
  ticket_no:
    column: ticket_no
    label: 工單編號
    type: string
  asset_code:
    column: asset_code
    label: 資產代碼
    type: string
```

description 可在資料導入建議中取得，也可在 Mapping 設定或既有資料類型編輯時自行修改，或按「由 AI 生成」取得草稿。AI 輸出仍由使用者檢查及保存。

## ReAct Schema 搜尋工具格式

LLM 需要其他資料類型時可呼叫：

```json
{
  "query": "實驗室資產的維修工單與檢驗紀錄",
  "limit": 5
}
```

`query` 是自然語言概念、欄位或關係描述；`limit` 為 1–10。工具不接受 `project_id`，以免模型改查其他專案；伺服器端使用目前已授權的專案範圍。

