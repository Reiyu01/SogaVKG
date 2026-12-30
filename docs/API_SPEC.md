# SogaVKG Backend API 規格書

> 更新日期：2026-11-04。本文件描述目前程式實作（as-is），不是未來設計承諾。前端 API Base URL 由 `VITE_API_BASE_URL` 設定，預設為同源；Vite 開發代理指向 `http://127.0.0.1:8000`。回應為 JSON。網站 API 使用登入 Cookie；外部 AI 查詢 API 使用專案限定的 Bearer API Key。API router 數量可能隨版本變更。

## 共通規則

- FastAPI 標題：`Laboratory Data Platform`，版本 `0.1.0`。
- CORS 來源由 `CORS_ALLOW_ORIGINS` 設定；預設允許 `http://localhost:5173` 與 `http://127.0.0.1:5173`。
- 錯誤通常為 `{ "detail": "說明" }`。部分衝突驗證會在 `detail` 放物件。
- 專案內資料由 `project_id` 隔離；大多數查詢端點要求明確傳入該 ID。
- Mapping YAML 是 Entity、欄位與資料關係的正式定義。Identity Mapping 是獨立的概念對應設定。
- 前端已將概念對齊與版本管理整合進資料模型工作區。概念對齊仍儲存於平台狀態資料庫，但會一起驗證、建立版本快照及還原；尚未搬入 YAML。
- 目前執行查詢使用已儲存的模型；發布是建立快照，不是草稿與正式環境的切換。
- 圖譜直接投影自來源資料；不會將資料匯入 Neo4j。
- 文件流程執行以模型抽取結構化候選列，人工審核後寫入專案管理的 SQLite 來源並新增 Mapping Entity；目前是線性流程，不是任意分支或平行 DAG 引擎。
- API 不提供通用 CRUD 或憑證明文讀取端點。專案刪除與帳號管理限專案擁有者／平台管理者。

## 團隊與專案分享

系統角色（平台管理者／一般使用者）與專案角色分開。一般使用者可建立多個團隊；加入團隊不會自動取得任何專案，必須由專案擁有者或專案管理者明確分享。

| 專案角色 | 可用範圍 |
|---|---|
| `owner` | 管理專案分享、管理成員、編輯專案、建立 API Key、刪除專案 |
| `manager` | 管理專案分享與成員、編輯專案、建立 API Key；不能刪除專案 |
| `editor` | 編輯資料來源、Mapping、圖譜資料、文件流程與自動化；不能管理分享或 API Key |
| `viewer` | 查看圖譜、查看專案概覽、使用 AI 查詢；不能讀取來源設定或修改專案 |

舊版 `project_members.role=member` 會按編輯者處理，避免既有成員升級後失去原權限。所有網站 API 都在後端檢查角色；隱藏前端按鈕不會取代 API 授權檢查。專案 API Key 會再次確認持有人目前仍有專案權限；`ingestion:write` 另要求編輯者以上權限。

| Method / Path | 權限／Body | 行為 |
|---|---|---|
| `GET /teams` | 登入 Cookie | 列出目前使用者加入的團隊。 |
| `POST /teams` | 登入 Cookie；`{name, description?}` | 建立團隊，建立者成為團隊擁有者。 |
| `GET /teams/{team_id}` | 團隊成員 | 查看團隊與成員；待接受邀請只提供給團隊擁有者／管理者。 |
| `PATCH /teams/{team_id}` | 團隊擁有者／管理者；`{name, description?}` | 修改團隊資訊。 |
| `DELETE /teams/{team_id}` | 團隊擁有者 | 刪除團隊及其邀請、專案分享；不刪除專案。 |
| `PATCH /teams/{team_id}/members/{user_id}` | 團隊擁有者；`{role: "admin"|"member"}` | 調整團隊管理者或一般成員；團隊擁有者不能被降權。 |
| `DELETE /teams/{team_id}/members/{user_id}` | 團隊擁有者／管理者 | 移除團隊成員；若成員只透過此團隊取得專案權限，該權限會立即失效。 |
| `POST /teams/{team_id}/invitations` | 團隊擁有者／管理者；`{emails: ["a@example.com", "b@example.com"]}` | 一次寄送最多 50 封邀請。邀請有效 7 天；每個帳號每 24 小時最多建立 100 個邀請。 |
| `GET /teams/invitations/preview?token={token}` | 登入 Cookie；必須是受邀 email | 確認邀請效期與受邀帳號，接受前不會加入團隊。 |
| `POST /teams/invitations/accept` | 登入 Cookie；`{token}` | 只有登入 email 與受邀 email 相同時才能加入團隊。 |
| `DELETE /teams/{team_id}/invitations/{invitation_id}` | 團隊擁有者／管理者 | 取消尚未接受的邀請，原邀請連結立即失效。 |
| `GET /collaboration/projects/{project_id}/shares` | 專案擁有者／管理者 | 查看直接共享對象、團隊共享對象，以及自己可選擇的團隊。 |
| `POST /collaboration/projects/{project_id}/teams` | 專案擁有者／管理者；`{team_id, role}` | 分享給目前使用者加入的團隊；`role` 為 `manager`、`editor` 或 `viewer`。 |
| `PATCH /collaboration/projects/{project_id}/teams/{team_id}` | 專案擁有者／管理者；`{role}` | 修改團隊在該專案的權限。 |
| `DELETE /collaboration/projects/{project_id}/teams/{team_id}` | 專案擁有者／管理者 | 撤銷團隊分享。 |
| `POST /collaboration/projects/{project_id}/users` | 專案擁有者／管理者；`{email, role}` | 直接分享給已註冊且啟用的帳號。尚未註冊者應先邀請加入團隊。 |
| `PATCH /collaboration/projects/{project_id}/users/{user_id}` | 專案擁有者／管理者；`{role}` | 修改直接共享帳號的專案角色。 |
| `DELETE /collaboration/projects/{project_id}/users/{user_id}` | 專案擁有者／管理者 | 撤銷直接分享；若該使用者仍透過其他團隊取得權限，團隊授權仍有效。 |

團隊邀請使用隨機一次性 token，平台只保存 token 的 SHA-256 雜湊。需設定 SMTP 才會寄信：`SOGAVKG_SMTP_HOST`、`SOGAVKG_SMTP_PORT`、`SOGAVKG_SMTP_FROM`，並視郵件服務設定 `SOGAVKG_SMTP_SSL`、`SOGAVKG_SMTP_STARTTLS`、`SOGAVKG_SMTP_USERNAME`、`SOGAVKG_SMTP_PASSWORD`。邀請連結使用 `SOGAVKG_FRONTEND_URL`。未設定寄信服務時，邀請 API 回 503，不會回報寄送成功。

## Health

| Method / Path | 用途 | 回應 |
|---|---|---|
| `GET /health` | 服務存活檢查 | `{status: "ok", service: "knowledge-graph-platform"}` |
| `GET /builder/health` | Builder 設定檢查 | `{status, mapping_dir, sqlite_db}` |

## 通知中心

通知資料按專案隔離；登入使用者只能取得自己擁有或加入專案的通知，管理者可查看所有專案通知。通知已讀狀態由 `notification_reads` 依使用者分開保存。舊自動化提醒會在平台狀態資料庫初始化時遷移至共用通知表。

| Method / Path | 查詢／Body | 行為 |
|---|---|---|
| `GET /notifications?project_id={id}&source_module={module}&unread_only={bool}&limit={n}` | 網站登入 Cookie；查詢參數皆選填 | 回 `{notifications, unread_count}`；可依專案、來源功能與未讀狀態篩選。不傳 `project_id` 時列出目前使用者可見專案的通知及系統通知。 |
| `POST /notifications/{notification_id}/read` | 網站登入 Cookie | 僅為目前使用者標記已讀；其他專案成員的狀態不受影響。 |
| `POST /notifications/read-all?project_id={id}&source_module={module}` | 網站登入 Cookie | 將可見通知（或指定專案／功能通知）標記為目前使用者已讀，回傳更新筆數。 |

後端功能透過 `app.services.notification_service.publish_notification` 發布共用通知，提供 `source_module`, `event_type`, `title`, `message`, `project_id`, `link` 等事件資訊；新增功能不需另建一套通知清單。已讀狀態只寫入目前使用者的 `notification_reads`。

## 外部系統整合

外部呼叫端的逐步設定、Key 建立／撤銷、curl 與 Python 範例、回應解析及錯誤排查，請參閱 [外部 API 整合教學](EXTERNAL_API_INTEGRATION_GUIDE.md)。

外部系統使用既有 HTTPS API，不需另開服務 port。API Key 由已登入且有專案存取權的使用者建立，固定綁定單一專案；建立時選擇 `query:ai`、`ingestion:write` 權限。預設 90 天到期，最長 365 天。Key 原文只在建立時回傳一次，平台只保存 SHA-256 雜湊。每次呼叫都會重新確認 Key 狀態、所屬帳號啟用狀態及專案存取權。使用者停用、專案權限移除或 Key 撤銷後，呼叫即失效。

| Method / Path | 認證／Body | 行為 |
|---|---|---|
| `POST /auth/projects/{project_id}/api-keys` | 網站登入 Cookie；`{name, expires_in_days?, scopes?: ["query:ai", "ingestion:write"]}` | 建立專案限定的 API Key。scope 預設 `query:ai`；回 `{api_key, key}`，`api_key` 僅此次提供。 |
| `GET /auth/projects/{project_id}/api-keys` | 網站登入 Cookie | 列出目前使用者在此專案建立的 Key metadata，不回傳 Key 原文或雜湊。前端入口位於左側「API 整合」，由使用者選擇有權限的專案。 |
| `DELETE /auth/projects/{project_id}/api-keys/{key_id}` | 網站登入 Cookie | 撤銷目前使用者建立的 Key。 |
| `POST /api/v1/projects/{project_id}/query` | `Authorization: Bearer <API_KEY>`；`{question, expand_identity_mappings?}` | 以指定專案的 Mapping 執行 AI 自適應查詢，回應格式與 `/query/ask` 相同，並寫入查詢稽核紀錄。問題長度限制 1–2,000 字元。 |
| `POST /api/v1/projects/{project_id}/auto-build` | `Authorization: Bearer <API_KEY>`，需 `ingestion:write`；`{sources, build_mode?, include_samples?, confirmed_relation_ids?, header_policy?, on_table_error?}` | 以相同資料導入 AI 分析所選資料表，產生欄位 Mapping 建議；若缺主鍵或有尚未確認且目標為唯一鍵的推測關係，回 `changes_required`／`review_required` 且不發布。資料庫明確宣告的外鍵會自動建立；目標非唯一的樣本候選只供參考、不阻擋發布。符合條件時建立 Mapping 並發布版本，回 `published`。支援多來源、多表、SQLite、PostgreSQL、Google 試算表及 CSV／TSV／XLSX Base64 檔案；檔案單一上限 20 MB。`build_mode: auto_relations` 略過 AI 整理建議，只發布通過完整驗證的推測關係並回傳 `automatic_relations`，不等待手動確認。 |

外部 API Key 限制為每分鐘 30 次呼叫；超過時回 HTTP 429，並附 `Retry-After`。`ingestion:write` 權限可以建立專案來源設定及 Mapping，請與單純查詢用途使用不同 Key。資料庫密碼與 Google Service Account JSON 會經既有憑證儲存流程加密，不會回傳在來源 Profile、工作紀錄或 API 回應中。

`auto-build` 的 `sources` 每項格式為 `{ref, source_id?, name?, source_type?, config?, tables, filename?, file_base64?}`。`source_id` 是 SogaVKG 已儲存的資料來源設定 ID，不是 `project_id` 或外部資料庫／試算表 ID；它只可用於該 Project ID 所屬且已啟用的來源。既有專案來源可從「API 整合」頁面的來源清單複製，或由登入網站的 `GET /builder/sources?project_id={id}` 取得。新來源省略 `source_id` 並提供 `name`, `source_type`, `config`。`source_type` 支援 `sqlite`, `postgresql`, `google_sheets`。上傳檔案使用 `source_type: "uploaded_file"`、`filename` 與標準 Base64 `file_base64`；XLSX 的 `tables` 是工作表名稱，CSV／TSV 的表名為檔名（不含副檔名）。新來源設定會安全儲存，回應會提供 `source_id`，之後可在重試請求使用，不必再次傳送憑證。左側「API 整合」頁選擇專案後，呼叫範例中的 Project ID 已自動代入網址。

`auto-build` 的 `status` 包含：`ai_unavailable` 表示 AI 未成功分析，本次不發布；`changes_required` 表示來源需先補上穩定唯一主鍵；`review_required` 表示 AI 找到目標鍵唯一、尚待使用者確認的推測關係，呼叫端確認後將對應 `candidate_id` 放入 `confirmed_relation_ids` 重試；`published` 表示欄位 Mapping 已驗證並建立 Mapping 版本。資料庫明確宣告的外鍵由 Adapter Schema 自動加入 Mapping，不需確認。目標欄非唯一的樣本重疊候選不會建立關係，也不會阻擋發布。當 `include_samples` 為 `false`（預設）時，樣本不送至 LLM，API 回應亦不含樣本預覽；後端仍會使用有限樣本計算關聯候選。

`header_policy: "repair"` 讓上傳的 CSV／TSV／XLSX 遇到空白或重複欄名時自動修正而非拒絕：無欄名且整欄無資料的欄位刪除，無欄名但有資料的欄位命名為 `欄位_<欄位置>`，重複欄名依序改為 `<欄名>_2`、`<欄名>_3`；原檔另存於上傳目錄，回應的 `sources[].header_repairs` 列出每項修正。`on_table_error: "skip"` 讓無法讀取、無法解析或缺可用主鍵的資料表被略過並列在 `skipped_tables`（含 `ref`、`tables`、`code`、`message`），其餘資料表照常發布；整批都無法處理時回 `status: "skipped"`。兩者預設分別為 `reject` 與 `fail`，維持原行為。上傳檔會先全部檢查完才登錄來源，因此單一檔案失敗不會留下同批未使用的來源。回應另含 `timings`，列出上傳解析、表格分析、關聯排序與抽樣、AI、驗證、發布、概念圖與索引排程各步驟秒數。

範例：

```bash
curl -X POST "https://your-host/api/v1/projects/PROJECT_ID/query" \
  -H "Authorization: Bearer svkg_YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"question":"有哪些尚未完成的維護工單？"}'
```

請將 Key 存在呼叫端的 Secret Manager／環境變數，不要放入瀏覽器程式碼、版本庫或 URL。正式對外服務仍應使用 HTTPS 並限制網路入口；系統同時限制每 Key 呼叫頻率及 AI 查詢步數／結果預算。

## Builder API

### 專案、範本、概覽及版本

| Method / Path | 查詢／Body | 成功回應與行為 |
|---|---|---|
| `GET /builder/projects` | — | `{projects: Project[]}`；Project 含 `id`, `name`, `description`, `created_at`, `updated_at`，以及 `source_count`（資料來源數）與 `entity_count`（資料類型數；Mapping 無法讀取時為 `null`）。 |
| `POST /builder/projects` | `{name: string (1–120), description?: string (≤500), import_legacy_mappings?: boolean}` | 新建專案並回傳 Project。若 `import_legacy_mappings=true`，複製舊版全域 Mapping 作為起始內容。 |
| `GET /builder/templates` | — | `{templates: MappingTemplate[]}`。範本目錄讀取錯誤為 500。 |
| `GET /builder/projects/{project_id}/overview` | — | `{project, source_count, entity_count, relation_count, latest_mapping_version, draft_status, latest_job, builds}`。`draft_status`: `no_draft`／`unpublished`／`published`。 |
| `GET /builder/projects/{project_id}/mapping-versions` | — | `{versions: MappingVersionSummary[]}`。 |
| `GET /builder/projects/{project_id}/mapping-versions/{version}` | path `version: int` | Mapping 版本完整快照（含 mappings、identity alignments、建立時間等）。 |
| `POST /builder/projects/{project_id}/mapping-versions/{version}/restore` | — | 還原 YAML 與該版本的概念對齊設定，保留異動紀錄；回 `{status: "restored_to_draft", project_id, version, mapping_count}`。不建立新版本；還原後會影響後續查詢。概念對齊還原失敗時回復原 YAML。 |
| `GET /builder/projects/{project_id}/mapping-yaml` | `entity?` | `{yaml, revision, entities}`。整個模型（或單一資料類型）的可編輯 YAML，以 `---` 分隔；不含 `project_id`、建立時間、圖譜資料夾及連線設定。 |
| `POST /builder/projects/{project_id}/mapping-yaml/check` | `{yaml_text, scope: "project"\|"entities", source_map: {原來源 ID: 本專案來源 ID}, base_revision}` | 只檢查不儲存，回 `{status, errors, warnings, changes, sources_required, sources}`。`status`：`invalid`／`sources_required`／`unchanged`／`ready`。`scope=project` 時，YAML 沒有列出的資料類型視為移除；`entities` 只新增或更新。會連線來源，確認異動資料類型的資料表與欄位存在。 |
| `PUT /builder/projects/{project_id}/mapping-yaml` | 同上 | 重新檢查，通過後儲存並直接發布新版本；回發布結果、`changes` 與 `backup_version`。修改前的內容若尚未發布，會先保存成一個版本。檢查未通過為 400，`base_revision` 已過期為 409。 |

常見錯誤：專案或 Mapping 版本不存在為 404。

### 資料來源與 Schema 探索

| Method / Path | 查詢／Body | 成功回應與行為 |
|---|---|---|
| `POST /builder/source/schema` | `{source_type?: "sqlite"|"postgresql"|"google_sheets"|"http_json", path?: string, config?: object}` | 回傳來源 Adapter 的 schema 描述（表格／欄位與型別等，依 Adapter 而異）。HTTP JSON API 僅接受公開 HTTPS GET；錯誤為診斷格式 4xx／5xx。 |
| `POST /builder/source/http-json/openapi-preview` | `{spec_text: string}`，JSON／YAML 規格最多 1 MB | 離線解析 OpenAPI 3.0／3.1 檔案，回傳 GET 端點清單；不會讀取外部 `$ref` 或呼叫規格中的 API。 |
| `POST /builder/projects/{project_id}/data-preflight` | `{source_id, table, include_samples?}` | 唯讀分析指定來源資料表，回傳剖析摘要、同專案跨表關係候選、LLM／規則式建議與最多 10 列預覽。欄位剖析最多讀取 10 列；關係比對來源與目標表各最多讀取 20 列，回傳抽樣範圍、匹配覆蓋率、重複鍵數及目標 Mapping 狀態。省略 `include_samples` 或設為 `false` 時不將樣本值送給 LLM；`true` 才提供少量樣本。 |
| `POST /builder/projects/{project_id}/data-preflight/preview` | `{source_id, table, transformations?, generate_platform_id?}` | 只重算唯讀預覽；僅接受 `trim_whitespace`、`blank_to_null`。`generate_platform_id` 只加入 `PREVIEW-*` 展示值，不保存、不保證下次相同，也不可當正式主鍵。 |
| `POST /builder/projects/{project_id}/data-preflight/confirm` | `{source_id, table, entity_name, key_strategy, identity_columns?, transformations?, confirmed_relation_ids?}` | 確認後建立獨立整理 SQLite 資料集及 prepared source；外部來源不修改。重新計算並驗證已確認的候選 ID，將關係意圖保存於新來源 config。可解析至既有 Entity 的意圖會在建置頁形成 Relation 草稿；尚未 Mapping 的目標保留待解析。 |
| `POST /builder/projects/{project_id}/data-preflight/key-check` | `{source_id, table, column}` | 使用來源完整資料驗證單欄主鍵候選，回傳總列數、空值與重複摘要。 |
| `POST /builder/projects/{project_id}/imports` | Raw file body; header `X-Filename` | 上傳並保存 CSV、TSV 或 XLSX 原始檔至該專案暫存區，單檔上限 20 MB。回傳檔案資訊與工作表／資料表清單；不建立正式來源或圖譜。 |
| `GET /builder/projects/{project_id}/imports` | — | 列出專案暫存檔案及可用工作表／資料表。 |
| `DELETE /builder/projects/{project_id}/imports/{upload_id}` | — | 刪除上傳原始檔；若已綁定 Mapping，回傳 409，需先解除 Mapping。相同檔名再次上傳會新增版本，不會自動替換現行來源。 |
| `POST /builder/projects/{project_id}/imports/{upload_id}/preflight` | `{table, include_samples?}` | 對暫存檔指定工作表做唯讀剖析、建議、同專案來源／其他上傳表候選關係及預覽。欄位剖析最多 10 列；關係比對兩側各最多 20 列，回傳抽樣範圍與鍵值統計。省略 `include_samples` 或設為 `false` 時不把樣本值送給 LLM；`true` 才提供少量樣本。 |
| `POST /builder/projects/{project_id}/imports/{upload_id}/key-check` | `{table, column, transformations?}` | 在完整上傳檔上驗證主鍵候選；可帶入預覽中選取的整理規則。 |
| `POST /builder/projects/{project_id}/imports/{upload_id}/preview` | `{table, transformations?, generate_platform_id?}` | 重算唯讀預覽；僅接受 `trim_whitespace`、`blank_to_null`。不修改或另存原始檔。 |
| `POST /builder/projects/{project_id}/imports/{upload_id}/register` | `{table, entity_name, key_strategy, identity_columns?, transformations?, confirmed_relation_ids?}` | 使用者確認後建立獨立整理 SQLite 資料集及 prepared source。後端重新計算候選，拒絕已失效／不屬於此表的候選 ID；關係意圖保存於 source config。建置頁可預選此來源並將已 Mapping 目標形成 Relation 草稿；原始檔不變。預覽 ID 不可登記為正式主鍵。 |
| `GET /builder/sources?project_id={id}` | `project_id` optional | `{sources: SourceProfile[]}`；未帶 ID 時列出所有來源。 |
| `POST /builder/sources` | `{project_id?: string, source_id?: string, name: string (1–120), source_type: string, config: object}` | 新增或更新來源 Profile。SQLite config 需 `path`；PostgreSQL 需 `host`, `database`, `username`, 以及加密保存的密碼或伺服器 `credential_ref`；Google Sheets 需 `spreadsheet_id` 與憑證；HTTP JSON API 需 `base_url`, `auth_type`, `resources`，Token／API Key／Basic 憑證會另行加密保存；專案上傳檔可用 `uploaded_file` 與 `{upload_id, table_name?}`。HTTP JSON resource 含 `name`, collection `path`, optional `records_path`, `pagination`, `params`, `filter_params`, OpenAPI `api_parameters` 與 optional `lookup`；詳細 JSON 範例見 [自訂 HTTP JSON API 來源教學](../frontend/public/docs/HTTP_JSON_API_SOURCE_TUTORIAL.md)。回傳來源 Profile 時不回傳憑證。 |
| `PUT /builder/sources/{source_id}` | SourceProfileRequest | 支援 SQLite、PostgreSQL、Google Sheets、HTTP JSON API、專案上傳檔；禁止變更專案及來源類型。未提供新 API 憑證時可沿用同類型既有加密憑證。 |
| `POST /builder/sources/{source_id}/schema?project_id={id}` | required query `project_id` | 以已儲存設定和程序內憑證讀取 schema；不符專案或來源不存在為 404，讀取失敗為 400。前端用於連線檢查及重新載入已儲存來源。 |
| `DELETE /builder/sources/{source_id}` | — | `{status: "deleted", id}`；只刪除平台中的來源設定，不刪原始資料庫。 |
| `POST /builder/sources/{source_id}/active?active={bool}` | query `active` | 啟用／停用來源，回傳更新後 SourceProfile。 |

SourceProfile 的回應欄位主要為 `id`, `project_id`, `name`, `source_type`, `config`, `active`, `created_at`, `updated_at`。請勿將資料庫密碼視為可由 GET 取回的設定。

### Mapping、驗證、預覽及發布

| Method / Path | 查詢／Body | 成功回應與行為 |
|---|---|---|
| `GET /builder/mappings?project_id={id}` | required `project_id` | `{count, mappings}`。每個 Mapping 含 `entity`, `label`, `description`, `source`, `ingestion`, `properties`, `relations`。尚無 YAML 的新專案回空列表。 |
| `POST /builder/projects/{project_id}/schema-description` | `{entity, label?, description?, properties?, relations?}` | 根據該 Entity 欄位、關係及專案內其他 Mapping 產生可編輯的繁體中文語意描述；不讀取來源資料列。模型未設定為 503，產生失敗為 502。 |
| `PUT /builder/mappings` | `{project_id: string, mappings: Mapping[]}`；至少一筆 | 以 Entity 名稱合併／更新專案 Mapping，不在此次請求中的既有 Entity 會保留。回 `{status: "saved", project_id, count, project_entity_count}`。 |
| `POST /builder/projects/{project_id}/validate-mappings` | BuildRequest：`{project_id?: string, source_id?: string, source_path?: string, reset?: bool, mode?: string}` | `{valid: bool, errors: string[], warnings: string[]}`。檢查來源表／欄位、PK、Mapping relation 目標／FK／target key 唯一性、顯示欄位與未匹配鍵。來源無法解析為 400。 |
| `POST /builder/projects/{project_id}/build-preview` | 同上 BuildRequest | `{entities: ...}`，回傳依來源讀取的 Mapping 資料品質預覽。 |
| `POST /builder/build` | BuildRequest；`project_id` 必填，通常指定 `source_id` 或 `source_path` | 重新驗證 Mapping 與概念對齊後發布版本，建立已完成的 job；回 `{job_id, status: "done", mapping_version, schema_index}`。設定 Embedding 時排入 Schema 索引背景更新；未設定時使用詞彙檢索。驗證失敗為 400，detail 含 message/errors/warnings；不建立來源資料快照。 |
| `GET /builder/build/{job_id}` | path job ID | 回傳 job 狀態、logs、error、result 等；不存在為 404。 |

### 文件處理流程

| Method / Path | 查詢／Body | 成功回應與行為 |
|---|---|---|
| `GET /builder/projects/{project_id}/pipelines` | — | `{pipelines: DocumentPipeline[]}`；回傳專案的流程定義。 |
| `POST /builder/projects/{project_id}/pipelines` | `{name, definition: {id?, nodes, edges}}` | 新增或更新線性流程；需含來源、解析、切分、抽取及審核節點。抽取設定需提供唯一 Entity 名稱及 1–20 個欄位。 |
| `POST /builder/projects/{project_id}/pipelines/{pipeline_id}/run` | `{files: [{name, content_base64}]}`；最多 10 檔，單檔 8 MB | 解析文件、切分並呼叫模型抽取，最多處理 100 個文字片段及 500 筆候選資料，建立 `awaiting_review` 執行紀錄。支援 TXT、Markdown、CSV、HTML、DOCX、PDF；PDF 需安裝 `pypdf`。模型環境變數未設定為 503。 |
| `GET /builder/projects/{project_id}/pipelines/{pipeline_id}/runs` | — | `{runs: DocumentPipelineRun[]}`；回傳該流程最近 50 次執行。 |
| `GET /builder/projects/{project_id}/pipelines/{pipeline_id}/runs/{run_id}` | — | 回傳指定執行紀錄及候選結果。 |
| `POST /builder/projects/{project_id}/pipelines/{pipeline_id}/runs/{run_id}/review` | `{records: CandidateRecord[]}` | 儲存人工修改及 `approved` 勾選狀態，執行狀態變為 `reviewed`。 |
| `POST /builder/projects/{project_id}/pipelines/{pipeline_id}/runs/{run_id}/publish` | — | 將已勾選候選列追加到流程生成的專案 SQLite 來源，首次發布時新增 Entity Mapping；回 `{status, entity, source, records}`。後續執行需維持已發布 Entity 與欄位不變。 |

流程定義和執行紀錄存於平台狀態資料庫。可選概念對齊節點會將指定抽取欄位與既有 Entity 欄位做明確字串比對，唯一匹配才建立 Mapping relation；未匹配或有歧義的候選仍由人工決定。執行輸出包含來源文件名稱、切分段落序號與文字摘錄；此版本未提供 OCR、向量檢索、任意程式節點或分支／平行處理。文件內容會送到設定的模型服務。

Mapping 結構（簡化）：

```json
{
  "project_id": "...",
  "entity": "MaintenanceTickets",
  "label": "維護工單",
  "source": {"table": "maintenance_tickets"},
  "display_property": "ticket_no",
  "ingestion": {"source_id": "...", "source_table": "maintenance_tickets", "primary_key": "ticket_no"},
  "properties": {"ticket_no": {"column": "ticket_no"}, "detail": {"column": "detail"}},
  "relations": {
    "related_to": {
      "target": {"entity": "Assets"},
      "ingestion": {"foreign_key": "asset_code", "target_key": "asset_code"},
      "display": {"property": "name"}
    }
  }
}
```

`display_property` 是選填的語意欄位名稱；知識圖譜實例節點會顯示它對應的值。欄位為空時退回 Mapping 主鍵；未設定時優先選 `name`、`title`、`label`，否則使用主鍵。

### Identity Mapping

| Method / Path | 查詢／Body | 成功回應與行為 |
|---|---|---|
| `GET /builder/entity-alignments?project_id={id}` | required `project_id` | `{alignments: IdentityMapping[]}`。 |
| `GET /builder/entity-alignments/audit-events?project_id={id}` | required `project_id` | `{events: IdentityMappingAuditEvent[]}`。 |
| `POST /builder/entity-alignments/preview` | IdentityMappingRequest | 回傳鍵值比對預覽：匹配／未匹配／空值／重複統計及樣本、`one_to_one_valid`。不儲存。 |
| `POST /builder/entity-alignments` | IdentityMappingRequest | 僅一對一驗證成功才儲存，回 IdentityMapping。驗證失敗為 409，`detail` 含 `message` 與 `preview`。 |
| `DELETE /builder/entity-alignments/{alignment_id}?project_id={id}` | required project ID | `{status: "deleted", id}`；找不到為 404。 |

IdentityMappingRequest：`{project_id, source_entity, target_entity, source_column, target_column, label?, relation_type?, normalization_rule?}`。正規化目前支援 `exact`, `trim`, `trim_casefold`；欄位需是 Mapping 映射欄或主鍵，兩個 Entity 必須不同。

### 舊版相容性 Mapping API

以下路由仍在程式中，但新的專案工作流程使用 `/mappings`、`/projects/.../validate-mappings` 與 `/build`：

| Method / Path | 用途 |
|---|---|
| `GET /builder/preview` | 預覽舊版全域 Mapping 的 Entity／Relation 結構；不接受 project ID。 |
| `GET /builder/mapping/{entity}?project_id={id}` | 讀取單一 Mapping。 |
| `POST /builder/mapping` | 以 MappingRequest 寫入單一 Mapping。 |
| `DELETE /builder/mapping/{entity}` | 刪除舊版全域 Mapping；此路由不帶 project ID，不應用於專案 Mapping 管理。 |

### Query 與圖譜

| Method / Path | 查詢／Body | 成功回應與行為 |
|---|---|---|
| `POST /query/ask` | `{project_id: string, question: string, expand_identity_mappings?: bool, conversation_history?: [{role, content}]}` | 先以專案範圍檢索相關 Schema，再由 ReAct 模型選用 `search_records`, `count_records`, `group_count_records` 等工具；需要額外 Entity 時模型可呼叫 `search_schema`。模型未設定時 503；其他錯誤可能由查詢流程回成 `{success:false,...}`。 |
| `GET /query/audit-events?project_id={id}` | required `project_id` | `{events: QueryAuditEvent[]}`。 |
| `GET /query/graph?project_id={id}` | required `project_id` | Entity schema graph：`{nodes: [{id,label,properties,searchable_properties,source_profile_id,source_name}], edges: [{source,target,label,...}], model_revision}`。revision 用來偵測模型／來源設定變更，避免還原過期圖譜快取。新專案回空圖譜，未知專案為 404。 |
| `GET /query/graph/projection?project_id={id}&limit=120` | `limit` optional；Service 會限制投影範圍 | 真實資料節點／邊：`{nodes, edges, count}`。無有效來源為 400。 |
| `GET /query/graph/projection/records?project_id={id}&entity={entity}&limit=50&keyword={text}` | `project_id`, `entity` required | `{entity, primary_key, editable_fields, data, count}`；取 Entity 實例列表，可用 keyword 搜尋。limit 上限 100。 |
| `PATCH /query/graph/projection/records/{entity}?project_id={id}` | `{source_id: any, changes: {column: value}, expected: {column: old_value}}` | 更新允許編輯的映射欄位並做 optimistic conflict check；回 `{entity, primary_key, label, data}`。主鍵、關係鍵、Identity Mapping 鍵不可編輯。 |
| `GET /query/graph/projection/entity?project_id={id}&entity={entity}&limit=50&offset=0` | `project_id`, `entity` required；`limit` 1–50，`offset` 0–50,000 | 讀取一批 Entity 實例：`{nodes, edges, pagination: {offset, limit, returned, next_offset, has_more}}`。`has_more` 由 Adapter 多讀取一筆判斷；來源 API 本身若不支援可辨識的分頁，平台無法確認其未回傳的資料。 |
| `GET /query/graph/concepts/{entity}/mapping?project_id={id}` | `project_id` required | 回傳概念節點 Mapping、可讀 YAML 與安全的 `read_settings` 摘要（HTTP JSON API 才有）；不回傳來源憑證。 |
| `GET /query/graph/projection/neighbors?project_id={id}&entity={entity}&source_id={id}&limit=20` | 三個參數 required | 展開資料節點沿 Mapping relation 的相鄰節點／邊：`{nodes, edges}`；每條關係 limit 上限 30。 |

`/query/ask` 成功查詢主要回應：

```json
{
  "success": true,
  "type": "query",
  "reply": "自然語言回答",
  "result": {"data": [], "count": 0, "lineage": {}},
  "translated_query": {"tool_calls": []},
  "adaptive_summaries": []
}
```

Schema 導航先用 Embedding 找相關 Entity；Embedding 設定為 `MY_EMBEDDING_BASE_URL`, `MY_EMBEDDING_MODEL`, `MY_EMBEDDING_API_KEY`。索引在平台狀態 SQLite 中按專案隔離，只包含 Mapping Schema，不包含資料列或來源憑證。若 Embedding 未設定或服務不可用，會回退詞彙檢索。ReAct 模型若需要未提供的 Entity，呼叫 `search_schema`，參數為 `{query: string, limit?: 1..10}`；專案範圍由伺服器綁定，工具不接受 `project_id`。

計數問題（例如「共有幾筆」）會由 ReAct 模型呼叫 `count_records`；底層 Adapter 使用來源端精確計數（SQLite／PostgreSQL）或對 Google Sheets 等來源採其支援的計數方式，不受一般列資料回傳上限影響。回應的 `result` 會包含 `aggregation: {"operation":"row_count","value":N,"exact":true}`、`count: N`，且 `data` 為空陣列。此處的「總筆數」指符合 Mapping 主鍵與篩選條件的有效紀錄數，不是來源表中主鍵空白的列數。

詢問資料分布時模型呼叫 `group_count_records(entity, group_by, filters?)`，底層 Adapter 依指定 Mapping 欄位回傳各組精確筆數。若要回答「每筆 A 各有幾筆關聯 B」，ReAct 模型先查 A，再將取得的關聯鍵作為 B 的篩選條件查詢或計數；關係方向與欄位由 Mapping Schema 提供，模型自行決定下一步。結果仍是唯讀，不會寫入來源。

一般聊天回應為 `{success:true, type:"chat", reply}`。部分失敗可同時帶 `success:false`, `error`, `result`（最後成功結果，可能為 null）、`translated_query` 及 `adaptive_summaries`。診斷摘要提供已執行步驟、Entity、來源、筆數與可用 Mapping handoff，不應包含 executor 保留的 raw handoff keys。

## 常見 HTTP 狀態碼

| Code | 意義 |
|---|---|
| 200 | 成功（含部分 query 失敗時可能仍以 200 回傳 `success:false`） |
| 400 | 請求欄位／來源設定／Mapping 驗證或來源讀寫錯誤 |
| 401 | 網站未登入，或外部 API Key 無效、已撤銷／過期 |
| 403 | 使用者／API Key 無指定專案權限，或 Key 不具所需 scope |
| 404 | 專案、來源、Mapping version 或 job 不存在 |
| 409 | Identity Mapping 一對一驗證未通過 |
| 429 | 外部 API Key 超過每分鐘 30 次呼叫限制 |
| 503 | AI 查詢所需模型環境變數未設定 |

## 實作注意事項與目前落差

- API schema 並非全部以嚴格 Pydantic response model 約束；請以本文的欄位說明和實際 JSON 為準。
- 資料來源頁依 SQLite、PostgreSQL、Google Sheets 或 HTTP JSON API 顯示對應編輯欄位，並可用已儲存設定檢查連線。
- `POST /builder/sources` 的開發用 PostgreSQL `password` 只供建立連線使用，不寫入回傳 Profile 的 config；正式部署建議使用環境變數名稱作為 `credential_ref`。
- 舊 relation-rule 表格仍可能為歷史資料遷移保留；新的正式關係來源是 Mapping YAML。
- 外部 API Key 目前僅開放 AI 查詢 scope，不代表可呼叫 Builder API，也不支援跨專案使用。
- API Key 可由左側「API 整合」頁管理，需選擇使用者有權存取的專案；正式對外服務仍需 HTTPS 與網路控管。
