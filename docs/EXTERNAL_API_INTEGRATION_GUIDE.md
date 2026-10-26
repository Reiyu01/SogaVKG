# 外部工具呼叫 SogaVKG API 教學

本教學示範如何讓另一個後端服務，以專案限定的 API Key 呼叫 SogaVKG AI 查詢 API。範例使用 `curl` 與 Python；只要呼叫端能連到 SogaVKG 的網域／IP 與 HTTPS 連接埠即可，不需要另外開一個 API port。

> 請將 `https://vkg.example.com`、`PROJECT_ID`、使用者登入資料等替換成自己的值。不要把真實 API Key 寫入文件、前端程式碼或 Git。

## 1. 呼叫流程

1. 管理者或專案成員登入 SogaVKG。
2. 以登入 Cookie 建立綁定該專案的 API Key。
3. 妥善保存建立時回傳的 Key 原文。
4. 外部系統呼叫 `POST /api/v1/projects/{project_id}/query`，在 `Authorization` Header 傳入 Bearer Key。
5. 需要時撤銷 Key；撤銷後該 Key 立即無法再呼叫。

API Key 固定綁定建立時指定的單一專案與 `query:ai` 權限。預設效期 90 天，可設定 1 至 365 天。Key 原文只會在建立時回傳一次，平台保存的是 SHA-256 雜湊。每把 Key 每分鐘最多呼叫 30 次。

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

Project ID 可由已登入帳號呼叫 `GET /builder/projects` 取得；專案成員通常也可從 SogaVKG 專案網址或專案資訊中找到 ID。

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
  -d '{"name":"工單查詢整合","expires_in_days":90}'
```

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

## 7. 列出與撤銷 API Key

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

## 8. 常見錯誤

| HTTP 狀態 | 常見原因 | 建議處理 |
|---|---|---|
| `400` | 問題內容或來源查詢設定錯誤 | 檢查 Mapping、來源連線及錯誤 `detail`。 |
| `401` | Bearer Key 缺漏、格式錯誤、無效、過期或已撤銷 | 確認 Header 格式為 `Authorization: Bearer <API_KEY>`；必要時重建 Key。 |
| `403` | Key 綁定的專案與 URL 中 `project_id` 不同，或帳號已不具專案權限 | 確認 Project ID，並請專案管理者確認成員權限。 |
| `404` | 專案不存在 | 確認 URL 中的 Project ID。 |
| `422` | Body 缺少 `question`、格式錯誤或問題超出長度限制 | 使用 JSON Body，提供 1–2,000 字元的 `question`。 |
| `429` | 同一把 Key 每分鐘超過 30 次 | 依 `Retry-After` Header 等待後重試，建議呼叫端加入 backoff。 |
| `503` | AI 查詢所需模型服務尚未設定 | 請 SogaVKG 管理者檢查模型環境設定與連線。 |
| `200` 且 `success: false` | 查詢流程未完成，可能有錯誤或部分結果 | 檢查 JSON 的 `error`、`result` 與 `adaptive_summaries`；不要只以 HTTP status 判斷成功。 |

429 回應可能附帶 `Retry-After` 秒數。呼叫端不要無限立即重試；可採指數退避並設定重試上限。

## 9. 安全與部署檢查清單

- 僅從可信任的伺服器端呼叫 API；不要把 Key 放進瀏覽器、行動 App 內嵌設定、公開 Git、URL 或 log。
- 正式環境使用 HTTPS，並以防火牆／反向代理限制可連入的網路範圍。
- 每個系統或整合用途使用獨立 Key，方便追蹤及單獨撤銷。
- Key 綁定單一專案；不能拿 A 專案的 Key 查詢 B 專案。
- API Key 只有 `query:ai` 權限，不授權建立來源、修改 Mapping 或呼叫 Builder API。
- 呼叫端保存必要的稽核資訊即可，避免記錄 Authorization Header、完整 Key 或不必要的敏感查詢資料。
- 定期檢查 Key 到期日，並在輪替時先建立新 Key、更新呼叫端，再撤銷舊 Key。

## 10. 端點速查

| 用途 | Method / Path | 認證 |
|---|---|---|
| 網站登入取得 Cookie | `POST /auth/login` | 帳號密碼 |
| 建立專案 API Key | `POST /auth/projects/{project_id}/api-keys` | 網站登入 Cookie、專案成員 |
| 列出自己建立的 Key metadata | `GET /auth/projects/{project_id}/api-keys` | 網站登入 Cookie、專案成員 |
| 撤銷自己建立的 Key | `DELETE /auth/projects/{project_id}/api-keys/{key_id}` | 網站登入 Cookie、專案成員 |
| 外部 AI 查詢 | `POST /api/v1/projects/{project_id}/query` | `Authorization: Bearer <API_KEY>` |

API schema 也可在服務啟動後由 `/docs`（Swagger UI）或 `/openapi.json` 檢視。請勿在公開環境將互動式文件端點暴露給不需要的使用者。
