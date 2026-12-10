# Product TODO

目前架構：自適應 AI 查詢＋一般聊天，圖譜由來源即時投影。舊碼與整理前路線圖見 [legacy/README.md](legacy/README.md)。

- [x] 歸檔舊單步／靜態規劃、Neo4j API、匯入流程及未使用頁面。
- [x] 移除正式程式對 Neo4j、LangGraph 的相依；保留共用查詢引擎。
- [ ] 完整掃描關聯目標重複鍵；目前遷移品質預覽只讀取最多 5,000 筆。
- [ ] 補上 SQLite + PostgreSQL 實際來源的自適應端對端驗收。

## 大型專案的服務擴充

- [ ] 將大量匯入、關聯探索與向量索引移至獨立 Worker。API 回傳任務 ID，Worker 保存批次進度、支援中斷續跑及重試，並限制平行批次數。驗收時同時執行批次建置、開頁、展開圖譜和 AI 查詢。
- [x] 將平台狀態由 SQLite 遷移到 PostgreSQL，包括帳號、權限、專案、Mapping 版本、任務和通知。透過 repository 維持現有 API，以 Alembic 管理結構，提供含預檢、列數與雜湊比對的搬移腳本；整理資料集與文件流程結果在 PostgreSQL 模式改存資料庫 schema。
  - [ ] 欄位名稱超過 63 bytes 的整理資料集仍保留為 SQLite 檔（PostgreSQL 識別字上限）。
  - [ ] 修正 `test_key_is_denied_after_membership_is_removed`：成員移除後 API Key 測試失敗。
- [ ] 將專案 Mapping YAML 納入平台資料庫或提供一鍵匯出／還原，避免換目錄後專案變空；並分離草稿與生效模型。

## Phase 1 — Project workspace MVP

- [x] Create a project list, project workspace routes, and project overview page.
- [x] Manage project-scoped Mapping versions and restore a version to draft.
- [x] After a successful build, guide the user to that project's graph view.
- [x] Show graph node/relationship counts, source details, and build history on project overview.
- [x] Show unpublished Mapping draft changes clearly.
- [x] Record the Mapping version used by every build job and display it in history.
- [x] Disable and delete source profiles within a project.
- [x] Edit source profile names and connection settings within a project.
- [x] Import legacy example mappings into a newly created project.

## Phase 2 — Reliable ingestion for daily use

- [x] Validate Mapping fields, keys, and relationship targets before a build starts.
- [ ] Add source-scoped Mapping validation while editing, so adding a source does not require revalidating unrelated sources at every wizard step; retain full-project validation before publish.
- [x] Preview entities, relationships, and expected row counts before a build.
- [x] Support full rebuild and safe incremental ingestion.
- [x] Report incremental created, updated, unchanged, and skipped node counts.
- [ ] Allow build-job cancellation and retry with preserved error logs.
- [x] Report data-quality samples for null keys, unmatched relations, and skipped rows.
- [x] Detect and report duplicate source keys.
- [x] Detect source-deletion cleanup candidates without automatic deletion.
- [ ] Build a cleanup-candidate UI for source rows removed from an incremental sync.
- [ ] Allow users to mark selected cleanup candidates inactive while retaining graph history.
- [ ] Add audited, double-confirmed permanent deletion for selected cleanup candidates.
- [ ] Show incremental job summaries and cleanup candidates in project build history.
- [x] Add automated integration tests: SQLite → Mapping → read-only graph projection → project-isolated query.

## Data import before Mapping — AI advice and preview

目前主流程：使用者在「資料導入」選取來源，取得 LLM 修改建議、來源專屬操作方式及唯讀前後預覽；使用者自行修改來源後重新匯入／檢查，再直接前往該來源的 Mapping。平台不回寫來源，也不建立整理後副本。

- [x] 主鍵建議固定先新增領域化 UUID 欄位，並要求放在表格最前面；不以普通欄位的抽樣唯一性取代主鍵。
- [x] 預覽標示新增欄與變更欄，預覽 UUID 明確以示意值呈現。
- [x] 依 Google Sheets、Excel／CSV、PostgreSQL、SQLite 顯示可照做的修改指引。
- [x] 修改後重新匯入或選擇更新來源，可直接進入該來源的 Mapping 設定。
- [x] Mapping 可設定 Entity 的節點顯示欄位；圖譜、搜尋與列表顯示欄位值，空值時退回主鍵。

- [x] Unify uploaded files and existing project sources in the data-import preflight flow.
- [x] Allow per-table preflight before a Mapping exists; inspect multiple tables and retain per-table cleanup rules.
- [x] Add full-table null and duplicate checks for primary-key candidates, distinguishing sampled checks from full checks.
- [x] Let users opt out of sending sample values and relation-match examples to the configured LLM; omit these values from its prompt by default in the import UI.
- [x] Manage staged-file versions and deletion; block deletion when a Mapping still uses the uploaded source.
- [x] Provide project-wide Mapping context to the LLM when it proposes an Entity name and primary-key strategy; Entity suggestions are prefilled for user confirmation.
- [x] Support primary-key strategies during data import:
  - [x] Fully verify selected source-key or composite identity fields; generate a stable namespaced platform ID from the project, source/table, Entity, and verified identity values.
  - [x] When no reliable source identity exists, generate random UUIDs and save them into an immutable snapshot; never use preview IDs or row numbers as persistent IDs.
  - [x] Persist generated IDs in the prepared dataset; stable identity inputs reproduce the same platform ID when prepared again from the same source scope.
- [x] Save a project-scoped SQLite prepared dataset containing confirmed transformations and `platform_id`; expose it as a selectable Build source only after confirmation.
- [x] Preserve the original uploaded file or read-only external source; materialize confirmed transformations into the prepared dataset without writing to the original.
- [x] Show cross-table key candidates from the project’s active sources and staged uploads; report sample/full scope, coverage, duplicate-key evidence and whether the target already has a Mapping.
- [x] Let users explicitly confirm relation intents, persist them with the prepared source, preselect that source in Build, and draft relations for mapped targets; unresolved targets remain visible until their Mapping exists.
- [ ] Resolve relation keys against generated platform IDs when a stable source key or verified crosswalk exists; report ambiguous and unmatched rows instead of guessing.
- [ ] Define and show resynchronization behavior:
  - [ ] Upsert by stable source key or verified composite key while retaining platform IDs.
  - [ ] Require explicit matching fields and report ambiguous matches when the source has no primary key.
  - [ ] Treat sources without reliable matching fields as versioned snapshots; never silently replace the active prepared dataset.
- [ ] Add an import review step showing Entity, key strategy, full-check results, generated-ID examples, relation impacts, and the resync policy before saving the prepared dataset.
- [ ] Add integration tests for persistent ID stability, repeated sync, inserted/updated/deleted rows, duplicate identities, relation-key resolution, and project isolation across uploaded and existing sources.

## Phase 3 — General-purpose data and Mapping support

- [x] Add PostgreSQL source-profile configuration and schema adapter foundation.
- [x] Complete PostgreSQL graph projection and single-Entity query support.
  - [x] Resolve source profiles through `SourceAdapter` by `source_type`.
  - [x] Remove direct SQLite connections from projection and query services.
  - [x] Support PostgreSQL graph records and relation expansion.
  - [x] Return an explicit error for unsupported cross-source SQL joins.
  - [x] Add PostgreSQL adapter contract and integration tests.
- [ ] Add PostgreSQL source-profile editing and connection-test feedback.
- [x] Implement Google Sheets source adapter.
- [ ] Implement MySQL source adapter.
- [ ] Separate source credentials from Mapping definitions.
- [ ] Support property-to-property relation matching, not only ID foreign keys.
- [ ] Build production-grade federated cross-source querying without mixing source data.
  - [ ] Move relation join rules from free-form Mapping YAML into a validated, versioned repository model.
  - [ ] Define restricted `SourceAdapter` query capabilities: projected columns, filters, batched key lookup, pagination, row estimates, and limits.
  - [ ] Add a `SemanticQueryPlanner` that produces bounded, project-scoped query plans and selects the filtered side first.
    - [x] Define a Mapping-constrained query-plan DSL: entity projections, approved filters, published relation-rule key handoffs, bounded pagination, and no raw SQL.
    - [ ] Add cost estimation for candidate start points using source row estimates, filter selectivity, key cardinality, and relation direction; reject plans that cannot fit policy budgets.
    - [ ] Add deterministic plan rewriting/reordering: choose the lowest-cardinality valid filtered side first, or return an explicit request for narrower filters.
    - [ ] Support adaptive plans: after each bounded source lookup, provide only key counts and approved summaries to choose the next step; enforce maximum hops (3–5), cycle detection, and total budget.
    - [ ] Add an adaptive execution loop that validates every follow-up LLM step against the same DSL and stops on empty results, policy exhaustion, duplicate/cyclic paths, or a completed answer.
    - [ ] Validate every LLM-proposed step against project Mapping, field permissions, relation-rule direction, allowed operators, source availability, cycle detection, and data/key/result/time budgets.
    - [ ] Audit both the LLM candidate plan and the final executed plan, including per-step source, cardinality, rule/version lineage, rewrites, and policy rejections.
  - [ ] Add a `FederatedJoinExecutor` for Mapping-approved one-hop joins with parameterized source subqueries.
    - [x] First slice: bounded one-hop equality join over the restricted adapter contract, with source lineage.
  - [ ] Return field-level source provenance, join-rule version, and Mapping version for every federated result.
  - [ ] Enforce per-source timeouts, row/key/result limits, memory budgets, and explicit errors when a plan exceeds policy.
    - [x] First slice: join-key/source-row/result-row limits and an overall executor time budget.
  - [ ] Add query audit events with plan summary, source set, Mapping version, counts, duration, and failures; never store credentials.
    - [x] First slice: persist query kind, Mapping version, Entity lineage, plan summary, counts, duration, and errors.
  - [ ] Add real SQLite + PostgreSQL end-to-end integration tests; use Google Sheets only for bounded lookup/cache test cases.
    - [x] Acceptance baseline: two independent SQLite source profiles → Mapping resolution → adapter lookup → federated join → lineage result.
  - [ ] Add a materialized read-model option for approved high-volume or high-frequency federated queries.
- [x] Ingest multiple SQLite sources into one project.
- [ ] Support concept-level Identity Mapping across source-backed data models.
  - [x] Persist project-scoped entity alignments with source/target matching columns.
  - [x] Expose `CONCEPT_EQUIVALENT_TO` edges in the conceptual graph and LLM schema description.
  - [x] Preserve existing entity mappings when a later source-backed model is added to a project.
  - [x] Add a project UI to create, review, and remove Identity Mappings such as `GoogleSheetAsset.asset_code ↔ Asset.asset_code`.
  - [x] Preview exact matches, unmatched keys, null keys, and duplicate keys before publishing an Identity Mapping.
  - [x] Validate identity cardinality (default one-to-one); block publishing when either side has duplicate non-empty keys.
  - [x] Allow an explicit normalization rule for safe keys.
  - [ ] Connect the existing identity-expansion query helper to adaptive execution; the current adaptive entry point does not apply the UI option.
  - [x] Return both source records and field-conflict provenance when an LLM query follows an Identity Mapping.
  - [x] Add audit history and Mapping-version snapshots for Identity Mapping changes.
- [x] Provide declarative, file-backed Mapping templates and apply them from the existing data-model wizard.

## 本體資料自動化 Flow（n8n-style）

目標：使用者以節點設計「觸發 → Mapping 本體資料 → 關係展開 → 條件分流 → 站內提醒」。文件抽取 Pipeline 保持獨立。設計細節見 [ONTOLOGY_WORKFLOW_DESIGN.md](docs/ONTOLOGY_WORKFLOW_DESIGN.md)。

- [x] 建立獨立的自動化 Flow 草稿資源與 DAG JSON 儲存（目前未做版本快照）。
- [x] 建置滿版空白畫布與分類節點庫：觸發條件、圖譜資料、流程控制、Google API、動作；支援右鍵新增與拖曳放置。
- [x] Flow 移至左側全域選單，依使用者可存取專案載入 Flow 與圖譜 Mapping。
- [x] 節點以 Mapping Entity key／Relation／Property 作設定來源；顯示名稱與儲存識別分開，不複製本體 schema。
- [x] 後端驗證 Mapping Entity／Property／Relation、條件欄位、分流出口、循環與必要 Connector 設定。
- [x] 提供手動執行、結果預覽、逐節點筆數／狀態與執行歷史；這是實際執行，會觸發設定的動作。
- [x] 限制 DAG 為 40 個節點／80 條連線、每節點最多 500 筆輸出、來源讀取最多 5000 筆，並限制延遲與 Webhook timeout。
- [x] 保存 Flow 執行記錄；站內提醒有去重、已讀狀態與來源 Entity／record ID。
- [x] 提供獨立 worker 支援排程與資料異動輪詢，資料庫交易避免多 worker 重複 claim；尚未提供失敗重試與版本回溯。
- [ ] 將自然語言 Flow 草稿設為可選輔助；LLM 不得直接啟用流程或執行任意程式碼、SQL、HTTP。
- [x] 加入 Gmail Connector：Google OAuth、最小所選 scope、Fernet 加密 refresh token、連結／解除連結；不重用 Sheets Service Account。
- [x] Gmail 支援上游欄位模板與明確執行；排程需先啟用 Flow。尚未做重試冪等鍵與寄送前 dry-run。
- [x] 加入 typed Gmail、Google Sheets 讀取、Google Calendar 建立事件 Connector，不提供任意 HTTP API 節點。
- [x] 加入受限 HTTPS Webhook、人工核准與續跑；尚未加入 Google Chat 或來源資料寫入。

## Phase 4 — Production operation and governance

- [ ] Add users, organizations, project roles, and authorization checks.
- [ ] Record query audit trails, source lineage, and AI-query history.
- [ ] Replace in-process background jobs with a persistent asynchronous worker and queue.
- [ ] Add Docker Compose/deployment configuration, health monitoring, backup, and restore procedures.
- [ ] Add API rate limiting, credential management, encryption, and data-retention/deletion policies.

## Project isolation before production

- [ ] Enforce per-project source access controls and archival policies.

## Graph exploration

- [x] Add instance search to the graph page so users can find nodes beyond the initial preview limit and open the selected instance in the graph.
  - [x] Search by mapped searchable fields and show the Entity, source, and identifying values in results.
  - [x] Focus/highlight an already loaded node or fetch and add it to the graph when it is not loaded.
  - [x] Let users expand the selected instance's mapped relationships on demand, with bounded results to preserve graph responsiveness.
- [ ] Unify searchable-field behavior across graph instance search and AI query filters.
  - [ ] Treat missing `searchable` in existing mappings as enabled by default; persist explicit `searchable: true/false` when a Mapping is saved, and generate new properties as searchable by default.
  - [ ] Reject AI-proposed filters on fields with `searchable: false`; keep mapped relation-key handoffs available internally without exposing them as general AI filters.
  - [x] Apply the same searchable-field allowlist to graph and instance-list search; do not fall back to searching every property when no searchable fields are configured.
  - [ ] Start with type-aware matching (text contains; numeric/date/identifier exact matching) and revisit explicit per-field modes if range or richer search behavior is needed.

## AI query filter reliability and source reads

目前 AI 查詢使用 ReAct 工具 `search_records`、`list_records`、`count_records`。條件搜尋使用 Mapping 語意欄位的固定 filter schema；Google Sheets 在快取未命中時只讀查詢所需欄位，再於平台內篩選，因 Sheets 不支援任意 SQL 條件下推。以下 issue 記錄本次修改的問題、處理方式與驗收條件。

以下程式修改已完成，尚未執行自動測試或連接實際 Google Sheets 驗收。

1. **[x] 固定 filter 結構與運算子**
   - **問題：** `filters` 目前是寬鬆的 `list[dict]`；模型可能輸出 `{"功能":{"$in":[...]}}` 或 `{"項目":"課程管理"}`，但後端要求 `field`、`operator`、`value`。
   - **處理：** 在 `backend/app/services/nl_query_graph.py` 定義明確的 filter 輸入模型／JSON Schema。每個條件必須有 `field`、`operator`、`value`；`operator` 僅接受平台支援的 `=`, `!=`, `IN`, `LIKE`, `>`, `>=`, `<`, `<=`。`field` 使用 Mapping 中的語意 property 名稱，再由既有 Mapping 驗證轉成來源欄位。明確描述多個 filters 為 AND，`IN` 為同欄位符合任一列值。
   - **驗收：** 工具 schema 顯示 filter 必填欄位及合法運算子；格式錯誤或欄位不在 Mapping 時回傳可理解的驗證錯誤，不會被當成成功查詢。

2. **[x] 分離條件搜尋與無條件列出，防止清空條件退回查詢**
   - **問題：** `search_records(filters=[])` 是有效請求。模型在 filter 格式錯誤後可能刪除條件並成功讀取未篩選資料。
   - **處理：** `search_records` 改為必須至少包含一項 filter；新增受限的 `list_records`，只在使用者明確要求瀏覽／列出資料時使用，預設最多回傳 20 筆並支援欄位投影及分頁。`count_records` 維持專責計數，可接受零項或多項條件。搜尋錯誤只回傳修正指引，不自動清空 filters 或改呼叫 `list_records`。
   - **驗收：** 空 filters 的 `search_records` 在工具輸入驗證階段即被拒絕；有條件搜尋的格式錯誤不會產生無條件資料列結果；明確列出資料仍可取得有上限的頁面結果。

3. **[x] 補足 LLM 查詢意圖及 filter 使用指引**
   - **問題：** system prompt 和工具說明未明確要求模型將使用者提到的名稱、編號、狀態、日期等條件轉成 filters，也未清楚指示何時列出資料或計數。
   - **處理：** 更新工具 docstring 與 system prompt：問題包含條件時使用 `search_records` 並保留所有條件；只有使用者明確要求瀏覽／列出資料時使用 `list_records`；總筆數問題使用 `count_records`；格式錯誤時應依驗證訊息修正格式，不得刪除條件。提供正確 JSON 範例，說明 AND 與 IN 語意，並提醒只選回答所需的欄位。避免在使用者沒有指定功能清單時自行加上過度限制的 `IN` 條件。
   - **驗收：** 對明確條件問題，工具輸入包含相應 filters；一般列出問題不被強制套用虛構條件；計數問題使用計數工具而非撈取資料列。

4. **[x] 補足查詢診斷與 filter 執行紀錄**
   - **問題：** 單看工具呼叫或最終答案不易區分模型未提供條件、filter 格式錯誤、Mapping 欄位驗證失敗、來源執行錯誤或查無資料。
   - **處理：** 在查詢 trace／技術細節中記錄工具名稱、原始 filters、正規化後的語意欄位／運算子／值、選取欄位、來源、結果筆數及錯誤。敏感值依現有稽核政策遮罩；不可記錄憑證或 API 金鑰。保留每次重試的工具呼叫，清楚標示失敗與成功結果。
   - **驗收：** 查詢細節能指出每次呼叫的條件是否成功解析及套用、回傳幾筆，以及錯誤發生於驗證或來源讀取階段；不洩漏來源憑證或敏感金鑰。

5. **[x] 降低 Google Sheets 篩選時的來源讀取量**
   - **問題：** Google Sheets `query_rows` 目前沿用通用 adapter 行為，先讀取整張工作表再於平台內套用 filters；因此即使 LLM 條件正確，仍可能產生大量來源讀取與延遲。SQLite／PostgreSQL 則可將條件下推至資料庫。
   - **處理：** 在 `backend/app/adapters/google_sheets_source_adapter.py` 為查詢實作欄位投影：只讀取回傳欄位與 filter 欄位，再於平台內篩選、分頁；維持 Mapping 欄位驗證、結果筆數上限及快取。記錄每次實際讀取的工作表、欄位、列數、耗時及快取命中狀態。若來源資料規模仍使整欄掃描不適用，再另行設計同步至本機資料庫的讀取模型及新鮮度政策；Google Sheets 本身不提供與 SQL 相同的任意條件查詢下推。
   - **驗收：** Sheets 查詢不再下載與查詢無關的欄位；篩選結果與目前語意一致；來源讀取量與快取情形可觀測；大資料量讀取模型另有明確同步與資料新鮮度規則。


## Project model

- [x] Scope mappings, sources, and build jobs to a project.
- [x] Create immutable Mapping-version snapshots at build time.
- [x] Require a selected project for graph and AI-query APIs.
