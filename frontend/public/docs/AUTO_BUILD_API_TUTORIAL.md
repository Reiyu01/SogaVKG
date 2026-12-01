# Auto-build API 使用教學

這支 API 讓外部系統把資料來源交給 SogaVKG 分析，依結果建立資料 Mapping 並發布。它不會修改 PostgreSQL、SQLite 或 Google 試算表中的原始資料，也不會替資料庫新增欄位。

## 呼叫前準備

1. 在左側「API 整合」選擇要建置的專案。
2. 建立 API Key，勾選「資料導入與自動建置（`ingestion:write`）」權限。
3. 準備可由 SogaVKG 後端連線的資料來源與資料表名稱。
4. 在 API 整合頁的「呼叫方式」查看目前專案的 Project ID、已保存來源的 Source ID 和呼叫範例。

請將 API Key 和資料庫密碼保存於環境變數或 Secret Manager，不要寫進程式碼、文件或 Git。正式環境使用 HTTPS。

終端機呼叫時先設定 SogaVKG 網址、Project ID 和 API Key。若從 API 整合頁複製已代入 Project ID 的完整網址，也可以直接使用該網址。

```bash
export BASE_URL="https://your-sogavkg-host"
export PROJECT_ID="從 API 整合頁取得的專案 ID"
read -rsp "Auto-build API Key: " SOGAVKG_API_KEY
export SOGAVKG_API_KEY
echo
```

## 網址與請求格式

```text
POST {BASE_URL}/api/v1/projects/{PROJECT_ID}/auto-build
Authorization: Bearer <API_KEY>
Content-Type: application/json
```

```json
{
  "sources": [
    {
      "ref": "lab-db",
      "name": "實驗室資料庫",
      "source_type": "postgresql",
      "config": {
        "host": "db.example.internal",
        "port": 5432,
        "database": "lab",
        "username": "vkg_app",
        "password": "由呼叫端安全提供"
      },
      "tables": ["assets", "maintenance_tickets"]
    }
  ],
  "include_samples": false,
  "confirmed_relation_ids": []
}
```

## 參數說明

| 參數 | 必要性 | 意義與限制 |
|---|---:|---|
| `PROJECT_ID` | 必填 | URL 中的專案 ID。API Key 必須綁定此專案並有 `ingestion:write` 權限。API 整合頁選好專案後會自動代入呼叫網址。 |
| `sources` | 必填 | 本次要處理的來源清單，至少 1 個、最多 20 個來源；整個請求合計最多 20 張表。 |
| `sources[].ref` | 必填 | 本次請求內的來源代號，長度 1–80 字元且不可重複。用於對照回應，不是 Project ID 或 Source ID。 |
| `sources[].source_id` | 選填 | 已保存的 SogaVKG 來源設定 ID。來源必須屬於 URL 指定的專案且已啟用。提供後重用連線與憑證，不必再傳 `name`、`source_type` 或 `config`。 |
| `sources[].name` | 新資料庫來源必填；上傳檔選填 | SogaVKG 中顯示的來源名稱，最多 120 字元。上傳檔未提供時會使用檔名；使用既有 `source_id` 時省略。 |
| `sources[].source_type` | 新來源必填 | `postgresql`、`sqlite`、`google_sheets`、`http_json` 或 `uploaded_file`。 |
| `sources[].config` | 新連線必填 | 來源連線設定，欄位依類型而異。密碼或 Google Service Account 憑證會加密保存。 |
| `sources[].tables` | 必填 | 本次要分析的資料表名稱。資料庫填 table 名；Google 試算表和 XLSX 填工作表名稱；CSV／TSV 填檔名（不含副檔名）。每個來源至少一張表。 |
| `sources[].filename` | 上傳檔必填 | 原始檔名，支援 CSV、TSV、XLSX。 |
| `sources[].file_base64` | 上傳檔必填 | 檔案 bytes 的標準 Base64 字串。單檔最多 20 MB，單次上傳合計最多 50 MB。 |
| `include_samples` | 選填，預設 `false` | `false` 時樣本值不送給 LLM，回應也不含樣本預覽；`true` 時少量樣本值會送給 LLM，回應也可能包含樣本值。即使為 `false`，後端仍會用有限樣本計算關聯候選。 |
| `build_mode` | 選填，預設 `full` | `auto_relations` 略過 AI 整理建議，由系統建立基本 Mapping，AI 只判斷關聯。通過完整鍵值驗證的關聯會自動發布，無須填 `confirmed_relation_ids`。 |
| `confirmed_relation_ids` | 選填，預設 `[]` | 放入先前 `review_required` 回應中，經使用者確認的 `candidate_id`。資料庫已宣告的外鍵會自動建立，不需放入。最多 100 個。 |

### 來源連線設定

PostgreSQL 的 `config` 需要 `host`、`database`、`username`，`port` 通常為 `5432`，並提供 `password` 或伺服器環境變數名稱 `credential_ref`。`host` 必須是 SogaVKG 後端能連到的位址；若資料庫與後端在同一台主機，可使用後端環境中的 `127.0.0.1`。

HTTP JSON API 使用 `source_type: "http_json"`。`config` 需提供公開 HTTPS `base_url`、`auth_type`、`resources`。每個 resource 含 `name`、`path`、`records_path`，以及可選的 `pagination`、`params`、`filter_params`。Bearer 憑證放在 `api_credential: {"token":"..."}`；API Key 放在 `api_credential: {"api_key":"..."}` 並可用 `api_key_header` 指定標頭；Basic 使用 `api_credential: {"username":"...","password":"..."}`。憑證會加密保存，不要放在固定查詢參數或 Mapping 中。只允許公開 HTTPS GET，端點路徑不得離開 Base URL 主機。

```json
{
  "ref": "asset-api",
  "name": "資產 API",
  "source_type": "http_json",
  "config": {
    "base_url": "https://api.example.com",
    "auth_type": "bearer",
    "api_credential": {"token": "由呼叫端安全載入"},
    "resources": [{
      "name": "assets",
      "path": "/v1/assets",
      "records_path": "data.items",
      "pagination": {"type": "offset", "page_size": 100, "max_pages": 20},
      "filter_params": {"asset_code": "code"}
    }]
  },
  "tables": ["assets"]
}
```

SQLite 使用 `{"path":"後端可讀取的資料庫檔案路徑"}`。

Google 試算表使用 `spreadsheet_id`，並提供 `service_account_json` 或 `credential_ref`。可使用 `credential_source_id` 共用同專案已保存的 Google 憑證來源。

檔案上傳使用 `source_type: "uploaded_file"`、`filename` 和 `file_base64`，不需要 `config`。例如在 Linux 對 CSV 編碼：

```bash
FILE_BASE64="$(base64 -w 0 inspections.csv)"
```

## 範例一：直接提供新的 PostgreSQL 連線

```bash
read -rsp "PostgreSQL password: " PG_PASSWORD
echo

curl -sS -X POST "$BASE_URL/api/v1/projects/$PROJECT_ID/auto-build" \
  -H "Authorization: Bearer $SOGAVKG_API_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"sources\":[{\"ref\":\"lab-db\",\"name\":\"實驗室資料庫\",\"source_type\":\"postgresql\",\"config\":{\"host\":\"db.example.internal\",\"port\":5432,\"database\":\"lab\",\"username\":\"vkg_app\",\"password\":\"$PG_PASSWORD\"},\"tables\":[\"assets\",\"maintenance_tickets\"]}],\"include_samples\":false}"

unset PG_PASSWORD
```

省略 `source_id` 會新增一筆 SogaVKG 來源設定。回應中的 `sources[].source_id` 可在後續重試時使用。

## 範例二：使用已保存來源，只建置新增的一張表

`source_id` 是 SogaVKG 來源設定 ID，不是資料庫名稱或 Project ID。可在 API 整合頁所選專案的來源清單查看。若前兩張表已建置、現在只加入第三張表，`tables` 只放新表，避免重新處理已發布的表：

```bash
curl -sS -X POST "$BASE_URL/api/v1/projects/$PROJECT_ID/auto-build" \
  -H "Authorization: Bearer $SOGAVKG_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"sources":[{"ref":"inspection-table","source_id":"SOURCE_ID","tables":["demo_inspections"]}],"include_samples":false}'
```

LLM 會參考本次選取資料表的欄位與剖析結果、專案既有 Mapping 摘要，以及後端算出的關聯候選。LLM 不會直接連線查詢或讀取整張圖譜。關聯候選會比較資料庫宣告的外鍵及有限樣本；探索時可能讀取既有 Mapping 對應來源的投影資料，每張目標表最多取 20 筆樣本。這只用於判斷候選，不會重新產生或發布所有既有表的 Mapping。

### 略過整理建議並自動建立關聯

在原本的 Auto-build JSON 最外層加入 `"build_mode": "auto_relations"`。例如：

```json
{
  "build_mode": "auto_relations",
  "sources": [
    {"ref": "inspections", "source_id": "SOURCE_ID", "tables": ["demo_inspections"]}
  ]
}
```

系統先驗證來源的單欄主鍵。CSV、XLSX、SQLite、PostgreSQL 或 Google 試算表若缺少可用的主鍵，系統會保存唯讀快照並產生 `platform_id`（如有同名欄位，會使用其他名稱）。原始檔案及資料庫內容保持原樣。接著依表名和欄名產生基本 Mapping，再由 AI 判斷候選關聯。目標必須是已確認的主鍵，而且來源有填寫的鍵值必須能完整對應到唯一候選目標。共同使用流水號（例如兩表都有 `id=1`）不足以建立關係。超過完整比對範圍的候選會略過。資料庫已宣告的外鍵依原流程建立。

此模式不回 `review_required`。無法安全建立的候選會列在成功回應的 `automatic_relations`，各項標示 `created` 或 `skipped` 並提供理由。成功回應的 `snapshot_identities` 列出使用固定快照的表。若模型服務無法使用，基本 Mapping 仍會發布，回應會標示 `relation_analysis_status: unavailable`。成功回應中的 `build_mode` 可確認後端有執行指定模式。

無人值守的呼叫端可加上 `Idempotency-Key` Header，值為 32 個小寫十六進位字元，例如 UUID 去除連字號。每次嘗試使用一個固定 ID，若原請求逾時，可用同一個 API Key 呼叫 `GET /api/v1/projects/{project_id}/auto-build/attempts/{attempt_id}`。進行中回 `in_progress`，已完成回 `finished`、原 HTTP 狀態和精簡結果。相同 ID 只能重送原本的請求內容。發布版本和批次回執會一起保存。


### 補建已發布表格的關聯

使用具有 `ingestion:write` 的 API Key 呼叫 `POST /api/v1/projects/{project_id}/auto-build/relations`。Body 可送 `{"limit": 8}`；如果回應的 `next_after` 有值，下次將該值放進 `after`，直到沒有下一頁。這支 API 以已發布的 Mapping 為範圍，會將驗證通過的關係發布為新的 Mapping 版本。同專案若有草稿，會先回 409，避免一併發布草稿。

候選由欄名、標籤及資料表名稱取得，再檢查完整欄位值和目標唯一性。目標可使用驗證通過的業務唯一鍵。回應 `automatic_relations` 列出建立或略過的理由。補建關係不需要重新匯入來源。

## 範例三：確認推測關係後重試

若回應為 `review_required`，先查看 `relations_for_review` 的候選 ID 和理由，再到相同表格的 `tables[].relation_candidates` 找該 ID，確認來源欄、目標欄及目標鍵唯一性。只確認業務語意也正確的關係。

```json
{
  "status": "review_required",
  "sources": [{"ref": "inspection-table", "source_id": "SOURCE_ID"}],
  "relations_for_review": [
    {"table": "demo_inspections", "candidate_id": "CANDIDATE_ID", "decision": "review", "reason": "候選關係需人工確認"}
  ]
}
```

重試時沿用回應中的 `source_id`，並將確認的 ID 放在頂層 `confirmed_relation_ids`：

```bash
curl -sS -X POST "$BASE_URL/api/v1/projects/$PROJECT_ID/auto-build" \
  -H "Authorization: Bearer $SOGAVKG_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"sources":[{"ref":"inspection-table","source_id":"SOURCE_ID","tables":["demo_inspections"]}],"confirmed_relation_ids":["CANDIDATE_ID"],"include_samples":false}'
```

沿用相同 `source_id` 才能讓候選關係對回原分析。重新傳入連線設定會新增來源，候選 ID 也會改變。目標不是唯一鍵的候選不能建立關係；資料庫已宣告的外鍵會自動處理，不需確認。

## 範例四：上傳 CSV 或 XLSX

以下示範 CSV；XLSX 的 `tables` 填工作表名稱。CSV／TSV 的 `tables` 填檔名（不含副檔名）。

```bash
FILE_BASE64="$(base64 -w 0 inspections.csv)"
curl -sS -X POST "$BASE_URL/api/v1/projects/$PROJECT_ID/auto-build" \
  -H "Authorization: Bearer $SOGAVKG_API_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"sources\":[{\"ref\":\"inspection-upload\",\"name\":\"檢驗記錄\",\"source_type\":\"uploaded_file\",\"filename\":\"inspections.csv\",\"file_base64\":\"$FILE_BASE64\",\"tables\":[\"inspections\"]}],\"include_samples\":false}"
unset FILE_BASE64
```

若檔案內容修改後要重試，請重新上傳修改後的檔案；沒有改檔、只需要沿用來源重試時，使用回應中對應資料表的 `source_id`。

## 回應狀態

| `status` | 意義 | 後續處理 |
|---|---|---|
| `ai_unavailable` | AI 未成功分析，Mapping 未發布。來源可能已先保存。 | 檢查模型服務，使用回應的 `source_id` 重試，避免重複新增來源。 |
| `changes_required` | 缺少可確認的穩定主鍵，Mapping 未發布。 | 依 `required_changes` 修改來源，再用原 `source_id` 重試。檔案資料有修改則重新上傳。 |
| `review_required` | 有目標為唯一鍵、尚待確認的推測關係，Mapping 未發布。 | 確認正確關係後將 `candidate_id` 放進 `confirmed_relation_ids` 再試。資料庫外鍵自動建立；目標非唯一候選只供參考，不阻擋發布。 |
| `published` | Mapping 已驗證並建立版本。 | 查看 `entities`、`mapping_version`、`job_id`，再到專案圖譜確認節點與關係。 |

成功回應會包含 `status: "published"`、`project_id`、`sources`、`entities`、`mapping_version`、`job_id` 和 `notice`。發布只建立 SogaVKG 的 Mapping；圖譜仍透過來源 Adapter 讀取原始資料，不會複製資料到圖資料庫。
