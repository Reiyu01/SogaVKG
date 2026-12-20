# Soga Visual Knowledge Graph（SogaVKG）

SogaVKG 是把分散的表格資料轉成可理解、可探索、可查詢知識圖譜的工作平台。它不綁定特定產業：實驗室資產、設備借用、研究紀錄、客戶資料或營運清單，都可用 Mapping 定義成自己的資料模型。

平台採用**即時投影**。系統依 Mapping 從 SQLite、PostgreSQL、Google Sheets、HTTP JSON 或上傳資料讀取並顯示圖譜。Builder 發布保存 Mapping 版本，圖譜繼續從設定的來源讀取資料。

> 📘 **完整技術文件**：[docs/TECHNICAL_OVERVIEW.md](./docs/TECHNICAL_OVERVIEW.md) 彙整定位、架構、功能清單、資料持久化、AI 查詢、安全、部署、測試結果、已知限制，以及「已實作／規劃」對照表，可直接交給他人或 AI agent 撰寫計畫書與簡報。

## System Overview

React/Vite 前端以 Cookie 工作階段呼叫 FastAPI，外部程式以專案 API Key 呼叫整合端點。API 啟動時載入後端設定，掛載權限、請求大小限制與 CORS 中介層，再註冊路由。自動化排程 worker 是獨立程序，和 API 共用平台狀態。[前端 API](./frontend/src/api.js)／[API 啟動](./backend/app/main.py)／[Worker](./backend/app/workers/README.md)

```mermaid
flowchart LR
    UI["React 專案工作區"]
    CLI["批次 CLI／外部整合"]
    API["FastAPI 路由與權限"]
    Build["來源、預檢與 Mapping 建置"]
    Query["概念圖、即時投影與 AI 查詢"]
    Doc["文件抽取、審閱與發布"]
    Runner["自動化執行器"]
    Worker["自動化排程 worker"]
    Adapter["來源 Adapter"]
    Source["SQLite／PostgreSQL／Google／HTTP JSON"]
    Files[("專案 Mapping YAML")]
    Imports[("原始上傳、列快取與整理資料集")]
    State[("平台資料庫 PostgreSQL／SQLite")]
    DocsDB[("文件結果（平台資料庫或 SQLite 檔）")]
    Model["OpenAI 相容模型／Embedding"]
    Actions["Google／Webhook"]

    UI -->|"Cookie HTTP／SSE"| API
    CLI -->|"Bearer HTTP"| API
    API --> Build & Query & Doc & Runner
    Worker -->|"輪詢及認領"| State
    Worker --> Runner
    Build --> Files & Imports & State
    Query --> Files & State
    Build & Query & Runner --> Adapter
    Adapter --> Source & Imports & DocsDB
    Build & Query & Doc --> Model
    Doc --> DocsDB & Files & State
    Runner --> State & Actions
```

| 資料流程 | 現行行為 |
| --- | --- |
| 表格導入與建置 | 選取來源或上傳 CSV、TSV、XLSX，檢查欄位、識別鍵與關係候選。可建立整理資料集（PostgreSQL 模式存平台資料庫，否則為 SQLite 檔）再做 Mapping。Builder 驗證後寫 Mapping 版本與建置紀錄。外部 Auto-build 共用預檢及驗證，另行協調提交。[Builder](./backend/app/api/README.md)／[預檢與整理服務](./backend/app/services/README.md) |
| 圖譜與查詢 | 概念圖整合 Mapping、來源與對齊。資料節點由 adapter 即時投影，AI 以模型工具讀取 Mapping 指定資料，前端可透過 SSE 接收進度。圖譜編輯經獨立端點寫回合格的非鍵欄位。[查詢路由](./backend/app/api/query.py)／[圖譜服務](./backend/app/services/graph_projection.py) |
| 文件導入 | 文件片段交給模型抽取，人工審閱後把核准列寫入獨立資料表（PostgreSQL schema 或 SQLite 檔），登錄來源及 Mapping。[文件流程](./backend/app/api/pipelines.py) |
| 自動化 | 手動、入口 Webhook、排程及資料異動共用執行器。獨立 worker 輪詢排程及資料變更，流程可等待核准或產生平台通知、Google 操作及 Webhook 呼叫。[流程路由](./backend/app/api/automation_flows.py)／[執行器](./backend/app/services/automation_executor.py)／[Worker](./backend/app/workers/README.md) |
| 資源與協作 | 平台保存帳號、專案角色與團隊分享。個人工作區可暫存並預檢資料，將來源或模型整理為可重用資源，再套用至有編輯權的目標專案。[團隊分享](./backend/app/api/teams.py)／[資源庫](./backend/app/api/resource_library.py) |

### 持久化邊界

| 位置 | 內容 |
| --- | --- |
| `SOGAVKG_DATABASE_URL`；未設定時為 `PLATFORM_STATE_DB_PATH`，預設 `backend/data/platform_state.db` | 平台資料庫（PostgreSQL 或 SQLite）保存帳號、權限、來源設定、加密憑證、Mapping 版本、建置／查詢稽核、索引、文件和自動化工作狀態。結構由 Alembic 管理。[平台狀態規格](./backend/app/repositories/README.md)／[連線層](./backend/app/core/database.py) |
| `SOGAVKG_PROJECT_MAPPING_DIR`，預設 `semantic/projects` | 每專案 `{project_id}/mappings/` 保存活躍模型的 YAML，Builder、Query 與多個流程共用。**此目錄不在 Git（`.gitignore` 排除）也不在平台資料庫**；平台資料庫只保存已發布的版本快照。見下方[Mapping YAML 注意事項](#mapping-yaml-注意事項)。[設定](./backend/app/core/config.py)／[查詢載入](./backend/app/api/query.py#L53) |
| `SOGAVKG_PROJECT_IMPORT_DIR`，預設 `backend/data/project_imports` | 專案上傳、個人工作區與資源庫的檔案區，含原檔、metadata、列快取，以及 SQLite 模式下的整理資料集。[設定](./backend/app/core/config.py)／[資源庫](./backend/app/api/resource_library.py#L26)／[列快取](./backend/app/services/upload_snapshot.py) |
| `SOGAVKG_DATA_DIR`，預設 `backend/data` | SQLite 模式下，文件流程結果在 `document_pipelines/{project_id}/{pipeline_id}.sqlite3`，由流程發布並登錄為專案來源；PostgreSQL 模式改存 `doc_…` schema。[文件發布](./backend/app/api/pipelines.py#L337) |
| Adapter 指向的位置 | 平台記錄來源設定，各 adapter 連到原始來源、上傳或整理資料。SQLite 和 PostgreSQL adapter 可寫回部分已 Mapping 欄位。[來源規格](./backend/app/adapters/README.md) |

### Mapping YAML 注意事項

圖譜與 AI 查詢讀的是磁碟上的專案 Mapping YAML。預設目錄 `semantic/projects/` 位於程式碼目錄內且被 Git 忽略，所以**換目錄、重新 clone、換機器或重建容器後，專案、來源與版本紀錄都還在資料庫，但 YAML 不見，專案會變成沒有任何實體**。

- **預防**：正式環境把 `SOGAVKG_PROJECT_MAPPING_DIR` 設到程式碼目錄以外的持久化路徑（例如 `/var/lib/sogavkg/projects`），並和平台資料庫一起備份與搬移。
- **補救**：專案若發布過，到「資料模型 → 版本」還原最近的版本（`POST /builder/projects/{project_id}/mapping-versions/{version}/restore`），系統會把該版本寫回 YAML 目錄。未發布的草稿只存在 YAML，遺失後無法找回。

## Subdirectories & System Boundaries

| 模組 | 邊界 |
| --- | --- |
| [backend](./backend/README.md) | FastAPI、平台狀態、來源 adapter、語意模型、資料服務、排程 worker 及一次性腳本。 |
| [frontend](./frontend/README.md) | React/Vite 前端、工作區路由、API client、圖譜與內嵌操作教學。 |
| [tools](./tools/README.md) | Google Sheets／Google Drive 批次建置、續跑、關係補建。 |
| [examples](./examples/README.md) | 合成資料與實驗室圖譜兩階段建置範例。 |

- `semantic/` 放置歷史範例 Mapping 與 ontology 定義。建立專案時可選匯入 `semantic/mappings/`。現行專案載入從各專案的 Mapping 目錄讀取。[相容匯入](./backend/app/api/builder.py#L606)／[語意載入](./backend/app/semantic/mapper.py)
- `backend/data/` 中受版控的 SQL、範本與示範資料支援開發及範例。各專案的 runtime 狀態由啟動設定決定。[後端資料邊界](./backend/README.md)
- `docs/` 保存 API、整合與操作說明；`legacy/` 保存以 `.txt` 封存的前後端歷史程式。[API 規格](./docs/API_SPEC.md)／[歷史程式](./legacy/README.md)

## Global Invariants

- 專案是來源、Mapping、圖譜與工作流的存取範圍。瀏覽器路由依專案角色控制，外部整合另核對 API Key 的專案、scope 和持有人的即時權限。[backend/app/api/auth.py:auth_scope_middleware] [backend/app/api/auth.py:authenticate_project_api_key]
- Mapping 指定來源、表、鍵、屬性及關係。投影使用被啟用的來源，依來源 adapter 讀取節點及關係。[backend/app/adapters/source_adapter.py:SourceAdapter] [backend/app/services/source_resolution.py:resolve_entity_source_adapters] [backend/app/services/graph_projection.py:GraphProjectionService]
- Builder 發布保留 Mapping 版本與建置紀錄。模型 YAML、平台資料庫、上傳檔案、文件結果和外部來源有各自的提交邊界。[backend/app/api/builder.py:_publish_build] [backend/app/api/builder.py:_finish_published_build] [backend/app/api/pipelines.py:publish_run]

## Global Side Effects

- API 和 worker 讀寫平台資料庫。Builder、文件流程及資源套用也會變更 Mapping YAML 或專案管理的檔案。[backend/app/workers/automation_worker.py:main] [backend/app/api/builder.py:_publish_build] [backend/app/api/pipelines.py:publish_run] [backend/app/api/resource_library.py:apply_resource]
- AI 與 embedding 依設定呼叫外部模型。預檢的 `include_samples` 控制是否送樣本，AI 工具取得 Mapping 約束的資料，文件流程會送出供抽取的文件片段。[backend/app/services/data_preflight.py:propose_import_batch_plans] [backend/app/services/nl_query_graph.py:NLQueryGraph._make_agent] [backend/app/api/pipelines.py:_run_extract]
- 圖譜編輯可寫回合格的來源。團隊邀請及自動化可寄信、送出 Webhook 或呼叫 Google 服務。[backend/app/api/query.py:update_projection_record] [backend/app/api/teams.py:_send_invitations] [backend/app/services/automation_executor.py:execute_flow]

## 結構與風險總覽

| 優先級 | 發現與可能影響 | 程式碼與模組規格 |
| --- | --- | --- |
| 高 | **儲存草稿就可能改變線上圖譜及查詢。** 建置 UI 在驗證、預覽及使用者最後確認前就儲存 Mapping。查詢以同一組 YAML 為準，取消或失敗後仍會讀到該次儲存，還原版本也會寫進此目錄。 | [前端發布流程](./frontend/src/pages/BuildPage.jsx#L620)／[查詢載入](./backend/app/api/query.py#L53)／[API 風險](./backend/app/api/README.md#結構與風險) |
| 高 | **文件發布中途失敗可能留下已寫入的列。** 文件 SQLite、來源資料、Mapping 與執行狀態分段提交，後段出錯後，同一執行的重試可能重複加入列。 | [文件發布](./backend/app/api/pipelines.py#L337) |
| 中 | **AI 查詢的整次預算是軟性的。** 規劃流程有時間預算，超過後不再啟動新步驟，但已在執行中的 agent 仍受各自的遞迴上限與模型逾時約束，不會被中途打斷。 | [AI 查詢](./backend/app/services/nl_query_graph.py#L668)／[服務風險](./backend/app/services/README.md#結構與風險) |
| 中 | **資料異動排程先保存差異，再執行流程。** 快照提交後若執行失敗，下一輪可能跳過該批差異；偵測只比較該次取得的最多 500 筆。 | [Worker](./backend/app/workers/automation_worker.py#L50)／[Worker 規格](./backend/app/workers/README.md) |
| 中 | **同一分頁切換登入可能恢復先前使用者內容。** 圖譜實例與 AI 對話的 sessionStorage 以專案為鍵，登出未清除。下一位也可存取同專案的使用者可能看到先前的本機狀態。 | [圖譜快取](./frontend/src/LazyProjectedGraph.jsx#L87)／[對話快取](./frontend/src/pages/AskPage.jsx#L14)／[登出](./frontend/src/auth.jsx#L17) |
| 中 | **批次續跑規則不一致。** Sheets 的 `--resume` 與指定 `--manifest` 的重建行為不同，完整舊清單可能重新排入完成的表。Drive 另有收據對帳，API 收據在程序中止時可能停留在處理中。 | [Sheets CLI](./tools/bulk_auto_build.py#L675)／[CLI 契約](./tools/README.md)／[收據處理](./backend/app/api/builder.py#L1597) |
| 中 | **欄名過長的整理資料集仍為 SQLite。** PostgreSQL 識別字上限 63 bytes，欄位名稱超過此長度（約 21 個中文字）的整理資料集無法建成 PostgreSQL 資料表，會保留為 SQLite 檔。可正常讀取，但不享有 PostgreSQL 的並行寫入與備份。 | [資料表管理](./backend/app/services/managed_tables.py)／[搬移腳本](./backend/scripts/migrate_platform_state_to_postgres.py) |
| 中 | **主要模組責任集中。** `builder.py` 與 `BuildPage.jsx` 各自承擔多個子流程，`platform_state.py` 集中各領域資料表與寫入行為。跨流程問題常需同時追蹤 UI、路由、服務與檔案。 | [API 規格](./backend/app/api/README.md)／[前端頁面規格](./frontend/src/pages/README.md)／[儲存層規格](./backend/app/repositories/README.md) |

## System Verification

2026-12-10 對 `main`（`e90771e`）實測：

- 後端：在 `backend/` 執行 `python -m pytest`（SQLite 模式）：137 通過、6 略過（PostgreSQL 專用）、1 失敗。失敗的是 `test_project_api_keys.py::test_key_is_denied_after_membership_is_removed`，為既知問題，另案處理。CI 以 Python 3.12 在 SQLite 與 PostgreSQL 16 各跑一次。
- 前端：`npm run lint` 通過（29 個警告）、`npm run build` 通過（主程式 chunk 約 228 kB）、`npm test` 3 項全過。CI 另跑 Playwright 端對端測試（主要流程與手機版）。
- FastAPI OpenAPI 共 137 個 HTTP 操作，路由索引見 [API 規格](./backend/app/api/README.md#http-路由索引)。
- 外部資料庫、Google、郵件與模型服務的實際部署連線未在本次驗證執行。

## 想解決什麼問題？

日常資料通常散落在試算表、資料庫與不同團隊的表格中。即使欄位名稱相近，例如 `asset_code`、`設備編號`、`設備代碼`，系統也不知道它們是否代表同一個概念；使用者得自行理解外鍵、表格關係與資料位置。

SogaVKG 讓資料具有一致且可查詢的語意：

- 用 **Entity（實體）** 表示業務概念，例如設備、人員、專案、借用紀錄。
- 用 **Property（屬性）** 將來源欄位對應到可讀的概念欄位。
- 用 **Relation（關係）** 將來源欄位連成圖譜，例如「借用紀錄 → 借用人員」。
- 用 **Identity Mapping（概念對齊）** 標示不同來源的實體是相同概念，例如 `GoogleSheetAsset.asset_code` 與 `Asset.asset_code`。
- 以圖譜瀏覽、結構化條件或自然語言查詢，從「資料表與欄位」提升到「我想找什麼資訊」。

## 目前能力

| 能力 | 說明 |
| --- | --- |
| 帳號與權限 | 登入後依專案角色控制存取，支援個人與團隊分享、帳號管理及專案 API Key。 |
| 專案工作區 | 將來源、Mapping、建置紀錄與查詢限制在同一個專案。 |
| 資料來源 | 探勘 SQLite、PostgreSQL、Google Sheets、HTTP JSON，以及上傳的 CSV／TSV／XLSX。 |
| 視覺化 Mapping | 在網頁建立實體、屬性、主鍵與關係對應，並儲存為專案內 YAML。 |
| 發布前檢查 | 驗證欄位、關係目標與重複主鍵；預覽節點數、缺少主鍵、未匹配關係等資料品質資訊。 |
| Mapping 版本 | Builder 發布建立 Mapping 版本，可檢視紀錄並將定義還原到專案 YAML。 |
| 圖譜探索 | 顯示概念圖、資料節點、節點屬性與關係展開。合格來源可寫回已 Mapping 的非鍵欄位。 |
| 查詢 | 設定相容模型服務後，可使用 Mapping 驅動的自然語言查詢。 |
| 資料導入預檢 | 建模前剖析欄位、全表檢查主鍵、AI 建議實體與主鍵策略、找出跨表關係候選，可建立整理資料集。 |
| 文件流程 | 以模型從文件抽取結構化列，人工審閱核准後發布成專案來源與 Mapping。 |
| 自動化 | 手動、Webhook、排程或資料異動觸發的流程，含人工核准、平台通知、Gmail、Sheets、Calendar 與 Webhook 動作。 |
| 外部整合 | 專案 API Key 呼叫 AI 查詢與 Auto-build；`tools/` 提供 Google Sheets／Drive 批次建置 CLI。 |
| 範例專案 | 專案列表可一鍵建立「校園資產管理（範例）」，直接探索圖譜與試問 AI。 |

產品規劃與已知待辦見 [TODO.md](TODO.md)。

## 核心流程

```text
來源資料（SQLite / PostgreSQL / Google / HTTP JSON / 上傳）
                    │
                    ▼
         Mapping：實體、欄位、主鍵、關係
                    │
          驗證、預覽、發布版本
                    │
                    ▼
      即時圖譜投影與 Mapping 驅動的 AI 查詢
```

Builder 驗證後保存 Mapping 與對齊版本。資料品質預覽有獨立入口。圖譜與查詢讀取目前載入的 Mapping 與 adapter 提供的資料，來源新鮮度受 adapter 快取和快照策略影響。

## 快速開始

### 1. 啟動後端

開發環境需 Python 3.12。於專案根目錄執行：

```bash
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

### 正式環境

正式環境使用 Python 3.12，並安裝已鎖定版本與套件雜湊的依賴清單：

```bash
cd backend
python3.12 -m venv .venv
. .venv/bin/activate
pip install --require-hashes -r requirements.lock.txt
```

正式服務請設定 `SOGAVKG_ENV=production`，不要使用 `--reload`。啟動時會檢查管理者帳密、憑證加密金鑰、HTTPS Cookie、CORS 網域及 `SOGAVKG_SQLITE_ALLOWED_ROOTS`；正式環境也會停用互動式 API 文件。SQLite 來源只允許設定在管理者核准的目錄內。請使用 HTTPS 反向代理及受監控的服務程序，設定持久化資料目錄、與 `SOGAVKG_MAX_REQUEST_BODY_BYTES` 相符的代理端本文上限，以及 `/auth/login` 和 `/auth/register` 的來源 IP 速率限制。資料庫連線出口也應由防火牆限制；若 PostgreSQL 位於私有網段，只在 `SOGAVKG_POSTGRES_ALLOWED_CIDRS` 加入該資料庫所需的 CIDR。

`requirements.txt` 保留作為可讀的直接依賴清單；部署使用 `requirements.lock.txt`。升級套件時應更新鎖定檔並在部署前執行相容性與安全掃描。

`.env` 中的 `MY_MODEL_*` 用於自然語言查詢、AI 預檢與文件抽取。AI 查詢會先經過規劃步驟（拆解意圖與子問題、檢查結果、必要時重新規劃），相關設定見 `backend/.env.example` 的 `AI_QUERY_*`。所有 prompt 模板放在 [`backend/app/prompts/`](./backend/app/prompts/README.md)，可用 `SOGAVKG_PROMPT_DIR` 覆寫。`SQLITE_DB_PATH` 是單一來源流程的可選預設值。專案來源可在介面設定。

首次啟動前，請在 `backend/.env` 設定 `SOGAVKG_ADMIN_EMAIL` 和 `SOGAVKG_ADMIN_PASSWORD`（至少 12 字元）。若該 Email 尚未註冊，系統會建立管理者；若已存在，會將該帳號提升為管理者。忘記密碼目前需由管理者／伺服器維運流程重設，請妥善保存初始憑證。`SOGAVKG_ALLOW_REGISTRATION=true` 才會開放自行註冊；預設關閉。管理者登入後可在「管理者」頁停用帳號、調整角色，並把既有專案指派給使用者。

Fernet 憑證加密與團隊邀請 SMTP 的設定方式見[後端執行設定](./backend/README.md#設定)。

### 2. 啟動前端

另開一個終端機：

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

預設前端網址為 `http://localhost:5173`。若 API 不在同一網域，於 `frontend/.env.local` 設定：

```bash
VITE_API_BASE_URL=http://127.0.0.1:8000
```

後端的 `CORS_ALLOW_ORIGINS` 也必須包含實際前端網址。

## 操作方式

### 正式部署與搬移資料

正式環境請使用 HTTPS，設定 `SOGAVKG_COOKIE_SECURE=true`，並將 `CORS_ALLOW_ORIGINS` 設為實際前端網址。不要把 `.env`、模型 API Key 或資料庫密碼放進 Git 或前端。

#### 平台資料庫：SQLite 或 PostgreSQL

未設定 `SOGAVKG_DATABASE_URL` 時，平台資料存在 `PLATFORM_STATE_DB_PATH` 的 SQLite 檔，適合開發與單機試用。正式環境建議改用 PostgreSQL：

```bash
# 範例：用 docker 啟動 PostgreSQL（請先改密碼）
docker compose -f docker-compose.postgres.yml up -d
# backend/.env
SOGAVKG_DATABASE_URL=postgresql+psycopg://sogavkg:<密碼>@localhost:5432/sogavkg
```

- API 與自動化 worker 啟動時會自動執行資料表結構升級（Alembic，`backend/migrations/`），也可在 `backend/` 手動執行 `alembic upgrade head`。
- 自建資料庫時建議 `ENCODING 'UTF8' LC_COLLATE 'C'`，排序才會和 SQLite 一致。資料庫帳號需要在該資料庫建立 schema 的權限。
- PostgreSQL 模式下，整理資料集與文件流程發布的資料表也存在同一個資料庫，每個資料集一個 schema（`pd_…`、`doc_…`），不再產生 `dataset.sqlite`／`.sqlite3` 檔。上傳原檔與上傳列快取仍是檔案。
- 使用者自己提供的 SQLite 資料來源不受影響，仍以檔案路徑讀取。
- 連線池大小可用 `SOGAVKG_DATABASE_POOL_SIZE`（預設 5）與 `SOGAVKG_DATABASE_MAX_OVERFLOW`（預設 10）調整。

#### 從既有 SQLite 搬到 PostgreSQL

1. 停止 API 與 `automation_worker`，備份 `SOGAVKG_DATA_DIR` 與 `SOGAVKG_PROJECT_IMPORT_DIR`。
2. 建立空的 PostgreSQL 資料庫，先只做檢查：

   ```bash
   cd backend
   python scripts/migrate_platform_state_to_postgres.py --target "$SOGAVKG_DATABASE_URL" --check
   ```

   檢查會列出 PostgreSQL 會拒收的資料（主鍵空值、整數欄位存了文字、NUL 字元、只差大小寫的重複 email），有問題時不寫入任何資料。
3. 拿掉 `--check` 正式搬移。腳本會以 SQLite backup API 取快照、在一個交易內複製 38 張平台資料表、逐表比對列數與雜湊，再把整理資料集與文件流程的 SQLite 檔搬進各自的 schema。
4. 在 `backend/.env` 設定 `SOGAVKG_DATABASE_URL` 並啟動 API 與 worker，確認登入、專案列表、圖譜查詢與 API Key 正常後再開放使用者。
5. `SOGAVKG_TOKEN_ENCRYPTION_KEY` 必須沿用原值，否則已加密的來源憑證與 Google refresh token 會失效。

已知限制：欄位名稱超過 63 bytes（PostgreSQL 識別字上限，約 21 個中文字）的整理資料集無法搬進 PostgreSQL，會保留為 SQLite 檔繼續使用。

原 SQLite 檔與資料集檔案都不會被修改或刪除。開放使用者之前若要退回，移除 `SOGAVKG_DATABASE_URL` 重啟即可；切換後新寫入的資料不會回寫到 SQLite。若部分資料集搬移失敗，修正後可用 `--data-only` 重跑，已搬過的會略過。

#### 備份與搬機

請把以下資料放在持久化磁碟／Docker Volume，而不是容器可丟棄的檔案系統：

- 平台資料庫：PostgreSQL 請以 `pg_dump -Fc` 排程備份；SQLite 為 `SOGAVKG_DATA_DIR` 下的 `platform_state.db`（或 `PLATFORM_STATE_DB_PATH`）。
- `SOGAVKG_DATA_DIR`：SQLite 模式下的文件流程發布資料庫。
- `SOGAVKG_PROJECT_MAPPING_DIR`：各專案 Mapping YAML（**不在 Git 也不在資料庫**，遺失後專案會變空，務必備份）。
- `SOGAVKG_PROJECT_IMPORT_DIR`：專案匯入原檔、資料集 metadata、資源庫檔案，以及 SQLite 模式下的整理資料集。
- 原始 SQLite 檔案（如果來源不是外部 PostgreSQL／Google Sheets）。

搬機時需同時停寫並備份以上資料，以及 `backend/.env` 中需要的非程式設定。在新機掛載到相同路徑，或更新來源設定中的 SQLite 路徑。PostgreSQL／Google Sheets 憑證參照的環境變數也要在新機重新設定。搬移前後應確認專案數、Mapping、文件流程紀錄與圖譜查詢都正常，再切換使用者流量。SQLite 可使用 backup API 或在停機後複製；PostgreSQL 以 `pg_dump`／`pg_restore` 搬移。

### 1. 建立專案

從首頁建立專案。專案是資料來源、Mapping、發布版本與圖譜查詢的隔離單位；不同資料主題應建立不同專案。

### 2. 新增資料來源

進入專案的「資料來源／建置資料」頁，選擇類型並儲存設定。

- **SQLite**：提供後端主機可讀取的資料庫檔案路徑。
- **PostgreSQL**：提供 host、port、database、username 與存放密碼的環境變數名稱（`credential_ref`）。
- **Google Sheets／Drive Excel**：提供 Google 試算表或 Drive `.xlsx` 檔案 ID，以及存放 service account JSON 的環境變數名稱（`credential_ref`）。將 service account 的 email 加入檔案共用名單，至少給予檢視者權限；讀取 `.xlsx` 另需啟用 Google Drive API。`.xls` 舊格式不支援，請另存為 `.xlsx`。

- **HTTP JSON、CSV／TSV／XLSX**：HTTP 來源可設定 GET 資料表端點。檔案從「資料導入」上傳後選表預檢。[來源規格](./backend/app/adapters/README.md)／[導入規格](./backend/app/services/README.md)

專案來源憑證可由後端環境或平台加密憑證儲存提供。Mapping 與前端程式只應使用必要的來源識別資訊。

### 3. 探勘資料並建立 Mapping

讀取 schema 後，選擇要納入的表格／工作表。對每個實體確認：

1. 實體名稱與顯示名稱。
2. 來源表與資料來源。
3. 唯一且非空的主鍵。
4. 要公開於圖譜和查詢的屬性欄位。
5. 關係的來源欄位（foreign key）、目標實體與目標鍵。

Google Sheets 通常沒有資料庫外鍵，請依欄位意義手動新增關係。

### 4. 驗證、預覽與發布

在建置頁按發布後，系統會依序儲存 Mapping、驗證欄位與關係、預覽資料品質、要求確認，最後建立 Mapping 版本與建置紀錄。

「缺少主鍵」、「重複主鍵」與「未匹配關係」都是來源資料品質訊號，應優先修正；否則部分資料無法成為節點或關係。

### 5. 探索與查詢

前往「知識圖譜」檢視實體、節點與關係，或在「AI 查詢」用自然語言尋找資料。現行查詢依專案目錄中的 Mapping 解讀資料。

## Google Sheets 注意事項

Google Sheets API 有每分鐘讀取額度。平台會快取短時間內的 schema 與資料快照，並只讀取 Mapping 用到的工作表；仍建議避免短時間內連續按下探勘、驗證、預覽與發布。

若出現 `429 Quota exceeded`：

1. 等候至少一分鐘後再試。
2. 確認後端已重啟至最新程式碼。
3. 檢查是否有其他服務帳號或使用者共用同一 Google Cloud 專案額度。

## 驗證與檢查

後端測試不需要外部服務或示範資料：

```bash
cd backend
pip install pytest httpx
python -m pytest -q
# 對 PostgreSQL 跑同一套測試（每個測試使用獨立 schema）
SOGAVKG_TEST_DATABASE_URL=postgresql+psycopg://sogavkg@localhost:5432/sogavkg_test python -m pytest -q
```

前端檢查：

```bash
cd frontend
npm test            # node --test tests/*.test.js
npm run lint
npm run build
npm run test:e2e    # Playwright 端對端測試，會自動啟動後端
```

## 專案結構

```text
backend/app/              FastAPI API、資料來源 adapter、Mapping 與圖譜服務、自動化 worker
backend/migrations/       Alembic 平台資料庫結構版本
backend/scripts/          SQLite → PostgreSQL 搬移與舊版資料腳本
backend/tests/            後端自動化測試
backend/data/             示範資料、Mapping 範本與預設本機平台資料目錄
frontend/src/             React 操作介面
frontend/e2e/             Playwright 端對端測試
frontend/public/docs/     介面內嵌的操作教學
semantic/projects/        各專案的 Mapping YAML（預設位置，不在 Git）
semantic/mappings/        早期範例 Mapping，建立專案時可選匯入
tools/                    Google Sheets／Drive 批次建置 CLI
examples/                 示範腳本與合成資料
docs/                     技術文件、API 規格與整合指南
legacy/                   封存的舊版程式（Neo4j 時期）
docker-compose.postgres.yml  平台資料庫 PostgreSQL 範例
TODO.md                   已完成與規劃中的功能
```
