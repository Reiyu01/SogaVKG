# SogaVKG 完整技術文件

> **文件定位**：這份文件是 SogaVKG 的單一技術總覽，可直接交給其他人或 AI agent 撰寫計畫書、提案書、簡報或系統說明。內容以 2026-12-10 的 `main` 分支程式碼為準（as-is），並明確區分「已實作」、「部分實作」與「尚未實作」。
>
> **給撰寫計畫書的 agent**：
> 1. 描述系統能力時，只引用第 5 節「已實作」與第 16 節的對照表；標記為「部分」或「未實作」的項目只能寫成「規劃」或「下一階段」。
> 2. 數字（測試數、資料表數、路由數）取自第 14 節的實測結果，請照抄而不要推估。
> 3. 第 15 節的限制與風險是誠實揭露的素材，可放進「風險與因應」章節。
> 4. 需要更細的模組契約時，依第 19 節索引查閱各目錄的 README。

---

## 目錄

1. [一句話定位與要解決的問題](#1-一句話定位與要解決的問題)
2. [核心概念](#2-核心概念)
3. [系統架構](#3-系統架構)
4. [技術堆疊](#4-技術堆疊)
5. [已實作功能清單](#5-已實作功能清單)
6. [使用者流程](#6-使用者流程)
7. [資料與持久化](#7-資料與持久化)
8. [Mapping 規格](#8-mapping-規格)
9. [AI 查詢架構](#9-ai-查詢架構)
10. [文件流程、自動化與協作](#10-文件流程自動化與協作)
11. [外部整合 API 與批次工具](#11-外部整合-api-與批次工具)
12. [安全設計](#12-安全設計)
13. [部署與設定](#13-部署與設定)
14. [測試、CI 與實測結果](#14-測試ci-與實測結果)
15. [已知限制與風險](#15-已知限制與風險)
16. [已實作與規劃對照](#16-已實作與規劃對照)
17. [發展歷程](#17-發展歷程)
18. [名詞表](#18-名詞表)
19. [文件索引](#19-文件索引)

---

## 1. 一句話定位與要解決的問題

**SogaVKG（Soga Visual Knowledge Graph）是一個「不搬資料」的知識圖譜平台**：在既有的資料庫、試算表與 API 之上建立一層語意模型（Mapping），即時把表格資料投影成可瀏覽、可查詢的知識圖譜，並讓使用者用自然語言提問。

### 要解決的問題

| 問題 | 現況痛點 | SogaVKG 的做法 |
| --- | --- | --- |
| 資料孤島 | 資料散落在 SQLite／PostgreSQL、Google Sheets、Excel、HTTP API 與文件中，欄位名稱不一致（例如 `asset_code`、`設備編號`、`設備代碼`）。 | 以 Mapping 把不同來源的欄位對應到同一組業務概念（Entity／Property／Relation），並以 Identity Mapping 標示跨來源的同一概念。 |
| 搬遷成本 | 傳統圖資料庫方案要先把資料複製到專屬儲存層，再維護同步。 | **即時投影**：圖譜節點由來源 adapter 在讀取時產生，不複製到圖資料庫。平台只保存 Mapping、設定與稽核等中繼資料。 |
| 查詢門檻 | 一般使用者不會寫 SQL，也不知道表格之間的外鍵。 | AI 查詢代理人只能透過 Mapping 白名單內的工具讀資料，使用者用中文提問即可。 |
| AI 可信度 | 讓 LLM 直接產生 SQL 容易誤解欄位、越權或注入。 | LLM 只能呼叫受控工具（搜尋 schema、查列表、計數、分組計數），欄位與實體必須存在於 Mapping；每次查詢寫入稽核紀錄。 |
| 書面知識難以查詢 | 操作手冊、PDF 中的知識無法和表格資料一起查。 | 文件流程以 LLM 抽取結構化列，**人工審閱核准後**才發布為專案來源並建立 Mapping。 |

平台不綁定產業。現有示範資料涵蓋校園資產管理（設備、位置、分類、借用、維修）與製造業供應鏈（物料、庫存、產品、BOM、訂單、供應商、工單）。

---

## 2. 核心概念

| 概念 | 說明 |
| --- | --- |
| **專案（Project）** | 資料來源、Mapping、版本、圖譜、AI 查詢、文件流程與自動化的隔離單位與權限範圍。 |
| **資料來源（Source profile）** | 一筆來源設定：類型（`sqlite`、`postgresql`、`google_sheets`、`http_json`、`uploaded_file`、`prepared_dataset`）、連線資訊與憑證參照。 |
| **Entity（實體）** | 一類業務事物，例如設備、人員、訂單。一個 Entity 對應一張來源表。 |
| **Property（屬性）** | Entity 的欄位，對應到來源欄位，可設定型別、顯示名稱、是否可搜尋、是否建立詞彙索引。 |
| **Relation（關係）** | Entity 之間的連線，以外鍵欄位（`foreign_key`）對應目標 Entity 的鍵（`target_key`）。可跨來源。 |
| **Identity Mapping（概念對齊）** | 標示兩個 Entity 代表同一概念（例如 `GoogleSheetAsset.asset_code ↔ Asset.asset_code`），在概念圖以 `CONCEPT_EQUIVALENT_TO` 呈現。 |
| **Mapping** | 以上定義的 YAML 檔，每個 Entity 一份，是整個平台的語意契約。 |
| **Mapping 版本** | 發布時建立的版本快照，存於平台資料庫，可檢視與還原。 |
| **即時投影（Live projection）** | 圖譜節點與關係在讀取時由 adapter 依 Mapping 從來源產生，不另外匯入圖資料庫。 |
| **整理資料集（Prepared dataset）** | 上傳檔或外部來源經使用者確認的清理規則與識別鍵策略後，物化成的平台管理資料表，可作為建置來源。 |

---

## 3. 系統架構

### 3.1 元件與資料流

```mermaid
flowchart LR
    UI["React 前端<br/>專案工作區"]
    CLI["批次 CLI／外部系統"]
    API["FastAPI<br/>路由、權限、中介層"]
    Build["建置：來源探勘、預檢、<br/>Mapping 驗證與發布"]
    Query["查詢：概念圖、即時投影、<br/>AI 代理人"]
    Doc["文件流程：抽取、審閱、發布"]
    Runner["自動化執行器"]
    Worker["自動化 worker<br/>（獨立程序）"]
    Adapter["來源 Adapter 層"]
    Source["SQLite／PostgreSQL／<br/>Google Sheets／HTTP JSON"]
    Files[("專案 Mapping YAML<br/>semantic/projects/")]
    Imports[("上傳原檔、列快取")]
    State[("平台資料庫<br/>PostgreSQL 或 SQLite")]
    Model["OpenAI 相容 LLM<br/>與 Embedding"]
    Actions["Gmail／Sheets／Calendar／Webhook"]

    UI -->|"Cookie＋HTTP／SSE"| API
    CLI -->|"Bearer API Key"| API
    API --> Build & Query & Doc & Runner
    Worker -->|"輪詢、認領"| State
    Worker --> Runner
    Build --> Files & Imports & State
    Query --> Files & State
    Build & Query & Runner --> Adapter
    Adapter --> Source & Imports & State
    Build & Query & Doc --> Model
    Doc --> Files & State
    Runner --> State & Actions
```

### 3.2 分層

| 層級 | 位置 | 職責 |
| --- | --- | --- |
| 前端 | `frontend/src/` | React 19 單頁應用：登入、專案列表、專案工作區（概覽、資料來源、文件流程、資料模型、知識圖譜、AI 查詢）、資料導入、資源庫、團隊、通知、自動化、API 整合、使用教學、管理者控制台。 |
| API | `backend/app/api/` | FastAPI 路由。`builder.py`（專案、來源、導入、Mapping、建置、外部 Auto-build）、`query.py`（概念圖、投影、AI 查詢、SSE）、`pipelines.py`（文件流程）、`automation_flows.py`、`auth.py`、`teams.py`、`notifications.py`、`resource_library.py`。 |
| 服務 | `backend/app/services/` | 預檢、整理資料集、Mapping 存取、對齊、品質預覽、圖譜投影、Schema 導航、詞彙索引、AI 代理人、聯邦查詢、自動化執行、Google 整合、通知。 |
| 語意層 | `backend/app/semantic/` | `SemanticMapper` 載入 Mapping、產生給 LLM 的 schema 描述、Mapping 版本差異。 |
| 來源 Adapter | `backend/app/adapters/` | 統一的 `SourceAdapter` 介面：探勘 schema、分批讀取、條件查詢、搜尋、計數、分組、選用的寫回。 |
| 持久化 | `backend/app/repositories/`、`backend/app/core/` | `PlatformStateRepository` 存取平台資料庫；`database.py` 提供 SQLite／PostgreSQL 共用連線層；`migrations.py` 啟動時執行 Alembic。 |
| 背景程序 | `backend/app/workers/` | `automation_worker` 輪詢排程與資料變更觸發的自動化流程。 |
| 工具 | `tools/` | Google Sheets／Google Drive 批次 Auto-build CLI。 |

### 3.3 執行程序

正式環境需要兩個長駐程序，共用同一個平台資料庫：

1. **API**：`uvicorn app.main:app`（在 `backend/`）。啟動時載入設定、執行 Alembic 升級、建立／提升管理者帳號、掛載權限中介層、請求大小限制與 CORS。
2. **自動化 worker**：`python3 -m app.workers.automation_worker`（在 `backend/`）。每輪認領到期流程，處理完後等待 5 秒。

前端建置成靜態檔，由反向代理或同源部署提供。

---

## 4. 技術堆疊

| 類別 | 技術 |
| --- | --- |
| 後端語言與框架 | Python 3.12、FastAPI、Uvicorn、Pydantic |
| 資料存取 | SQLAlchemy Core、psycopg 3（PostgreSQL）、sqlite3、pandas、openpyxl |
| 結構遷移 | Alembic（`backend/migrations/`，目前 2 個版本：`0001_baseline`、`0002_managed_table_schemas`） |
| AI | LangChain 1.x、langchain-openai，相容 OpenAI API 的任意模型服務（可自架）；選用 OpenAI 相容 Embedding |
| 外部服務 | gspread＋google-auth（Sheets／Drive）、Google OAuth（Gmail、Sheets、Calendar）、SMTP |
| 安全 | cryptography（Fernet 加密來源憑證與 OAuth token） |
| 文件處理 | pypdf |
| 前端 | React 19、React Router 7、Vite 8、@xyflow/react 12（圖譜繪製）、Noto Sans TC 內嵌字型 |
| 前端品質 | Oxlint、Node 原生測試執行器、Playwright 端對端測試 |
| 部署 | Docker Compose 範例（PostgreSQL 16）、`requirements.lock.txt` 鎖定雜湊安裝 |
| CI | GitHub Actions：後端測試（SQLite 與 PostgreSQL 各一次）、前端 lint／build／單元測試、Playwright E2E |

---

## 5. 已實作功能清單

以下皆可在目前程式中操作。

### 5.1 帳號、權限與協作

- 帳號登入（Cookie 工作階段）、管理者帳號由環境變數建立、自行註冊預設關閉。
- 管理者控制台：停用帳號、調整系統角色、重設密碼、將專案指派給使用者。
- 專案角色：`owner`、`manager`、`editor`、`viewer`（舊的 `member` 視同 `editor`），取擁有者、直接成員、團隊分享中的最高角色。
- 團隊：建立團隊、Email 邀請（SMTP，7 天有效）、成員角色、把專案分享給團隊。
- 專案 API Key：綁定專案與持有人，scope 為 `query:ai`、`ingestion:write`，可設期限、可撤銷，每把每分鐘 30 次。

### 5.2 專案工作區

- 專案列表（卡片顯示來源數、資料類型數、最後活動時間、分頁）。
- **一鍵建立範例專案**「校園資產管理（範例）」，內含示範 SQLite 與現成 Mapping。
- 專案概覽：來源、實體、關係統計、版本、建置紀錄、新手提示。
- 深色模式、手機版版面、無障礙標記、介面用語白話中文化。

### 5.3 資料來源

| 類型 | 能力 |
| --- | --- |
| SQLite | 探勘表、主鍵、外鍵、樣本；分批讀取；可寫回已 Mapping 的非鍵欄位。正式環境只允許 `SOGAVKG_SQLITE_ALLOWED_ROOTS` 內的路徑。 |
| PostgreSQL | 探勘 `public` schema；游標分批讀取、來源端查詢與分組；可寫回。私有網段需在 `SOGAVKG_POSTGRES_ALLOWED_CIDRS` 核准。 |
| Google Sheets／Drive Excel | 以 service account 讀取試算表或 Drive 中的 `.xlsx`；第一列為欄名；短期快取 schema 與資料快照以節省配額。唯讀。 |
| HTTP JSON | 設定公開 HTTPS 的 GET 端點作為虛擬資料表；可貼 OpenAPI 3.0／3.1 規格挑選操作；有頁數、筆數、容量、時間限制。唯讀。 |
| 上傳檔 | CSV、TSV、XLSX（單檔 20 MiB）；建立列快取加速分頁。 |
| 整理資料集 | 由導入流程物化；PostgreSQL 模式存在平台資料庫的獨立 schema（`pd_…`），否則為 SQLite 檔。 |

來源憑證以 Fernet 加密存平台資料庫，或以 `credential_ref` 指向後端環境變數；前端與 Mapping 不持有密碼。

### 5.4 資料導入與預檢（Mapping 之前）

- 統一處理上傳檔與既有來源；可單表或批次預檢。
- 欄位剖析、主鍵候選全表檢查（空值、重複），區分抽樣與全量結果。
- LLM 建議 Entity 名稱、主鍵策略與修改建議，並提供各來源類型（Google Sheets、Excel／CSV、PostgreSQL、SQLite）可照做的修改指引；**預設不把樣本值送給 LLM**，使用者可選擇開啟。
- 主鍵策略：來源鍵、複合鍵（產生穩定的命名空間平台 ID）、快照（隨機 UUID 寫入不可變快照）。
- 清理規則：`trim_whitespace`、`blank_to_null`；唯讀前後預覽。
- 跨表關係候選：顯示覆蓋率、重複鍵證據、目標是否已有 Mapping；使用者確認後帶入建置頁。
- 上傳檔的空白／重複欄名可自動修正（`header_policy: repair`）。

### 5.5 資料模型（Mapping）建置

- 六步驟精靈（可收合），從來源產生初始 Entity／Property／Relation。
- 內建 Mapping 範本（目前有「製造業供應鏈」），依表名與欄名候選自動比對。
- LLM 協助產生實體與欄位描述。
- 發布前驗證：欄位存在、關係目標存在、主鍵重複。
- 品質預覽：節點數、缺少主鍵、重複主鍵、未匹配關係。
- 發布建立 Mapping 版本與建置紀錄；可查看版本差異並還原。
- Identity Mapping：建立、預覽（完全匹配、未匹配、空鍵、重複鍵）、基數驗證（預設一對一，有重複鍵時阻擋發布）、可設定正規化規則。
- 已發布資料表之間的關係補建（relation backfill）。

### 5.6 知識圖譜

- 概念圖：整合 Mapping、來源與對齊的實體關係圖（有快取）。
- 實例圖：按 Entity 分頁載入節點（每頁 1–50）、關鍵字搜尋、展開鄰居與關係、節點顯示欄位可設定。
- 圖例依來源著色、手機版工具列。
- 在圖上編輯節點欄位並寫回 SQLite／PostgreSQL 來源（主鍵、關係鍵、對齊鍵受保護；採樂觀鎖比對舊值；寫入稽核）。

### 5.7 AI 查詢

- 專案內 AI 對話，可接續追問；SSE 串流顯示工具活動進度。
- 代理人工具：搜尋 schema、搜尋詞彙、搜尋紀錄、列出紀錄、計數、分組計數（詳見第 9 節）。
- Schema 導航：有 Embedding 設定時用向量排序，否則退回關鍵字比對。
- 專案詞彙索引：對設定 `vocabulary_index` 的欄位值建立索引，讓模型把口語詞對應到實際值。
- 每次查詢寫入稽核紀錄（查詢類型、Mapping 版本、實體、計畫摘要、筆數、耗時、錯誤）。
- 外部系統可透過 API Key 呼叫非串流 AI 查詢。

### 5.8 文件流程

- 上傳文件（含 PDF），LLM 抽取結構化候選列 → 人工審閱（核准／退回）→ 發布為專案來源並建立 Entity Mapping。
- 同一流程後續發布沿用首次發布的 Entity、欄位與對齊設定。
- 目前為線性流程，不是任意分支 DAG。

### 5.9 自動化流程

- 觸發方式：手動、Webhook（每流程獨立 token）、排程、資料異動偵測。
- 處理與動作節點 20 種：資料讀取 `entity_query`、`relation`；資料處理 `filter`、`condition`、`select_fields`、`sort_limit`、`aggregate`、`deduplicate`、`merge`、`batch`、`calculate_field`、`transform_field`、`validate_rows`；控制 `delay`、`approval`（人工核准）；動作 `notification`、`gmail_send`、`google_sheets_read`、`google_calendar_event`、`webhook_action`。
- 執行紀錄、等待核准狀態、平台通知（含個人已讀）。
- Google OAuth 由使用者授權；Webhook 動作只允許 `SOGAVKG_WEBHOOK_ALLOWED_HOSTS` 白名單內的公開 HTTPS 主機。

### 5.10 資源庫與個人工作區

- 個人來源與暫存匯入；批次預檢。
- 把來源或整個專案模型打包成可重用資源，套用到有編輯權的其他專案。

### 5.11 內嵌教學

- 使用教學頁與 6 份 Markdown 教學：資料導入 SOP／教學、資料表設計 SOP、HTTP JSON 來源教學、Auto-build API 教學、Schema 導航教學。

---

## 6. 使用者流程

```text
建立專案（或一鍵建立範例專案）
  → 新增資料來源（SQLite／PostgreSQL／Google Sheets／HTTP JSON／上傳檔）
  → 資料導入預檢：欄位剖析、主鍵檢查、AI 建議、關係候選
  → （可選）建立整理資料集
  → 資料模型精靈：Entity、主鍵、屬性、關係、Identity Mapping
  → 驗證 → 品質預覽 → 確認 → 發布 Mapping 版本
  → 知識圖譜瀏覽／編輯，或 AI 查詢
  → （可選）文件流程補充書面知識、自動化流程定期監控與通知
```

外部系統可跳過介面：用 `ingestion:write` API Key 呼叫 Auto-build，一次上傳多張表，由後端完成預檢、建議、驗證與發布；需要人工確認時回傳 `review_required`。

---

## 7. 資料與持久化

### 7.1 四種資料不可混淆

| 資料 | 位置 | 是否在 Git | 是否在平台資料庫 |
| --- | --- | --- | --- |
| 使用者的業務資料 | 使用者自己的 SQLite 檔、PostgreSQL、Google、HTTP API | 否 | 否（即時讀取） |
| 平台中繼資料 | 平台資料庫（PostgreSQL 或 SQLite） | 否 | 是 |
| **專案 Mapping YAML（生效中的模型）** | `SOGAVKG_PROJECT_MAPPING_DIR`，預設 `semantic/projects/{project_id}/mappings/` | **否（`.gitignore` 排除）** | **否**（只有「已發布的版本快照」在資料庫） |
| 平台管理的檔案 | `SOGAVKG_PROJECT_IMPORT_DIR`（上傳原檔、metadata、列快取、SQLite 模式整理資料集）、`SOGAVKG_DATA_DIR`（SQLite 模式文件流程結果） | 否 | PostgreSQL 模式下，整理資料集與文件結果改存資料庫 schema |

### 7.2 ⚠️ Mapping YAML 的位置與遺失風險

**這是最常踩到的坑。** 圖譜與 AI 查詢讀的是磁碟上的專案 Mapping YAML，不是資料庫：

- 預設路徑 `semantic/projects/` 相對於程式碼目錄，而且被 `.gitignore` 排除，**不會跟著 Git 走**。
- 換目錄、重新 clone、換機器或容器重建後，平台資料庫裡的專案、來源、版本紀錄都還在，但 YAML 不見了，**專案會變成沒有任何實體、圖譜是空的**。
- 平台資料庫只保存「發布時的 Mapping 版本快照」。還沒發布的草稿只存在 YAML，遺失就無法找回。

**預防**：正式環境務必把 `SOGAVKG_PROJECT_MAPPING_DIR` 設到程式碼目錄以外的持久化路徑（例如 `/var/lib/sogavkg/projects`），並與平台資料庫一起備份。搬機或換目錄時，連同這個目錄一起搬。

**補救**：若 YAML 已遺失但專案發布過，到專案「資料模型 → 版本」頁還原最近的版本（`POST /builder/projects/{id}/mapping-versions/{version}/restore`），系統會把該版本寫回 YAML 目錄。

### 7.3 平台資料庫

- 由 `SOGAVKG_DATABASE_URL` 決定。未設定時使用 `PLATFORM_STATE_DB_PATH`（預設 `backend/data/platform_state.db`）的 SQLite。正式環境建議 PostgreSQL。
- 結構由 Alembic 管理，API 與 worker 啟動時自動升級（PostgreSQL 用 advisory lock、SQLite 用鎖檔，避免多程序同時升級）。
- `database.py` 的共用連線層讓程式以 `?` 參數撰寫 SQL，連 PostgreSQL 時自動改寫參數、`LIKE` 改 `ILIKE`。
- 共 **38 張資料表**，依領域分組：

| 領域 | 資料表 |
| --- | --- |
| 帳號與存取 | `users`、`user_sessions`、`projects`、`project_members`、`teams`、`team_members`、`team_invitations`、`project_team_shares`、`api_keys`、`api_key_rate_limits` |
| 來源與建置 | `source_profiles`、`source_credentials`、`user_source_profiles`、`user_source_credentials`、`ingestion_jobs`、`auto_build_attempts` |
| 語意模型與索引 | `mapping_versions`、`entity_alignments`、`entity_alignment_audit_events`、`relation_rules`、`schema_vectors`、`project_vocabulary_terms` |
| 稽核 | `query_audit_events`、`graph_edit_audit_events` |
| 重用資源與文件 | `reusable_resources`、`document_pipelines`、`document_pipeline_runs` |
| 自動化與通知 | `automation_flows`、`automation_flow_runs`、`automation_notifications`、`notifications`、`notification_reads`、`automation_google_connections`、`automation_oauth_states`、`automation_approvals`、`automation_webhook_secrets`、`automation_change_snapshots`、`automation_change_checkpoints` |

- Mapping 版本在專案內遞增；第 1 版及每 32 版存完整定義，其餘存差異，讀取時由最近的完整版本還原。
- PostgreSQL 模式下另有 `managed_table_schemas` 記錄平台建立的資料 schema（`pd_…` 整理資料集、`doc_…` 文件流程結果），刪除專案時一併清理。

### 7.4 從 SQLite 搬到 PostgreSQL

SQLite 時期曾出現 `database is locked`（API 與 worker 同時寫入）與檔案損壞問題，因此平台資料庫已支援 PostgreSQL（PR #5、#7）。搬移工具 `backend/scripts/migrate_platform_state_to_postgres.py`：

1. 以 SQLite backup API 取一致快照，升級快照與目標結構。
2. 預檢 PostgreSQL 會拒收的資料（主鍵空值、整數欄存文字、NUL 字元、只差大小寫的重複 Email），有問題時不寫入（`--check` 只做到這步）。
3. 單一交易複製全部資料表（目標須為空），逐表比對列數與雜湊。
4. 把整理資料集與文件流程的 SQLite 檔搬進各自的 schema（失敗可用 `--data-only` 重跑，已搬過的會略過）。

原 SQLite 檔不會被修改；移除 `SOGAVKG_DATABASE_URL` 即可退回（切換後的新資料不會回寫）。`SOGAVKG_TOKEN_ENCRYPTION_KEY` 必須沿用原值。

**已知限制**：PostgreSQL 的識別字上限為 63 bytes。**欄位名稱超過 63 bytes 的整理資料集（常見於很長的中文欄名，UTF-8 每字 3 bytes，約 21 個中文字）無法建立對應的 PostgreSQL 資料表，會保留為 SQLite 檔**，仍可正常讀取，但不享有 PostgreSQL 的並行與備份優勢。

---

## 8. Mapping 規格

每個 Entity 一份 YAML，存於 `{SOGAVKG_PROJECT_MAPPING_DIR}/{project_id}/mappings/`。範例（取自範例專案）：

```yaml
entity: Asset                 # 實體名稱，AI 與 API 都用這個名稱
label: 設備                   # 介面顯示名稱
description: 校內設備與器材。  # 給使用者與 LLM 的說明
source:
  node_label: Asset
ingestion:
  source_id: <來源設定 ID>    # 指定讀取哪個專案來源（舊 Mapping 沒有時依類型自動找）
  source_type: sqlite
  source_table: assets        # 來源表
  primary_key: id             # 唯一且非空；空值列不會成為節點
display_property: name        # 節點顯示欄位，空值時退回主鍵
properties:
  name:
    column: name              # 來源欄位
    type: string              # string／number／boolean
    label: 名稱
    searchable: true          # 是否參與關鍵字搜尋（未勾選任何欄位時不做文字比對）
    vocabulary_index: false   # 是否建立詞彙索引供 AI 對應口語詞
relations:
  location:
    label: 存放位置
    relationship_type: HAS_LOCATION
    ingestion:
      foreign_key: location_id  # 本表欄位
      target_key: id            # 目標 Entity 的鍵；省略時用目標主鍵
    target:
      entity: Location          # 必須是同專案另一個 Mapping 的 entity
    display:
      property: name
```

- Mapping 範本（`backend/data/mapping_templates/*.yaml`）以 `table_candidates`、`primary_key_candidates`、`columns` 候選清單描述，套用時自動比對來源結構。
- Identity Mapping 與 Relation Rule 存平台資料庫，隨 Mapping 一起驗證、建立版本與還原。
- `semantic/mappings/` 是早期全域範例，只在建立專案時選擇匯入；現行專案不讀它。

---

## 9. AI 查詢架構

### 9.1 呼叫鏈

```text
使用者問題（AI 查詢頁，或外部 API）
  → POST /query/ask（JSON）或 /query/ask/stream（SSE）
  → 載入專案 Mapping → SemanticMapper → 產生 schema 描述
  → Schema 導航先找出相關實體（Embedding 或關鍵字）
  → NLQueryGraph：LangChain ReAct 代理人 + OpenAI 相容模型
      ↻ 模型選擇工具 → 後端驗證參數 → adapter 讀來源 → 結果回模型
  → 回答 + 工具活動軌跡 + 查詢稽核
```

### 9.2 代理人可用工具

| 工具 | 用途 |
| --- | --- |
| `search_schema` | 依問題搜尋相關實體與欄位說明 |
| `search_vocabulary` | 在專案詞彙索引中把口語詞對應到實際欄位值 |
| `search_records` | 關鍵字搜尋紀錄（只搜 `searchable` 欄位） |
| `list_records` | 依條件列出紀錄 |
| `count_records` | 依條件計數 |
| `group_count_records` | 依欄位分組計數 |

### 9.3 防護設計

- 模型不取得資料庫連線、密碼或 SQL 執行權；只能呼叫上述工具。
- 工具參數經 Pydantic 驗證；實體、欄位必須存在於專案 Mapping，不合法時回傳錯誤讓模型修正。
- 查詢一律限定在目前專案；跨來源的關係以鍵值交接（handoff），不混合來源資料。
- 串流只回報安全的工具活動摘要，不回傳模型內部推理。
- 每次查詢寫入 `query_audit_events`。

### 9.4 平行存在但尚未接入的元件

- `SemanticQueryPlanner`＋`AdaptiveQuerySession`：有步驟、列數、關聯鍵預算的受限查詢計畫 DSL，可獨立測試，但**現行 AI 入口未使用**。
- `FederatedJoinExecutor`：有鍵數、列數、耗時上限的一跳跨來源 join（第一階段）。
- `expand_identity_mappings` 參數在 AI 入口沒有作用；結構化查詢服務另有對齊展開功能。

---

## 10. 文件流程、自動化與協作

### 10.1 文件流程

```text
建立流程定義 → 上傳文件 → LLM 抽取候選列 → 人工審閱（核准／退回）
  → 發布：核准列寫入獨立資料表（PostgreSQL 的 doc_… schema，或 SQLite 檔）
         → 登錄為專案來源 → 建立 Entity Mapping
```

### 10.2 自動化

- 流程以 DAG 拓樸順序執行節點，以流程擁有者身分執行；擁有者失去專案權限時流程停用。
- 資料異動觸發：每個變更節點以至多 500 筆資料建立快照與內容雜湊，首次只建基準，之後比較差異（含刪除）。
- 狀態：`running` → `waiting_approval`／`completed`／`failed`。

### 10.3 權限模型

| 專案角色 | 可用範圍 |
| --- | --- |
| `owner` | 全部，含刪除專案 |
| `manager` | 管理分享、成員、API Key、編輯 |
| `editor` | 來源、Mapping、圖譜編輯、文件流程、自動化 |
| `viewer` | 概覽、圖譜、AI 查詢（不能看來源設定） |

所有網站 API 都在後端檢查角色，隱藏按鈕不取代授權檢查。

---

## 11. 外部整合 API 與批次工具

| 端點 | Scope | 用途 |
| --- | --- | --- |
| `POST /api/v1/projects/{project_id}/query` | `query:ai` | 非串流 AI 查詢 |
| `POST /api/v1/projects/{project_id}/auto-build` | `ingestion:write` | 上傳多張表，後端預檢、建議、驗證並發布 Mapping |
| `GET /api/v1/projects/{project_id}/auto-build/attempts/{attempt_id}` | `ingestion:write` | 查詢建置收據 |
| `POST /api/v1/projects/{project_id}/auto-build/relations` | `ingestion:write` | 已發布資料表之間的關係補建 |

- Auto-build 回傳業務狀態：`published`、`review_required`、`changes_required`、`ai_unavailable`、`skipped`；附 `timings`。
- 支援 `Idempotency-Key`：相同內容重送讀回原收據，內容不同回衝突。
- `on_table_error: skip` 略過失敗的表、發布其餘；`header_policy: repair` 自動修欄名。

批次 CLI（`tools/`）：

- `bulk_auto_build.py`：依清單（CSV／XLSX）批次匯入 Google Sheets 分頁，每批最多 20 張，可 `--resume` 續跑。
- `drive_auto_build.py`：掃描 Google Drive 資料夾，CSV／XLSX 合併成批（每批 ≤20 張表、≤50 MiB），背景預先下載下一批；無人值守模式會把失敗批次拆半重送，最後只略過真正失敗的表；可只補關係。

詳細參數見 `docs/EXTERNAL_API_INTEGRATION_GUIDE.md`、`tools/README.md`、`frontend/public/docs/AUTO_BUILD_API_TUTORIAL.md`。

---

## 12. 安全設計

| 面向 | 做法 |
| --- | --- |
| 身分 | Cookie 工作階段；正式環境要求 HTTPS Secure Cookie、強管理者密碼（≥12 字元）；預設關閉註冊；停用帳號或重設密碼即撤銷工作階段。 |
| 授權 | 專案角色＋團隊分享；外部 API Key 綁定專案、持有人、期限與 scope，每次呼叫重新核對持有人當下權限；每把 Key 每分鐘 30 次。 |
| 憑證 | 來源密碼與 Google refresh token 以 Fernet 加密；或以 `credential_ref` 引用伺服器環境變數；API 不提供讀取明文的端點。 |
| 網路出口 | SQLite 路徑限核准目錄；PostgreSQL 私有網段需列入 CIDR 白名單；HTTP JSON 與 Webhook 只允許公開 HTTPS 與指定主機。 |
| 請求 | `SOGAVKG_MAX_REQUEST_BODY_BYTES` 限制請求大小；正式環境停用互動式 API 文件；啟動時檢查必要設定。 |
| AI | 工具白名單、Mapping 約束、參數驗證、查詢稽核；樣本值預設不送模型。 |
| 寫回 | 只允許已 Mapping 的非鍵欄位，以舊值比對避免覆寫他人修改，寫入稽核。 |
| 依賴 | 正式部署以 `pip install --require-hashes -r requirements.lock.txt` 安裝。 |

---

## 13. 部署與設定

### 13.1 開發環境

```bash
# 後端
cd backend && python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && cp .env.example .env
uvicorn app.main:app --reload --port 8000
python3 -m app.workers.automation_worker   # 另開終端機，需要自動化時

# 前端
cd frontend && cp .env.example .env.local && npm install && npm run dev   # http://localhost:5173
```

### 13.2 主要環境變數（`backend/.env`）

| 變數 | 用途 |
| --- | --- |
| `SOGAVKG_ENV` | `development`／`production` |
| `SOGAVKG_DATABASE_URL` | 平台資料庫 PostgreSQL URL；未設定用 SQLite |
| `SOGAVKG_DATABASE_POOL_SIZE`、`SOGAVKG_DATABASE_MAX_OVERFLOW` | 連線池（預設 5／10） |
| `SOGAVKG_DATA_DIR` | 平台資料目錄 |
| `SOGAVKG_PROJECT_MAPPING_DIR` | **專案 Mapping YAML 目錄，正式環境務必設到持久化路徑** |
| `SOGAVKG_PROJECT_IMPORT_DIR` | 上傳與整理資料集目錄 |
| `SOGAVKG_ADMIN_EMAIL`、`SOGAVKG_ADMIN_PASSWORD` | 首次啟動建立管理者 |
| `SOGAVKG_ALLOW_REGISTRATION` | 是否開放註冊（預設 false） |
| `SOGAVKG_TOKEN_ENCRYPTION_KEY` | Fernet 金鑰，必須保持不變並備份 |
| `SOGAVKG_COOKIE_SECURE`、`CORS_ALLOW_ORIGINS` | Cookie 與跨來源設定 |
| `SOGAVKG_SQLITE_ALLOWED_ROOTS`、`SOGAVKG_POSTGRES_ALLOWED_CIDRS`、`SOGAVKG_WEBHOOK_ALLOWED_HOSTS` | 出口白名單 |
| `SOGAVKG_MAX_REQUEST_BODY_BYTES` | 請求大小上限 |
| `MY_MODEL_BASE_URL`、`MY_MODEL_NAME`、`MY_MODEL_API_KEY` | LLM（AI 查詢、預檢、文件抽取） |
| `MY_EMBEDDING_*` | 選用 Embedding（Schema 導航） |
| `GOOGLE_OAUTH_*` | 自動化的 Google 授權 |
| `SOGAVKG_SMTP_*` | 團隊邀請信 |

### 13.3 正式環境要點

- Python 3.12，以鎖定檔安裝；`SOGAVKG_ENV=production`，不用 `--reload`。
- 平台資料庫用 PostgreSQL（`docker-compose.postgres.yml` 為範例，建議 `ENCODING 'UTF8' LC_COLLATE 'C'`），以 `pg_dump -Fc` 排程備份。
- HTTPS 反向代理、受監控的服務程序（API 與 worker）、登入／註冊端點來源 IP 速率限制。
- 持久化並一起備份：平台資料庫、`SOGAVKG_PROJECT_MAPPING_DIR`、`SOGAVKG_PROJECT_IMPORT_DIR`、`SOGAVKG_DATA_DIR`、使用者提供的 SQLite 來源檔、`backend/.env`。

---

## 14. 測試、CI 與實測結果

### 14.1 測試組成

| 範圍 | 內容 |
| --- | --- |
| 後端 | 29 個測試檔，涵蓋 adapter 契約、批次導入、預檢、投影、對齊、詞彙、查詢規劃、跨來源 handoff、專案隔離、API Key、平台資料庫與搬移腳本、AI 入口。設定 `SOGAVKG_TEST_DATABASE_URL` 可對 PostgreSQL 跑同一套測試。 |
| 前端單元 | `node --test tests/*.test.js`（模型版本差異、建議問題） |
| 端對端 | Playwright：主要流程（登入、建立範例專案、圖譜、資料模型等）與手機版 |

### 14.2 CI（GitHub Actions）

- `backend-tests.yml`：Python 3.12，後端測試在 SQLite 與 PostgreSQL 16 各跑一次。
- `ci.yml`：前端 lint、build、單元測試；Playwright E2E（啟動真實後端）。

### 14.3 本次實測（2026-12-10，`main` @ `e90771e`）

| 項目 | 結果 |
| --- | --- |
| 後端 `python -m pytest`（SQLite，Python 3.13 環境） | 137 通過、6 略過（PostgreSQL 專用）、**1 失敗**：`test_project_api_keys.py::test_key_is_denied_after_membership_is_removed`（既知問題，PR #6 註明另案處理） |
| 前端 `npm run lint` | 通過，29 個警告（多為 effect 內 setState 與 hooks 依賴） |
| 前端 `npm run build` | 通過，主程式 chunk 約 228 kB（gzip 71 kB），頁面皆按需載入 |
| 前端 `npm test` | 3 項全部通過 |
| HTTP 端點 | FastAPI OpenAPI 共 137 個操作 |

---

## 15. 已知限制與風險

| 優先級 | 項目 | 說明 |
| --- | --- | --- |
| 高 | Mapping YAML 不在 Git 也不在資料庫 | 見 7.2。換目錄後專案變空；正式環境需設定持久化路徑並備份。 |
| 高 | 草稿與生效模型共用 YAML | 建置頁在驗證、預覽、確認前就儲存 Mapping，圖譜與 AI 查詢會立即讀到；取消或失敗後仍生效。 |
| 高 | 文件發布跨多個提交邊界 | 先寫入資料列，才登錄來源、寫 Mapping、標記已發布；中途失敗重試可能重複加入列。 |
| 高 | AI 查詢無整次執行預算 | 代理人遞迴上限很高；planner／session 的步驟與列數預算尚未接入現行入口。 |
| 中 | 欄名超過 63 bytes 的整理資料集 | PostgreSQL 模式下保留為 SQLite 檔（見 7.4）。 |
| 中 | 資料異動排程 | 快照先於流程提交，流程失敗時下一輪可能略過該批差異；只比較最多 500 筆。排程認領與執行分開提交，程序中止可能跳過當期。 |
| 中 | 登出未清除本機狀態 | 圖譜與 AI 對話的 sessionStorage 以專案為鍵，同一分頁換人登入可能看到前一位的本機內容。 |
| 中 | Auto-build 收據 | 程序在認領後、保存結果前中止時，收據會停在處理中。 |
| 中 | 大型資料 | 上傳檔的鍵篩選、聚合可能載入整張快取表；部分列表讀取先讀整表再過濾。 |
| 中 | 模組集中 | `builder.py` 約 3,100 行、`platform_state.py` 約 1,500 行，跨流程問題需同時追蹤多層。 |
| 低 | 單一既知測試失敗 | 成員移除後 API Key 的測試（見 14.3）。 |

---

## 16. 已實作與規劃對照

撰寫計畫書時，請以此表判斷用詞（「已具備」或「規劃中」）。

| 能力 | 狀態 | 備註 |
| --- | --- | --- |
| 即時投影知識圖譜（不搬資料） | ✅ 已實作 | 核心架構 |
| SQLite、PostgreSQL、Google Sheets、Drive Excel、HTTP JSON、CSV／TSV／XLSX 來源 | ✅ 已實作 | |
| MySQL 來源 | ❌ 未實作 | TODO |
| 視覺化 Mapping 精靈、範本、版本與還原 | ✅ 已實作 | |
| 跨來源 Identity Mapping（概念對齊） | ✅ 已實作 | AI 查詢尚未自動展開對齊 |
| AI 預檢與導入建議 | ✅ 已實作 | |
| 自然語言 AI 查詢（受控工具、稽核、SSE） | ✅ 已實作 | 單一 ReAct 代理人 |
| 有預算的受限查詢計畫器（planner DSL） | 🟡 部分 | 服務與測試存在，未接入 AI 入口 |
| 跨來源聯邦 join | 🟡 部分 | 一跳、有上限的第一階段 |
| 文件抽取＋人工審閱＋發布 | ✅ 已實作 | 線性流程 |
| 圖譜編輯寫回來源 | ✅ 已實作 | 限 SQLite／PostgreSQL |
| 低程式碼自動化流程（含人工核准、Gmail、Sheets、Calendar、Webhook） | ✅ 已實作 | |
| 帳號、專案角色、團隊分享、API Key | ✅ 已實作 | |
| 平台資料庫 PostgreSQL＋Alembic＋搬移工具 | ✅ 已實作 | |
| 外部 Auto-build API 與批次 CLI | ✅ 已實作 | |
| 深色模式、手機版、無障礙、範例專案 | ✅ 已實作 | |
| 端對端測試與 CI | ✅ 已實作 | |
| 大量匯入／索引移到獨立任務 Worker | ❌ 未實作 | TODO |
| 建置工作取消與重試 | ❌ 未實作 | TODO |
| 整理資料集重新同步（upsert、刪除對帳、版本切換） | ❌ 未實作 | TODO |
| 來源刪除後的清理介面 | ❌ 未實作 | 偵測已有，UI 未做 |
| What-If 沙盒分支／情境模擬 | ❌ 未實作 | 提案書概念，程式中無對應功能 |
| 多智能體（Multi-Agent）分工編排 | ❌ 未實作 | 目前為單一代理人＋受控工具 |
| 草稿與生效模型分離 | ❌ 未實作 | 見第 15 節 |

> 註：`02.【作品提案規劃書】2026中華電信智慧創新應用大賽max.docx` 描述的「FactoryTwin AI」中，虛擬語意層、即時投影、跨系統識別碼對應、文件織入與人工審核、受控工具防護、低程式碼工作流與人機審批，都有對應的已實作功能；「零複製沙盒分支／What-If 模擬」與「多智能體分工」目前沒有實作，只能寫成規劃。

---

## 17. 發展歷程

依 Git 紀錄（2026-10-27 至 2026-12-10，共 63 個 commit）：

| 時間 | 里程碑 |
| --- | --- |
| 2026-10-27～10-30 | 整理程式碼、AI 查詢修正；可上傳或輸入憑證的資料來源、Google Sheets 查詢優化、多批次資料導入。 |
| 2026-11-02～11-06 | 專案內批次導入、刪除專案、介面一致化、外部 Auto-build API、自訂 HTTP JSON 來源、向量檢索（Schema 導航）。 |
| 2026-11-16～11-20 | 權限控管擴充、憑證修正、欄位與 AI 建議修正、大量批次腳本、專案詞彙表。 |
| 2026-12-01～12-07 | 全自動建置腳本與 Drive 資料夾分類、圖譜優化三輪、AI 查詢優化、程式審查報告；Drive 批次匯入加速與續跑重組批次（PR #1）。 |
| 2026-12-07～12-08 | 前端四輪改版：專案頂列、精靈專注模式、確認對話框、新手引導、深色模式、登入頁與品牌、手機版、無障礙、白話用語、一鍵範例專案、Playwright E2E 與 CI（PR #2、#3、#4）。 |
| 2026-12-08～12-10 | 平台資料庫支援 PostgreSQL：共用連線層、Alembic、SQLite 搬移工具、資料集與文件結果改存資料庫、CI 雙資料庫測試（PR #5、#7）；後端測試跟上現行行為，修掉 11 個既有失敗（PR #6）。 |

早期曾以 Neo4j 為圖資料庫、LangGraph 為代理人框架；目前已移除兩者相依，改為即時投影＋LangChain 代理人，舊程式以 `.txt` 封存於 `legacy/`。

> 早期文件（`專案技術介紹與簡報素材.md`、`結構.md`）描述的是 Neo4j 時期的架構，已過時，僅供歷史參考。

---

## 18. 名詞表

| 名詞 | 白話說明 |
| --- | --- |
| 知識圖譜 | 以「節點＋連線」呈現事物與關係的資料視圖 |
| 即時投影 | 不複製資料，查看時才從來源讀出並畫成圖 |
| Mapping／資料模型 | 從表格欄位到圖譜實體、屬性、關係的對應規格 |
| Entity／實體 | 一類事物，例如設備 |
| Property／屬性 | 實體的欄位，例如設備名稱 |
| Relation／關係 | 實體之間的連線，例如設備位於某地點 |
| Identity Mapping／概念對齊 | 不同來源中代表同一事物的實體配對 |
| 預檢 | 建模前檢查欄位、主鍵、關係品質 |
| 整理資料集 | 套用確認過的清理規則後的資料副本 |
| Adapter | 讓平台用同一套方式讀取不同資料來源的轉接層 |
| ReAct 代理人 | 由 LLM 反覆「選工具 → 看結果 → 決定下一步」的 AI 查詢方式 |
| Auto-build | 外部程式一次送多張表，由平台自動完成建模與發布 |
| Alembic | 資料庫結構版本管理工具 |

---

## 19. 文件索引

| 文件 | 內容 |
| --- | --- |
| [README.md](../README.md) | 專案入口、快速開始、部署與搬移 |
| [backend/README.md](../backend/README.md) 及 `backend/app/*/README.md` | 後端各層模組契約、不變條件、副作用與風險 |
| [frontend/README.md](../frontend/README.md)、[frontend/src/README.md](../frontend/src/README.md) | 前端結構 |
| [docs/API_SPEC.md](./API_SPEC.md) | API 規格與角色權限 |
| [backend/app/api/README.md](../backend/app/api/README.md) | HTTP 路由索引 |
| [docs/EXTERNAL_API_INTEGRATION_GUIDE.md](./EXTERNAL_API_INTEGRATION_GUIDE.md) | 外部 API 整合 |
| [docs/ADAPTIVE_QUERY_LLM_JSON_GUIDE.md](./ADAPTIVE_QUERY_LLM_JSON_GUIDE.md) | AI 查詢 JSON 格式 |
| [docs/SCHEMA_NAVIGATION.md](./SCHEMA_NAVIGATION.md) | Schema 導航 |
| [docs/DATA_INGESTION_SOP.md](./DATA_INGESTION_SOP.md) | 資料導入 SOP |
| [docs/ONTOLOGY_WORKFLOW_DESIGN.md](./ONTOLOGY_WORKFLOW_DESIGN.md) | 本體與工作流設計 |
| [docs/FRONTEND_FUNCTIONAL_REQUIREMENTS.md](./FRONTEND_FUNCTIONAL_REQUIREMENTS.md) | 前端功能需求 |
| [docs/PROJECT_HEALTH_AUDIT.md](./PROJECT_HEALTH_AUDIT.md) | 健康檢視紀錄 |
| [tools/README.md](../tools/README.md) | 批次 CLI |
| [examples/README.md](../examples/README.md) | 範例資料與腳本 |
| [TODO.md](../TODO.md) | 產品待辦 |
