# Product TODO

目前架構：自適應 AI 查詢＋一般聊天，圖譜由來源即時投影。舊碼與整理前路線圖見 [legacy/README.md](legacy/README.md)。

- [x] 歸檔舊單步／靜態規劃、Neo4j API、匯入流程及未使用頁面。
- [x] 移除正式程式對 Neo4j、LangGraph 的相依；保留共用查詢引擎。
- [ ] 完整掃描關聯目標重複鍵；目前遷移品質預覽只讀取最多 5,000 筆。
- [ ] 補上 SQLite + PostgreSQL 實際來源的自適應端對端驗收。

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


## Project model

- [x] Scope mappings, sources, and build jobs to a project.
- [x] Create immutable Mapping-version snapshots at build time.
- [x] Require a selected project for graph and AI-query APIs.
