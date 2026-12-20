# 資料導入、Mapping、查詢與自動化服務

## Overview

此目錄執行來源解析、資料預檢、Mapping 儲存、圖譜投影、模型查詢、文件工作流以外的自動化與通知。它與 [API](../api/README.md)、[來源 adapter](../adapters/README.md)、[平台狀態](../repositories/README.md) 和 [語意模型](../semantic/README.md) 一起組成後端主要資料路徑。文件抽取與發布目前由 API 模組本身實作。

## Interface

| 模組 | 主要介面 |
| --- | --- |
| `source_resolution.py` | `resolve_entity_source_adapters` 為指定 Entity 選取啟用的專案來源並重用本次呼叫中的 adapter。舊 SQLite 路徑呼叫可用 `resolve_entity_source_paths`。[source_resolution.py:resolve_entity_source_adapters] [source_resolution.py:resolve_entity_source_paths] |
| `source_diagnostics.py` | `inspect_source_schema` 包裝來源探勘，`diagnose_source_error` 與 `source_error_http_exception` 將來源錯誤轉成 API 可用的診斷。[source_diagnostics.py:inspect_source_schema] [source_diagnostics.py:diagnose_source_error] [source_diagnostics.py:source_error_http_exception] |
| `runtime_credentials.py` | 讀寫專案與使用者來源的加密憑證，依來源類型組裝 runtime config，並清理舊明文欄位。[runtime_credentials.py:store_source_credential] [runtime_credentials.py:store_user_source_credential] [runtime_credentials.py:source_config_with_runtime_password] [runtime_credentials.py:user_source_config_with_runtime_secret] [runtime_credentials.py:redact_legacy_source_secrets] |
| `http_json_openapi.py` | `preview_openapi_spec` 從文字 JSON/YAML 解析 OpenAPI 3.0 或 3.1 的 GET 操作與參數供使用者挑選。[http_json_openapi.py:preview_openapi_spec] |
| `data_preflight.py` | `profile_table` 產生欄位、樣本和鍵的描述。關係候選由 `relation_candidates`、`relation_candidates_for_batch` 及 `select_relation_tables` 建立。匯入規劃支援基本 Mapping、模型建議、候選驗證和樣本轉換預覽。[data_preflight.py:profile_table] [data_preflight.py:relation_candidates_for_batch] [data_preflight.py:basic_import_mapping] [data_preflight.py:propose_import_batch_plans] [data_preflight.py:verify_automatic_relations] [data_preflight.py:preview_transformations] |
| `uploaded_table_adapter.py` | `UploadedTableAdapter.from_upload` 以檔案目錄建構 adapter。介面包含 schema、欄位、分頁、過濾、取值、主鍵重複檢查、計數與群組，`upload_directory` 解析專案或使用者與上傳 ID。[uploaded_table_adapter.py:UploadedTableAdapter] [uploaded_table_adapter.py:upload_directory] |
| `upload_snapshot.py` | `UploadSnapshot.open` 開啟或建置檔案列快取，`UploadSnapshot.read` 依工作表與列位置取得切片。[upload_snapshot.py:UploadSnapshot.open] [upload_snapshot.py:UploadSnapshot.read] |
| `managed_tables.py` | `ManagedTableStore` 在 PostgreSQL 模式下為整理資料集（`pd_…`）與文件流程發布（`doc_…`）各建一個 schema，`managed_table_schemas` 記錄所屬專案供刪除；`ManagedTableAdapter` 以同一份 SQLite 來源契約讀寫該 schema。[managed_tables.py:ManagedTableStore] [managed_tables.py:ManagedTableAdapter] |
| `prepared_dataset.py` | `create_prepared_dataset` 執行轉換、驗證來源／複合識別鍵或生成快照鍵，寫成 SQLite 檔，或在 PostgreSQL 模式寫入專屬 schema，並產生來源可用的欄位資訊。[prepared_dataset.py:create_prepared_dataset] [prepared_dataset.py:validate_identity] |
| `mapping_service.py` | `MappingService` 提供單一 Mapping 的列舉、讀取、寫入、刪除及批次替換。另有可重入的跨程序檔案寫鎖、目錄 manifest 及 catalog。[mapping_service.py:MappingService] [mapping_service.py:mapping_write_lock] [mapping_service.py:mapping_manifest] [mapping_service.py:mapping_catalog] |
| `mapping_template_catalog.py` | `list_mapping_templates` 載入內附 `backend/data/mapping_templates/*.yaml`，每筆 ID 須匹配檔名。[mapping_template_catalog.py:TEMPLATE_DIR] [mapping_template_catalog.py:list_mapping_templates] |
| `mapping_relations.py` | `mapping_relations` 從 Mapping 萃取可供查詢用的關係。另提供舊規則轉換及判斷哪些規則已寫入 Mapping。[mapping_relations.py:mapping_relations] [mapping_relations.py:migrate_legacy_relations] [mapping_relations.py:represented_legacy_relation_ids] |
| `entity_alignment.py` | `normalize_identity_key`、`preview_entity_alignment` 與 `preview_mapping_relation` 計算鍵值正規化、比對與唯一性品質資訊。[entity_alignment.py:normalize_identity_key] [entity_alignment.py:preview_entity_alignment] [entity_alignment.py:preview_mapping_relation] |
| `relation_backfill.py` | `find_published_relation_candidates` 與 `plan_published_relations` 分析參與補建的 Mapping 和資料表關係；實際寫入由 Builder 路由協調。[relation_backfill.py:find_published_relation_candidates] [relation_backfill.py:plan_published_relations] [../api/builder.py:backfill_published_relations] |
| `data_quality.py` | `preview_mappings_by_source` 依 Entity 的 adapter 取得節點、鍵與關係品質指標，`preview_mappings` 提供單一 SQLite 來源介面。[data_quality.py:preview_mappings_by_source] [data_quality.py:preview_mappings] |
| `ingestion_job.py` | `IngestionJob`、`create_job`、`get_job` 保存及讀回建置狀態與紀錄。狀態 enum 為 `pending`、`running`、`done`、`failed`。[ingestion_job.py:IngestionJob] [ingestion_job.py:JobStatus] [ingestion_job.py:create_job] [ingestion_job.py:get_job] |
| `project_graph_schema.py` | `project_graph_schema` 組合 Mapping、來源和對齊等資訊成專案概念圖，含彙總和快取。[project_graph_schema.py:project_graph_schema] |
| `graph_projection.py` | `GraphProjectionService` 提供按需 Entity 分頁、關鍵字搜尋、鄰居展開、整圖快照、列表讀取及可編輯欄位寫回。[graph_projection.py:GraphProjectionService.entity_nodes] [graph_projection.py:GraphProjectionService.search] [graph_projection.py:GraphProjectionService.neighbors] [graph_projection.py:GraphProjectionService.project] [graph_projection.py:GraphProjectionService.records] [graph_projection.py:GraphProjectionService.update_record] |
| `schema_navigation.py` | `SchemaNavigationService` 建立 schema 文件和向量快取，支援關鍵字搜尋，以及有 embedding 設定時的批次相關性排名；`search_many` 以 RRF 合併多條查詢的排名並可釘選 Entity。[schema_navigation.py:SchemaNavigationService.refresh] [schema_navigation.py:SchemaNavigationService.search] [schema_navigation.py:SchemaNavigationService.rank_batch] |
| `project_vocabulary.py` | `ProjectVocabularyService` 重新索引設定為 `vocabulary_index` 的欄位值，搜尋時結合字面及可選的向量相似度。[project_vocabulary.py:ProjectVocabularyService.refresh] [project_vocabulary.py:ProjectVocabularyService.search] |
| `nl_query_graph.py` | `NLQueryGraph.run`、`stream_events` 使用 LangChain agent 與 OpenAI 相容模型。工具提供 schema／詞彙搜尋、條件與列表讀取、計數和群組計數；串流回報工具活動及完成事件。[nl_query_graph.py:NLQueryGraph._make_agent] [nl_query_graph.py:NLQueryGraph.run] [nl_query_graph.py:NLQueryGraph.stream_events] |
| `query_planning.py` | `QueryPipelineSettings` 讀取規劃相關環境變數；`plan_question`、`verify_results`、`synthesis_messages` 呼叫模型並驗證輸出；`normalize_plan` 限制清單長度、只保留存在的 Entity，子問題相依關係錯誤時退回單一步驟。[query_planning.py:normalize_plan] [query_planning.py:dependency_levels] [query_planning.py:rule_verification] |
| `query_pipeline.py` | `PlannedQueryRun` 依序執行：規劃（資料表推測）→ 詞彙預查 → 以每個推測做 Schema 檢索得到候選表 → 在候選表的名稱欄位確認問題中的值得到確認表（不呼叫模型，沒有確認表時重新推測）→ 執行（多跳／多部分問題才拆子問題，獨立者平行）→ 檢查與重新規劃 → 整合回答；規劃失敗時回到單一 agent 流程。[query_pipeline.py:PlannedQueryRun.events] [query_pipeline.py:PlannedQueryRun._check_tables] |
| `sqlite_semantic_query.py` | `SemanticQueryService` 驗證並執行結構化 Mapping 查詢，提供舊對齊展開功能；`SQLiteSemanticQueryService` 是保留的類別名稱，建構式也接受通用 adapter。[sqlite_semantic_query.py:SemanticQueryService] [sqlite_semantic_query.py:SemanticQueryService.execute_with_identity_mappings] [sqlite_semantic_query.py:SQLiteSemanticQueryService] |
| `federated_join.py` | `FederatedJoinExecutor.execute_relation_filter` 從關係目標查鍵，再以鍵集合查來源；受 `FederatedQueryPolicy` 的列數、鍵數及耗時限制。[federated_join.py:FederatedJoinExecutor.execute_relation_filter] [federated_join.py:FederatedQueryPolicy] |
| `semantic_query_planner.py` | `SemanticQueryPlanner` 驗證 Mapping 白名單與關係 handoff，支援執行 records、count、group_count 步驟。這是獨立可驗證的服務，現行 AI agent 另有工具執行路徑。[semantic_query_planner.py:SemanticQueryPlanner.validate] [semantic_query_planner.py:SemanticQueryPlanner.execute_adaptive_step] [nl_query_graph.py:NLQueryGraph._make_agent] |
| `adaptive_query_session.py` | `AdaptiveQuerySession` 在記憶體保存規劃步驟、結果、聚合摘要與可交給下一步的關聯鍵。[adaptive_query_session.py:AdaptiveQuerySession] |
| `automation_executor.py` | `execute_flow` 依拓樸執行觸發、專案資料讀取、資料處理、關係跟隨、通知、Google、Webhook、延遲及核准節點。[automation_executor.py:execute_flow] [automation_executor.py:_topological] |
| `automation_google.py` | Google OAuth 連線的建立、查詢、撤銷和 access token 取得，另提供 Gmail 寄送、Sheets 讀取與 Calendar 新增事件。[automation_google.py:authorization_url] [automation_google.py:complete_authorization] [automation_google.py:access_token] [automation_google.py:gmail_send] [automation_google.py:sheets_read] [automation_google.py:calendar_create_event] |
| `notification_service.py` | `publish_notification` 為共用通知事件寫入入口，接受專案、模組、事件類型、紀錄來源及去重鍵。[notification_service.py:publish_notification] |

## Invariants

- 優先採 Mapping 的 `ingestion.source_id`，來源必須啟用且能提供對應表。舊 Mapping 沒有來源 ID 時按可用來源順序找相容表與來源類型。[source_resolution.py:resolve_entity_source_adapters]
- 暫存表格支援 CSV、TSV、XLSX，轉換只接受指定欄位的 `trim_whitespace` 及 `blank_to_null`。整理資料集的 `source`、`composite` 策略要求非空且唯一的識別組合，`snapshot` 策略為每列產生隨機平台鍵。[uploaded_table_adapter.py:UploadedTableAdapter._load] [uploaded_table_adapter.py:UploadedTableAdapter._apply_transformations] [prepared_dataset.py:validate_identity] [prepared_dataset.py:create_prepared_dataset]
- 上傳列快取以原檔大小與修改時間辨別修訂，建置時加鎖並由暫存檔替換。缺少已建快取時會在可寫的上傳目錄建立，遇指定檔案系統／SQLite 錯誤時可回退原始檔解析。[upload_snapshot.py:UploadSnapshot.open] [uploaded_table_adapter.py:UploadedTableAdapter.__init__]
- 圖譜節點用 Entity 與來源主鍵識別；寫回限 adapter 支援更新且已 Mapping 的非保護欄位，主鍵、關係鍵及對齊鍵受保護。[graph_projection.py:GraphProjectionService._node_id] [graph_projection.py:GraphProjectionService.editable_fields] [graph_projection.py:GraphProjectionService.update_record]
- AI 查詢預設先由規劃步驟拆解問題（`AI_QUERY_PLANNER`），整次查詢有軟性時間預算（`AI_QUERY_TIME_BUDGET_SECONDS`），超過後不再啟動新的子問題或重新規劃；重新規劃次數上限為 `AI_QUERY_MAX_REPLANS`。所有 prompt 來自 [`app/prompts/`](../prompts/README.md)。[query_pipeline.py:PlannedQueryRun] [query_planning.py:QueryPipelineSettings]
- AI 查詢工具只接受可從 Entity Mapping 查到的欄位，並按工具限制範圍與輸出。同一前置條件不等同於每次 agent invocation 有全域步驟或總耗時限制。獨立 planner 的步驟、列與關聯鍵限制來自其 policy/session。[nl_query_graph.py:NLQueryGraph._make_agent] [nl_query_graph.py:NLQueryGraph.run] [semantic_query_planner.py:QueryPlanPolicy] [adaptive_query_session.py:AdaptiveQuerySession]
- Schema embedding 未配置或失敗時回退關鍵字排名。詞彙索引中的不同原字串分別保存，向量只參與排序，來源失敗時保留該 Entity 既有詞彙。[schema_navigation.py:SchemaNavigationService.rank_batch] [project_vocabulary.py:ProjectVocabularyService.refresh] [project_vocabulary.py:ProjectVocabularyService.search]

## Side Effects

- 原始上傳可衍生列快取 SQLite；整理資料集另寫出可登錄為資料來源的 SQLite 檔或 PostgreSQL schema（`managed_tables.py`）。Mapping 寫入及刪除修改專案 YAML 和檔案鎖。[upload_snapshot.py:UploadSnapshot.open] [prepared_dataset.py:create_prepared_dataset] [mapping_service.py:MappingService.save_mapping] [mapping_service.py:MappingService.replace_all]
- 來源與投影透過 adapter 讀取資料庫、Google 或 HTTP 來源；圖譜欄位編輯可寫回來源。預檢、AI 查詢及可選 embedding 呼叫外部模型，索引向 SQLite 保存向量、詞彙值和來源資訊。[source_resolution.py:resolve_entity_source_adapters] [graph_projection.py:GraphProjectionService.update_record] [data_preflight.py:propose_import_batch_plans] [nl_query_graph.py:NLQueryGraph._make_agent] [schema_navigation.py:SchemaNavigationService.refresh] [project_vocabulary.py:ProjectVocabularyService.refresh]
- 自動化可讀資料、寫入核准與通知、送出 Webhook 或 Gmail、讀 Sheets 及建立 Calendar 事件。行為依節點設定；授權和更新權杖儲存在平台狀態。[automation_executor.py:execute_flow] [automation_google.py:complete_authorization] [automation_google.py:access_token] [notification_service.py:publish_notification]

## 結構與風險

| 優先級 | 目前行為與影響 |
| --- | --- |
| 高 | **AI 查詢入口沒有產品層的執行總預算。** 同步及串流的 agent 都設極高的 recursion limit，獨立的 `AdaptiveQuerySession` 和 planner 預算未掛入入口。長工具回圈可能延長請求並增加模型或來源用量。[串流](./nl_query_graph.py#L643)／[同步](./nl_query_graph.py#L702)／[獨立 session](./adaptive_query_session.py#L12) |
| 中 | **Identity Mapping 展開參數在 AI 入口無作用。** 同步 API 將 `expand_identity_mappings` 傳給 `run`，其函式體未使用。串流只傳問題與對話；結構查詢服務另有 `execute_with_identity_mappings`。[同步入口](./nl_query_graph.py#L702)／[串流路由](../api/query.py#L221)／[結構式展開](./sqlite_semantic_query.py#L130) |
| 中 | **圖譜全 Entity 解析擴大故障範圍。** AI 查詢服務及圖譜編輯先建立整個專案的 adapter 集；未被本次操作使用的壞來源也可能阻止執行。按 Entity 展開已用較窄範圍。[查詢服務](../api/query.py#L129)／[寫回](../api/query.py#L356)／[單 Entity 展開](../api/query.py#L376) |
| 中 | **列快取改善單純分頁，部分讀取仍要展開整表。** 第一份快取透過 pandas 讀檔；鍵篩選、查找、重複檢查及聚合可能載入整張快取表，資料量大時記憶體和執行時間仍隨列數增加。[初次建置](./uploaded_table_adapter.py#L53)／[分頁](./uploaded_table_adapter.py#L263)／[聚合](./uploaded_table_adapter.py#L326) |
| 中 | **排程更新的索引缺乏持久執行保證。** Builder 將 refresh 加入 HTTP BackgroundTasks，API 程序結束時工作可能未完成。詞彙查詢讀取已存索引，schema 排名則另有關鍵字路徑。[排程](../api/builder.py#L270)／[詞彙查詢](./project_vocabulary.py#L186)／[Schema 搜尋](./schema_navigation.py#L223) |

## Verification

從 `backend/` 執行 `PYTHONPATH=. python -m unittest discover -s tests -v`。專案的測試涵蓋來源 adapter 契約、批次導入、投影、對齊、詞彙、查詢規劃與跨來源 handoff。
