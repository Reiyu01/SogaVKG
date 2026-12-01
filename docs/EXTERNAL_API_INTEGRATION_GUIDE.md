# 外部工具呼叫 SogaVKG API 教學

本教學示範如何讓另一個後端服務，以專案限定的 API Key 呼叫 SogaVKG AI 查詢 API，或將來源交由 SogaVKG AI 檢視後自動建立 Mapping。範例使用 `curl` 與 Python；只要呼叫端能連到 SogaVKG 的網域／IP 與 HTTPS 連接埠即可，不需要另外開一個 API port。

> 請將 `https://vkg.example.com`、`PROJECT_ID`、使用者登入資料等替換成自己的值。不要把真實 API Key 寫入文件、前端程式碼或 Git。

## 1. 呼叫流程

1. 管理者或專案成員登入 SogaVKG。
2. 以登入 Cookie 建立綁定該專案的 API Key，並選擇 `query:ai` 或 `ingestion:write` 權限。
3. 妥善保存建立時回傳的 Key 原文。
4. 外部系統呼叫 `POST /api/v1/projects/{project_id}/query`，在 `Authorization` Header 傳入 Bearer Key。
5. 需要時撤銷 Key；撤銷後該 Key 立即無法再呼叫。

API Key 固定綁定建立時指定的單一專案。`query:ai` 用於自然語言查詢，`ingestion:write` 可建立來源設定與 Mapping，應依用途分開發 Key。預設效期 90 天，可設定 1 至 365 天。Key 原文只會在建立時回傳一次，平台保存的是 SHA-256 雜湊。每把 Key 每分鐘最多呼叫 30 次。

## 2. 先確認服務網址與 Project ID

### 服務 Base URL

`BASE_URL` 是外部呼叫端實際能連到的 SogaVKG 網址，不一定是 `localhost`：

- 同一台機器測試：`http://127.0.0.1:8000`
- 區域網路另一台機器：`http://<SogaVKG主機的區網IP>:8000`
- 正式部署：`https://<正式網域>`（建議經 HTTPS reverse proxy）

若呼叫端與 SogaVKG 不在同一台機器，呼叫網址中的 `localhost` 會指向「呼叫端自己」，不能填 SogaVKG 主機的 localhost。正式環境請使用 HTTPS，不要將 API Key 經由未加密的公開網路傳輸。

設定 shell 變數方便後續示範：

```bash
export BASE_URL="https://vkg.example.com"
export PROJECT_ID="替換成專案ID"
```

Project ID 可由已登入帳號呼叫 `GET /builder/projects` 取得；專案成員通常也可從 SogaVKG 專案網址或專案資訊中找到 ID。若使用網頁左側的「API 整合」，在頁面選好專案後，畫面產生的呼叫網址會自動帶入該 Project ID，不需要自行查找或替換。

## 3. 登入並建立 API Key

API Key 管理端點使用網站登入 Cookie，不使用外部 API Key。以下用 `curl` 登入並將 Cookie 存在本機暫存檔：

以下密碼只是示意。不要在多人共用或不受信任的終端機，把真實密碼直接寫入命令列；可改用密碼管理工具／安全的 HTTP 用戶端登入，避免命令歷史或程序資訊留下憑證。

```bash
curl -i -c sogavkg-cookies.txt \
  -X POST "$BASE_URL/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"email":"your-account@example.com","password":"your-account-password"}'
```

登入成功會回傳使用者資訊，並透過 `Set-Cookie` 設定登入 Cookie。接著建立 API Key：

```bash
curl -sS -b sogavkg-cookies.txt \
  -X POST "$BASE_URL/auth/projects/$PROJECT_ID/api-keys" \
  -H "Content-Type: application/json" \
  -d '{"name":"工單查詢整合","expires_in_days":90,"scopes":["query:ai"]}'
```

若此 Key 要執行資料導入與自動建置，建立時改用 `"scopes":["ingestion:write"]`；只有兩種用途確實需要共用同一把 Key 時才同時授予兩個 scope。

成功回應格式：

```json
{
  "api_key": "svkg_建立時產生的秘密字串",
  "key": {
    "id": "API_KEY_ID",
    "token_prefix": "svkg_部分前綴",
    "project_id": "PROJECT_ID",
    "name": "工單查詢整合",
    "scopes": ["query:ai"],
    "created_at": "2026-10-22T01:00:00+00:00",
    "expires_at": "2027-01-20T01:00:00+00:00"
  }
}
```

請立即把 `api_key` 保存到呼叫端的 Secret Manager、部署平台的 Secret 設定或環境變數。之後列出 Key 時不會再看到完整原文；若建立回應遺失，請撤銷舊 Key 後建立新的。

建議在專用 Secret Manager 中保存 Key。若只是在受控的本機 shell 測試，可先互動式輸入，避免把真實 Key 寫進 shell history：

```bash
read -rsp "SogaVKG API Key: " SOGAVKG_API_KEY
export SOGAVKG_API_KEY
echo
```

測試結束後可執行 `unset SOGAVKG_API_KEY`。不要把上述 shell 變數寫入前端 JavaScript；瀏覽器使用者可以讀取瀏覽器端的 Key。

## 4. 用 curl 呼叫 AI 查詢

外部查詢端點：

```text
POST {BASE_URL}/api/v1/projects/{PROJECT_ID}/query
```

Body 格式：

```json
{
  "question": "有哪些尚未完成的維護工單？",
  "expand_identity_mappings": false
}
```

`question` 必填，長度為 1–2,000 字元。`expand_identity_mappings` 選填，預設 `false`。

```bash
curl -sS -X POST "$BASE_URL/api/v1/projects/$PROJECT_ID/query" \
  -H "Authorization: Bearer $SOGAVKG_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"question":"有哪些尚未完成的維護工單？"}'
```

AI 查詢可能需要數秒，可視呼叫端設定增加 timeout。這個 API 使用 JSON，不需要在 URL 或 Body 傳入 API Key。

## 5. 用 Python requests 呼叫

先在執行環境設定 `SOGAVKG_BASE_URL`、`SOGAVKG_PROJECT_ID` 和 `SOGAVKG_API_KEY`，例如部署平台的環境變數／Secrets 設定。再由伺服器端 Python 呼叫：

```python
import os
import requests

base_url = os.environ["SOGAVKG_BASE_URL"].rstrip("/")
project_id = os.environ["SOGAVKG_PROJECT_ID"]
api_key = os.environ["SOGAVKG_API_KEY"]

response = requests.post(
    f"{base_url}/api/v1/projects/{project_id}/query",
    headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    },
    json={"question": "iAI 檔案管理列表共有幾筆資料？"},
    timeout=90,
)
response.raise_for_status()
result = response.json()

# HTTP 200 仍可能代表 AI 查詢流程回報 success=false，故也要檢查 JSON。
if not result.get("success"):
    raise RuntimeError(result.get("error", "SogaVKG 查詢未成功"))

print(result.get("reply", ""))
print(result.get("result", {}))
```

## 6. 成功回應範例

實際欄位會依查詢類型而異。一般 AI 查詢回應可能如下：

```json
{
  "success": true,
  "type": "query",
  "reply": "共有 42 筆符合的資料。",
  "result": {
    "data": [],
    "count": 42,
    "aggregation": {
      "operation": "row_count",
      "value": 42,
      "exact": true
    },
    "lineage": {
      "planner": "adaptive"
    }
  },
  "translated_query": {
    "steps": [
      {
        "id": "step-1",
        "entity": "iAI檔案管理列表",
        "operation": "count",
        "fields": ["project_id"],
        "filters": []
      }
    ]
  },
  "adaptive_summaries": []
}
```

## 7. 使用 API 導入並自動建立 Mapping

在「API 整合」頁建立含 `ingestion:write` 權限的 API Key。Auto-build 會檢查指定資料表、參照專案已存在的 Mapping，提出欄位／主鍵／關係建議；符合發布條件後才儲存 Mapping 並建立版本。它不會修改外部資料表，也不會替資料庫新增欄位。

### 7.1 網址與請求格式

```text
POST {BASE_URL}/api/v1/projects/{PROJECT_ID}/auto-build
Authorization: Bearer <API_KEY>
Content-Type: application/json
```

Body 最外層格式：

```json
{
  "sources": [
    {
      "ref": "本次請求中的來源代號",
      "source_id": "既有來源 ID（可省略）",
      "tables": ["本次要處理的資料表"]
    }
  ],
  "include_samples": false,
  "confirmed_relation_ids": []
}
```

### 7.2 參數說明

| 參數 | 位置 | 必要性 | 意義與限制 |
|---|---|---:|---|
| `PROJECT_ID` | URL | 必填 | 要建立 Mapping 的專案。API Key 也必須綁定這個專案並有 `ingestion:write` 權限。API 整合頁選好專案後，頁面範例會自動帶入此 ID。 |
| `sources` | Body | 必填 | 本次要處理的來源清單，至少 1 個，最多 20 個來源；一次最多處理 20 張表。 |
| `sources[].ref` | Body | 必填 | 本次請求內來源的識別代號，需唯一，長度 1–80 字元。用來把回應中的分析結果對回請求來源；不是 Source ID 或 Project ID。 |
| `sources[].source_id` | Body | 選填 | SogaVKG 已保存的來源設定 ID。來源必須屬於 URL 指定的專案且已啟用。提供後重用儲存的連線與憑證；`name`、`source_type`、`config` 不需要再傳。 |
| `sources[].name` | Body | 新來源必填 | 在 SogaVKG 來源清單中顯示的名稱，最多 120 字元。只在未提供 `source_id` 時使用。 |
| `sources[].source_type` | Body | 新來源必填 | `postgresql`、`sqlite`、`google_sheets` 或 `uploaded_file`。未提供既有 `source_id` 時必填。 |
| `sources[].config` | Body | 新連線必填 | 來源連線設定。依來源類型提供；密碼或 Service Account 憑證會使用平台的加密憑證儲存。 |
| `sources[].tables` | Body | 必填 | 此來源本次要分析的資料表名稱清單，至少 1 張。PostgreSQL／SQLite 填資料表名；Google 試算表填工作表名稱；XLSX 填工作表名稱；CSV／TSV 填檔名（不含副檔名）。 |
| `sources[].filename` | Body | 上傳檔必填 | 上傳檔案原始檔名，副檔名支援 `.csv`、`.tsv`、`.xlsx`。 |
| `sources[].file_base64` | Body | 上傳檔必填 | 檔案原始 bytes 的標準 Base64 字串。單檔最多 20 MB；單次請求上傳檔合計最多 50 MB。不要先 Base64 編碼已編碼的文字。 |
| `include_samples` | Body | 選填，預設 `false` | `false` 時不把樣本值交給 LLM，回應也會省略樣本值與預覽；`true` 時會把少量樣本提供給 LLM，回應可能包含樣本欄位。請先確認資料負責人允許傳送樣本。系統仍會在後端使用有限樣本做關聯比對。 |
| `build_mode` | Body | 選填，預設 `full` | `auto_relations` 略過 AI 整理建議，由系統建立基本 Mapping，AI 只判斷關聯。通過完整鍵值驗證的關聯會自動發布，無須填 `confirmed_relation_ids`。 |
| `confirmed_relation_ids` | Body | 選填，預設 `[]` | 對先前回應中 `relations_for_review` 的關係表示確認，放入對應 `candidate_id` 後重試。只確認目標唯一鍵正確且業務語意成立的關係。最多 100 個 ID。資料庫已宣告的外鍵會自動建立，不需放入此清單。 |

PostgreSQL `config`：`host`、`database`、`username` 必填，`port` 通常為 `5432`；另提供 `password` 或伺服器環境變數名稱 `credential_ref`。SQLite 使用 `{"path":"後端可讀取的資料庫檔案路徑"}`。Google 試算表使用 `spreadsheet_id`，並提供 `service_account_json` 或 `credential_ref`；可用 `credential_source_id` 共用同專案已保存的 Google 憑證來源。上傳檔使用 `source_type: "uploaded_file"`、`filename`、`file_base64`，不需要 `config`。

**不要在文件、shell history 或版本庫中放真實密碼與 API Key。** 以下範例以互動輸入方式取得 PostgreSQL 密碼。

### 7.3 範例 A：直接提供新的 PostgreSQL 連線

```bash
read -rsp "PostgreSQL password: " PG_PASSWORD
echo

curl -sS -X POST "$BASE_URL/api/v1/projects/$PROJECT_ID/auto-build" \
  -H "Authorization: Bearer $SOGAVKG_API_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"include_samples\":false,\"sources\":[{\"ref\":\"lab-db\",\"name\":\"實驗室資料庫\",\"source_type\":\"postgresql\",\"config\":{\"host\":\"db.example.internal\",\"port\":5432,\"database\":\"lab\",\"username\":\"vkg_app\",\"password\":\"$PG_PASSWORD\"},\"tables\":[\"assets\",\"maintenance_tickets\"]}]}"

unset PG_PASSWORD
```

省略 `source_id` 代表這次建立一筆新的 SogaVKG 來源設定；回應 `sources[]` 會附上建立後的 ID。不要在使用者修正資料後重送整份連線設定，否則會新增另一筆來源並產生不同的關係候選 ID。

### 7.4 範例 B：使用已保存的來源，僅建置新增的一張表

`source_id` 是 SogaVKG 來源設定 ID，不是資料庫名稱或 Project ID。可在「API 整合」頁選好專案後查看，或由登入網站呼叫 `GET /builder/sources?project_id={PROJECT_ID}`。如果既有 Mapping 只需新增第三張表，就只列第三張表，不要把已發布的舊表再放回 `tables`：

```bash
curl -sS -X POST "$BASE_URL/api/v1/projects/$PROJECT_ID/auto-build" \
  -H "Authorization: Bearer $SOGAVKG_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"sources":[{"ref":"inspection-table","source_id":"SOURCE_ID","tables":["demo_inspections"]}],"include_samples":false}'
```

新表若引用既有 Mapping，分析會參照專案中既有 Entity／欄位／關係資訊，並計算關係候選。LLM 收到的是選取表格剖析、既有 Mapping 摘要與候選證據，不會直接讀取整張圖譜或任意執行 SQL。關聯探索可能讀取既有 Mapping 對應來源的有限投影資料；資料庫宣告的外鍵優先自動建立。`include_samples: true` 才會把樣本值傳給 LLM。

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

### 7.5 範例 C：處理待確認關係並重試

如果回傳 `review_required`，檢查 `relations_for_review`。例如回應列出：

```json
{
  "status": "review_required",
  "sources": [{"ref": "inspection-table", "source_id": "SOURCE_ID"}],
  "relations_for_review": [
    {"table": "demo_inspections", "candidate_id": "CANDIDATE_ID", "decision": "review", "cardinality": "many_to_one", "confidence": "high", "reason": "候選關係的判斷依據"}
  ]
}
```

`relations_for_review` 提供待確認 ID 與理由；到同一張表的 `tables[].relation_candidates` 找出相同 `candidate_id`，查看 `source_column`、`target_table`、`target_column` 和鍵唯一性。確認這是正確且目標欄為唯一鍵的業務關係後，把 `candidate_id` 放進頂層 `confirmed_relation_ids`，並使用原回應的 `source_id` 重試：

```bash
curl -sS -X POST "$BASE_URL/api/v1/projects/$PROJECT_ID/auto-build" \
  -H "Authorization: Bearer $SOGAVKG_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"sources":[{"ref":"inspection-table","source_id":"SOURCE_ID","tables":["demo_inspections"]}],"confirmed_relation_ids":["CANDIDATE_ID"],"include_samples":false}'
```

`source_id` 讓重試沿用相同來源設定，候選關係才可對回先前分析。每次重新直接傳連線設定會建立新來源 ID；候選 ID 也會變更。不要確認指向非唯一欄位的關係。若是資料庫已宣告外鍵，不需手動確認；若重試仍要求確認，請檢查部署的後端版本。

### 7.6 範例 D：上傳 CSV／XLSX

把檔案先編成標準 Base64，再放入 `file_base64`。例如 Linux/macOS 可用 `base64 -w 0`（macOS 可改 `base64 < file.csv | tr -d '\\n'`）：

```bash
FILE_BASE64="$(base64 -w 0 inspections.csv)"
curl -sS -X POST "$BASE_URL/api/v1/projects/$PROJECT_ID/auto-build" \
  -H "Authorization: Bearer $SOGAVKG_API_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"sources\":[{\"ref\":\"inspection-upload\",\"name\":\"檢驗記錄\",\"source_type\":\"uploaded_file\",\"filename\":\"inspections.csv\",\"file_base64\":\"$FILE_BASE64\",\"tables\":[\"inspections\"]}],\"include_samples\":false}"
unset FILE_BASE64
```

XLSX 的 `tables` 填工作表名稱；CSV／TSV 的表名填檔名（不含副檔名）。如果來源需要修改後重試，使用回應中對應資料表的 `source_id`；如果檔案內容已修改，請重新上傳新版本。

### 7.7 回應狀態與後續動作

| `status` | 代表什麼 | 後續處理 |
|---|---|---|
| `ai_unavailable` | AI 未成功分析；本次沒有發布 Mapping。來源可能已先保存。 | 檢查模型服務；若回應有 `source_id`，使用它重試，避免重複建立來源。 |
| `changes_required` | 至少一張表缺少可確認的穩定主鍵；Mapping 未發布。 | 按 `required_changes` 修改原始資料。完成修改後用回應的 `source_id` 重試；若是上傳檔，重新上傳修改後版本。 |
| `review_required` | 有目標為唯一鍵、尚未確認的推測關係；Mapping 未發布。 | 檢查 `relations_for_review`，只確認語意正確的關係，再把其 `candidate_id` 放入 `confirmed_relation_ids` 重試。資料庫宣告外鍵自動處理，非唯一目標候選只供參考、不阻擋發布。 |
| `published` | Mapping 已驗證、儲存並建立 Mapping 版本。 | 查看 `entities`、`mapping_version`、`job_id`；前往專案圖譜確認節點和關係。 |

成功回應頂層會有 `status: "published"`、`project_id`、`sources`、`entities`、`mapping_version`、`job_id` 和 `notice`。`sources` 內的 `source_id` 是 SogaVKG 來源設定 ID；`entities` 是本次建立的語意資料類型。Mapping 發布後，圖譜仍透過原始來源 Adapter 讀取資料，不會複製整份資料至圖資料庫。

常用回應欄位：

| 欄位 | 說明 |
|---|---|
| `success` | 查詢流程是否成功。HTTP 200 時也要檢查此值。 |
| `type` | `query` 表示資料查詢；`chat` 表示一般聊天回答。 |
| `reply` | 系統產生的自然語言回答。 |
| `result.data` | 查詢資料列；count 查詢為空陣列，關聯計數則是每筆來源資料附 `related_count`。 |
| `result.count` | 回傳資料列數或計數結果；若有 `aggregation`，請以 `aggregation.value` 和 `aggregation.operation` 解讀。 |
| `result.aggregation` | 精確總數為 `row_count`；每筆來源資料關聯數為 `group_count`。 |
| `translated_query.steps` | 後端實際執行的自適應查詢步驟。 |
| `adaptive_summaries` | 步驟、Entity、來源、結果筆數與 handoff 摘要。 |

多 Entity 查詢時，`translated_query.steps` 會列出各步驟與 Mapping relation handoff。原始 handoff key 值由後端保存，不需由外部呼叫端處理。

## 8. 列出與撤銷 API Key

列出目前登入使用者在該專案建立的 Key metadata（不會包含 Key 原文或雜湊）：

```bash
curl -sS -b sogavkg-cookies.txt \
  "$BASE_URL/auth/projects/$PROJECT_ID/api-keys"
```

撤銷自己建立的 Key：

```bash
export KEY_ID="要撤銷的 key.id"

curl -sS -b sogavkg-cookies.txt \
  -X DELETE "$BASE_URL/auth/projects/$PROJECT_ID/api-keys/$KEY_ID"
```

成功回應：

```json
{"status":"revoked","id":"API_KEY_ID"}
```

若 Key 遺失、外洩或不再使用，請立即撤銷並建立替代 Key。管理 API 以建立 Key 的帳號為範圍；系統管理者可以協助管理專案成員，但撤銷端點只接受目前使用者自己建立的 Key。

## 9. 常見錯誤

| HTTP 狀態 | 常見原因 | 建議處理 |
|---|---|---|
| `400` | 問題內容或來源查詢設定錯誤 | 檢查 Mapping、來源連線及錯誤 `detail`。 |
| `401` | Bearer Key 缺漏、格式錯誤、無效、過期或已撤銷 | 確認 Header 格式為 `Authorization: Bearer <API_KEY>`；必要時重建 Key。 |
| `403` | Key 綁定的專案與 URL 中 `project_id` 不同，或帳號已不具專案權限 | 確認 Project ID，並請專案管理者確認成員權限。 |
| `404` | 專案不存在 | 確認 URL 中的 Project ID。 |
| `422` | Body 欄位缺漏或格式錯誤 | 依端點 schema 提供必要欄位；AI 查詢需有 1–2,000 字元的 `question`。 |
| `429` | 同一把 Key 每分鐘超過 30 次 | 依 `Retry-After` Header 等待後重試，建議呼叫端加入 backoff。 |
| `503` | AI 查詢所需模型服務尚未設定 | 請 SogaVKG 管理者檢查模型環境設定與連線。 |
| `200` 且 `success: false` | 查詢流程未完成，可能有錯誤或部分結果 | 檢查 JSON 的 `error`、`result` 與 `adaptive_summaries`；不要只以 HTTP status 判斷成功。 |

429 回應可能附帶 `Retry-After` 秒數。呼叫端不要無限立即重試；可採指數退避並設定重試上限。

## 10. 安全與部署檢查清單

- 僅從可信任的伺服器端呼叫 API；不要把 Key 放進瀏覽器、行動 App 內嵌設定、公開 Git、URL 或 log。
- 正式環境使用 HTTPS，並以防火牆／反向代理限制可連入的網路範圍。
- 每個系統或整合用途使用獨立 Key，方便追蹤及單獨撤銷。
- Key 綁定單一專案；不能拿 A 專案的 Key 查詢 B 專案。
- 依用途建立不同 Key；`query:ai` 不授權建立來源或修改 Mapping，`ingestion:write` 才能呼叫自動建置 API。
- 呼叫端保存必要的稽核資訊即可，避免記錄 Authorization Header、完整 Key 或不必要的敏感查詢資料。
- 定期檢查 Key 到期日，並在輪替時先建立新 Key、更新呼叫端，再撤銷舊 Key。

## 11. 端點速查

| 用途 | Method / Path | 認證 |
|---|---|---|
| 網站登入取得 Cookie | `POST /auth/login` | 帳號密碼 |
| 建立專案 API Key | `POST /auth/projects/{project_id}/api-keys` | 網站登入 Cookie、專案成員 |
| 列出自己建立的 Key metadata | `GET /auth/projects/{project_id}/api-keys` | 網站登入 Cookie、專案成員 |
| 撤銷自己建立的 Key | `DELETE /auth/projects/{project_id}/api-keys/{key_id}` | 網站登入 Cookie、專案成員 |
| 外部 AI 查詢 | `POST /api/v1/projects/{project_id}/query` | `Authorization: Bearer <API_KEY>` |
| 外部資料導入與自動建置 | `POST /api/v1/projects/{project_id}/auto-build` | `Authorization: Bearer <API_KEY>`，需 `ingestion:write` |

API schema 也可在服務啟動後由 `/docs`（Swagger UI）或 `/openapi.json` 檢視。請勿在公開環境將互動式文件端點暴露給不需要的使用者。
