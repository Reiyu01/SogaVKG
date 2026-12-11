# FastAPI 路由與權限

## Overview

此層把 HTTP 請求轉成專案、Mapping、查詢、文件流程、自動化或協作操作。入口在 [應用程式](../README.md)，資料處理規則在 [服務層](../services/README.md)，持久狀態在 [儲存層](../repositories/README.md)。[既有 API 規格](../../../docs/API_SPEC.md) 提供用戶端範例，本頁記錄目前註冊的邊界與行為。既有 API 規格末段只列 AI scope，現行外部路由亦使用 `ingestion:write`。

## Interface

| 模組 | 公開介面與呼叫責任 |
| --- | --- |
| `auth.py` | `/auth` 提供註冊、登入、登出、當前使用者、管理員帳號與專案分派，以及專案 API Key 的建立、清單、撤銷。跨模組使用 `current_user`、`authenticate_project_api_key` 與 `auth_scope_middleware`。[auth.py:router] [auth.py:authenticate_project_api_key] [auth.py:auth_scope_middleware] |
| `teams.py` | `/teams` 管理團隊、成員與邀請，`/collaboration/projects/{project_id}` 管理個人及團隊分享。「邀請預覽 → 接受」與「建立 → 撤銷」各有端點。[teams.py:router] [teams.py:invite_team_members] [teams.py:accept_invitation] [teams.py:list_project_shares] |
| `builder.py` 專案與來源 | `/builder` 提供專案列表、建立與刪除、範本、專案 context/overview、來源清單與用量查詢、來源設定、啟用切換、schema 探勘與 OpenAPI 預覽。[builder.py:router] [builder.py:project_context] [builder.py:save_source] [builder.py:inspect_saved_source] [builder.py:preview_http_json_openapi] |
| `builder.py` 導入 | 專案資源包含 CSV、TSV、XLSX 原檔暫存、預檢、樣本轉換預覽、全表主鍵檢查、登錄來源／確認整理，亦支援選取已登錄來源後進行單表與批次預檢。[builder.py:upload_project_import] [builder.py:uploaded_data_preflight] [builder.py:full_uploaded_primary_key_check] [builder.py:register_uploaded_source] [builder.py:data_import_batch_preflight] [builder.py:confirm_source_preflight] |
| `builder.py` 模型 | `/builder/mappings` 讀取及批次儲存 Mapping，`/builder/mapping` 系列提供單筆及舊相容操作。專案端點提供 Mapping 選項、描述生成、驗證、品質預覽、版本查閱與還原。另有 Identity Mapping 預覽與管理，以及 `POST /builder/build`、`GET /builder/build/{job_id}`。[builder.py:replace_mappings] [builder.py:save_mapping] [builder.py:validate_mappings] [builder.py:build_preview] [builder.py:restore_mapping_version] [builder.py:entity_alignment_preview] [builder.py:start_build] [builder.py:get_build_status] |
| `builder.py` 外部建置 | `/api/v1/projects/{project_id}` 下的 `POST /auto-build`、`GET /auto-build/attempts/{attempt_id}` 與 `POST /auto-build/relations` 分別負責建置、查收據與已發布關係補建。[builder.py:external_router] [builder.py:external_auto_build] [builder.py:get_external_auto_build_attempt] [builder.py:backfill_published_relations] |
| `query.py` | `/query/ask` 回 JSON，`/query/ask/stream` 回 SSE。另有查詢稽核、概念圖、詞彙搜尋及概念 Mapping 查閱，還有整張投影、實例列表、搜尋、分頁展開、關係展開與記錄修改。外部 `POST /api/v1/projects/{project_id}/query` 提供非串流 AI 查詢。[query.py:router] [query.py:ask_stream] [query.py:get_graph] [query.py:get_project_vocabulary] [query.py:get_projection_entity] [query.py:get_projection_neighbors] [query.py:update_projection_record] [query.py:external_ai_query] |
| `pipelines.py` | `/builder/projects/{project_id}/pipelines` 提供文件流程定義、執行、執行紀錄、人工審閱及發布。[pipelines.py:router] [pipelines.py:run_pipeline] [pipelines.py:review_run] [pipelines.py:publish_run] |
| `automation_flows.py` | `/builder/projects/{project_id}/automation-flows` 提供流程儲存、驗證、手動執行、開關、Webhook Token、執行紀錄、通知、核准與 Google 連線。OAuth callback 為 `GET /integrations/google/callback`，Webhook 為 `POST /automation/webhooks/{flow_id}`。[automation_flows.py:router] [automation_flows.py:run_flow] [automation_flows.py:decide_approval] [automation_flows.py:google_oauth_callback] [automation_flows.py:receive_webhook] |
| `notifications.py` | `GET /notifications` 依專案與模組篩選並回未讀數，`POST /notifications/{notification_id}/read` 與 `POST /notifications/read-all` 寫入個人已讀狀態。[notifications.py:list_notifications] [notifications.py:mark_notification_read] [notifications.py:mark_all_notifications_read] |
| `resource_library.py` | `/resource-library` 管理使用者來源、暫存匯入、批次預檢、資源目錄，並可將匯入或專案打包成資源，再套用至有編輯權的目標專案。[resource_library.py:router] [resource_library.py:save_user_source] [resource_library.py:analyze_workspace_batch] [resource_library.py:save_workspace_batch] [resource_library.py:save_project_resource] [resource_library.py:apply_resource] |

## Invariants

- Cookie 路由的專案權限由路徑、查詢參數、JSON 或來源記錄取得專案後檢查。一般圖譜讀取和 AI 查詢允許檢視者，圖譜欄位寫回要求編輯權，主要稽核端點要求管理權。協作、通知及資源庫有各自的身分與範圍檢查。[auth.py:auth_scope_middleware] [teams.py:_project] [notifications.py:_context] [resource_library.py:_can_project]
- 外部專案 API Key 綁定專案、持有人、期限和 scope。外部 AI 查詢要求 `query:ai`，建置、收據與關係補建要求 `ingestion:write`。驗證時檢查持有人與即時權限，每把 Key 每分鐘上限 30 次。[auth.py:authenticate_project_api_key] [query.py:external_ai_query] [builder.py:external_auto_build] [builder.py:get_external_auto_build_attempt] [builder.py:backfill_published_relations]
- Auto-build 回傳 `ai_unavailable`、`changes_required`、`review_required`、`published` 或（`on_table_error: skip` 時整批略過的）`skipped` 等業務狀態。`header_policy: repair` 自動修正上傳檔的空白／重複欄名，`on_table_error: skip` 將失敗的表列入 `skipped_tables` 並發布其餘的表；回應附 `timings`。[builder.py:_store_auto_build_upload] [upload_header_repair.py:repair_upload_headers]呼叫端要檢查業務狀態。提供 `Idempotency-Key` 時，重送相同內容可以讀取保存的收據，內容不同會衝突。提交時重新比對 Mapping、版本和對齊狀態。[builder.py:_external_auto_build] [builder.py:external_auto_build]
- 專案表格上傳採原始本文與 `X-Filename`，一般單檔上限 20 MiB。圖譜 Entity 分頁採 `limit` 1–50 與 `offset` 0–50,000。圖譜修改要求 `changes` 與 `expected` 的欄位集合一致。[builder.py:upload_project_import] [query.py:get_projection_entity] [query.py:update_projection_record]
- 文件發布限已有審閱且至少核准一筆的執行。同一流程之後的發布需沿用首次發布的 Entity、欄位與對齊設定。自動化啟用前驗證流程並要求可自動觸發的節點。[pipelines.py:publish_run] [automation_flows.py:set_flow_enabled]

## Side Effects

- Builder 會寫專案來源、憑證、Mapping YAML、原始上傳、整理資料集、版本及工作紀錄。成功發布後嘗試暖起概念圖快取，使用 FastAPI BackgroundTasks 更新 schema 與詞彙索引。[builder.py:save_source] [builder.py:_store_auto_build_upload] [builder.py:_create_prepared_source] [builder.py:_save_build_version] [builder.py:_finish_published_build]
- Query 會讀來源與模型，寫入 AI 查詢稽核；圖譜修改會寫回允許更新的來源，並嘗試保存編輯稽核。讀取 Mapping 時，兩個路由模組都可能將舊 Relation Rule 搬進 YAML 並清理 SQLite 舊紀錄。[query.py:audit_query] [query.py:update_projection_record] [query.py:get_mapper] [builder.py:get_mapper]
- 文件抽取透過模型處理輸入文件內容，保存待審紀錄；發布把核准列寫入專屬 SQLite，登錄來源並建立 Entity Mapping。資源庫可複製表格原檔及建立目標專案來源。[pipelines.py:_run_extract] [pipelines.py:publish_run] [resource_library.py:apply_resource]
- 邀請功能可透過 SMTP 寄信。自動化可呼叫 Google OAuth、外部連線及資料來源，並保存執行、核准與通知。[teams.py:_send_invitations] [automation_flows.py:google_oauth_callback] [automation_flows.py:run_flow] [automation_flows.py:receive_webhook]

## 結構與風險

| 優先級 | 目前行為與影響 |
| --- | --- |
| 高 | **草稿與生效模型共用 YAML。** Mapping 儲存及版本還原寫入 Query 直接載入的檔案。草稿尚未通過驗證、使用者取消發布或版本還原後，圖譜與 AI 查詢就可能看到新定義。[批次儲存](./builder.py#L2482)／[還原](./builder.py#L840)／[查詢載入](./query.py#L51) |
| 高 | **文件發布跨三個持久化邊界。** 先提交 `document_records` 新列，才登錄來源、寫 Mapping、把執行標成 `published`。後段若失敗，前段列仍保留，同一 run 仍可能可重試並重複追加。獨立流程也不建立 Builder 的 Mapping 版本。[文件發布](./pipelines.py#L337)／[Builder 版本保存](./builder.py#L2717) |
| 中 | **資源套用有部分寫入。** 逐一建立上傳及來源後才回報 `sources_required` 或 `mapping_conflicts`。使用者取消或發生後段失敗時，專案可能多出未綁定 Mapping 的來源。[資源套用](./resource_library.py#L593) |
| 中 | **Auto-build 的未完成收據缺乏接手路徑。** 若程序在認領之後、保存結果之前中止，查詢與同鍵重送都會繼續回報處理中。程式例外路徑會另存失敗結果，程序終止仍可能留下未完成紀錄。[認領及重送](./builder.py#L1434)／[收據](./builder.py#L1485)／[SQLite 認領](../repositories/platform_state.py#L1068) |
| 中 | **Webhook 把同步外部工作留在 async handler。** 讀完 request stream 後直接同步執行流程，耗時 adapter 或外部呼叫會占住該事件迴圈。專案檔案上傳已將解析卸載到 worker thread，可對照目前兩種邊界。[Webhook](./automation_flows.py#L287)／[流程執行](./automation_flows.py#L324)／[專案上傳](./builder.py#L2192) |
| 中 | **Builder 集中管理多種流程。** 近 2,900 行的路由模組同時擁有 API schema、檔案管理、來源設定、預檢、關係推論及發布協調。Builder 與 Query 各自實作同一份讀取時遷移，讀寫責任與一致性檢查分散。[Builder](./builder.py#L1)／[遷移載入](./builder.py#L246)／[Query 載入](./query.py#L51) |

## HTTP 路由索引

下表列出 FastAPI 實際掛載的路徑。Cookie、專案角色與外部 scope 規則見上方契約。

### main.py

| 方法與路徑 | 實作 |
| --- | --- |
| `GET /health` | [`health`](../main.py#L102) |

### auth.py

| 方法與路徑 | 實作 |
| --- | --- |
| `GET /auth/me` | [`me`](./auth.py#L116) |
| `POST /auth/register` | [`register`](./auth.py#L124) |
| `POST /auth/login` | [`login`](./auth.py#L146) |
| `POST /auth/logout` | [`logout`](./auth.py#L154) |
| `GET /auth/admin/users` | [`users`](./auth.py#L164) |
| `PATCH /auth/admin/users/{user_id}` | [`update_user`](./auth.py#L172) |
| `POST /auth/admin/projects/{project_id}/members` | [`assign_project_member`](./auth.py#L191) |
| `PUT /auth/admin/users/{user_id}/password` | [`reset_password`](./auth.py#L205) |
| `POST /auth/projects/{project_id}/api-keys` | [`create_project_api_key`](./auth.py#L226) |
| `GET /auth/projects/{project_id}/api-keys` | [`list_project_api_keys`](./auth.py#L247) |
| `DELETE /auth/projects/{project_id}/api-keys/{key_id}` | [`revoke_project_api_key`](./auth.py#L253) |

### automation_flows.py

| 方法與路徑 | 實作 |
| --- | --- |
| `GET /builder/projects/{project_id}/automation-flows` | [`list_flows`](./automation_flows.py#L203) |
| `POST /builder/projects/{project_id}/automation-flows` | [`save_flow`](./automation_flows.py#L209) |
| `POST /builder/projects/{project_id}/automation-flows/validate` | [`validate_flow`](./automation_flows.py#L223) |
| `POST /builder/projects/{project_id}/automation-flows/{flow_id}/run` | [`run_flow`](./automation_flows.py#L230) |
| `POST /builder/projects/{project_id}/automation-flows/{flow_id}/enabled` | [`set_flow_enabled`](./automation_flows.py#L253) |
| `POST /builder/projects/{project_id}/automation-flows/{flow_id}/webhook-token` | [`create_webhook_token`](./automation_flows.py#L273) |
| `POST /automation/webhooks/{flow_id}` | [`receive_webhook`](./automation_flows.py#L287) |
| `GET /builder/projects/{project_id}/automation-flows/{flow_id}/runs` | [`flow_runs`](./automation_flows.py#L333) |
| `GET /builder/projects/{project_id}/automation-flows/notifications` | [`flow_notifications`](./automation_flows.py#L341) |
| `POST /builder/projects/{project_id}/automation-flows/notifications/{notification_id}/read` | [`mark_notification_read`](./automation_flows.py#L353) |
| `GET /builder/projects/{project_id}/automation-flows/approvals` | [`list_approvals`](./automation_flows.py#L368) |
| `POST /builder/projects/{project_id}/automation-flows/approvals/{approval_id}/decision` | [`decide_approval`](./automation_flows.py#L374) |
| `GET /builder/projects/{project_id}/automation-flows/google/connection` | [`google_connection_status`](./automation_flows.py#L406) |
| `POST /builder/projects/{project_id}/automation-flows/google/authorize` | [`google_authorize`](./automation_flows.py#L415) |
| `GET /integrations/google/callback` | [`google_oauth_callback`](./automation_flows.py#L427) |
| `DELETE /builder/projects/{project_id}/automation-flows/google/connection` | [`google_disconnect`](./automation_flows.py#L451) |

### builder.py

| 方法與路徑 | 實作 |
| --- | --- |
| `GET /builder/health` | [`builder_health`](./builder.py#L461) |
| `POST /builder/source/schema` | [`get_source_schema`](./builder.py#L473) |
| `POST /builder/source/http-json/openapi-preview` | [`preview_http_json_openapi`](./builder.py#L508) |
| `GET /builder/projects` | [`list_projects`](./builder.py#L521) |
| `POST /builder/projects` | [`create_project`](./builder.py#L537) |
| `DELETE /builder/projects/{project_id}` | [`delete_project`](./builder.py#L548) |
| `GET /builder/templates` | [`mapping_templates`](./builder.py#L584) |
| `GET /builder/projects/{project_id}/context` | [`project_context`](./builder.py#L614) |
| `GET /builder/projects/{project_id}/overview` | [`project_overview`](./builder.py#L632) |
| `GET /builder/projects/{project_id}/mapping-versions` | [`mapping_versions`](./builder.py#L652) |
| `GET /builder/projects/{project_id}/mapping-versions/{version}` | [`mapping_version`](./builder.py#L658) |
| `POST /builder/projects/{project_id}/validate-mappings` | [`validate_mappings`](./builder.py#L701) |
| `POST /builder/projects/{project_id}/build-preview` | [`build_preview`](./builder.py#L827) |
| `POST /builder/projects/{project_id}/mapping-versions/{version}/restore` | [`restore_mapping_version`](./builder.py#L840) |
| `GET /builder/sources` | [`list_sources`](./builder.py#L856) |
| `GET /builder/projects/{project_id}/source-usage` | [`source_usage`](./builder.py#L875) |
| `POST /builder/sources` | [`save_source`](./builder.py#L885) |
| `PUT /builder/sources/{source_id}` | [`update_source`](./builder.py#L1038) |
| `POST /builder/sources/{source_id}/schema` | [`inspect_saved_source`](./builder.py#L1050) |
| `POST /builder/projects/{project_id}/data-preflight` | [`data_import_preflight`](./builder.py#L1143) |
| `POST /builder/projects/{project_id}/data-preflight/batch` | [`data_import_batch_preflight`](./builder.py#L1171) |
| `POST /api/v1/projects/{project_id}/auto-build` | [`external_auto_build`](./builder.py#L1429) |
| `GET /api/v1/projects/{project_id}/auto-build/attempts/{attempt_id}` | [`get_external_auto_build_attempt`](./builder.py#L1485) |
| `POST /api/v1/projects/{project_id}/auto-build/relations` | [`backfill_published_relations`](./builder.py#L1912) |
| `POST /builder/projects/{project_id}/data-preflight/preview` | [`data_import_preview`](./builder.py#L2028) |
| `POST /builder/projects/{project_id}/data-preflight/confirm` | [`confirm_source_preflight`](./builder.py#L2054) |
| `POST /builder/projects/{project_id}/data-preflight/key-check` | [`full_source_primary_key_check`](./builder.py#L2156) |
| `POST /builder/projects/{project_id}/imports` | [`upload_project_import`](./builder.py#L2192) |
| `GET /builder/projects/{project_id}/imports` | [`list_project_imports`](./builder.py#L2214) |
| `DELETE /builder/projects/{project_id}/imports/{upload_id}` | [`delete_project_import`](./builder.py#L2230) |
| `POST /builder/projects/{project_id}/imports/{upload_id}/preflight` | [`uploaded_data_preflight`](./builder.py#L2254) |
| `POST /builder/projects/{project_id}/imports/{upload_id}/preview` | [`uploaded_data_preview`](./builder.py#L2272) |
| `POST /builder/projects/{project_id}/imports/{upload_id}/key-check` | [`full_uploaded_primary_key_check`](./builder.py#L2291) |
| `POST /builder/projects/{project_id}/imports/{upload_id}/register` | [`register_uploaded_source`](./builder.py#L2303) |
| `DELETE /builder/sources/{source_id}` | [`delete_source`](./builder.py#L2336) |
| `POST /builder/sources/{source_id}/active` | [`set_source_active`](./builder.py#L2358) |
| `GET /builder/mappings` | [`get_mappings`](./builder.py#L2365) |
| `GET /builder/projects/{project_id}/mapping-options` | [`mapping_options`](./builder.py#L2415) |
| `POST /builder/projects/{project_id}/schema-description` | [`generate_schema_description`](./builder.py#L2425) |
| `PUT /builder/mappings` | [`replace_mappings`](./builder.py#L2482) |
| `GET /builder/entity-alignments` | [`list_entity_alignments`](./builder.py#L2516) |
| `GET /builder/entity-alignments/audit-events` | [`list_entity_alignment_audit_events`](./builder.py#L2523) |
| `POST /builder/entity-alignments/preview` | [`preview_entity_alignment_endpoint`](./builder.py#L2552) |
| `POST /builder/entity-alignments` | [`save_entity_alignment`](./builder.py#L2557) |
| `DELETE /builder/entity-alignments/{alignment_id}` | [`delete_entity_alignment`](./builder.py#L2571) |
| `GET /builder/preview` | [`preview_graph`](./builder.py#L2582) |
| `POST /builder/build` | [`start_build`](./builder.py#L2659) |
| `GET /builder/build/{job_id}` | [`get_build_status`](./builder.py#L2776) |
| `GET /builder/mapping/{entity}` | [`get_mapping`](./builder.py#L2793) |
| `POST /builder/mapping` | [`save_mapping`](./builder.py#L2811) |
| `DELETE /builder/mapping/{entity}` | [`delete_mapping`](./builder.py#L2840) |

### notifications.py

| 方法與路徑 | 實作 |
| --- | --- |
| `GET /notifications` | [`list_notifications`](./notifications.py#L26) |
| `POST /notifications/{notification_id}/read` | [`mark_notification_read`](./notifications.py#L42) |
| `POST /notifications/read-all` | [`mark_all_notifications_read`](./notifications.py#L54) |

### pipelines.py

| 方法與路徑 | 實作 |
| --- | --- |
| `GET /builder/projects/{project_id}/pipelines` | [`list_pipelines`](./pipelines.py#L259) |
| `POST /builder/projects/{project_id}/pipelines` | [`save_pipeline`](./pipelines.py#L265) |
| `GET /builder/projects/{project_id}/pipelines/{pipeline_id}/runs` | [`list_runs`](./pipelines.py#L276) |
| `GET /builder/projects/{project_id}/pipelines/{pipeline_id}/runs/{run_id}` | [`get_run`](./pipelines.py#L283) |
| `POST /builder/projects/{project_id}/pipelines/{pipeline_id}/run` | [`run_pipeline`](./pipelines.py#L292) |
| `POST /builder/projects/{project_id}/pipelines/{pipeline_id}/runs/{run_id}/review` | [`review_run`](./pipelines.py#L312) |
| `POST /builder/projects/{project_id}/pipelines/{pipeline_id}/runs/{run_id}/publish` | [`publish_run`](./pipelines.py#L337) |

### query.py

| 方法與路徑 | 實作 |
| --- | --- |
| `POST /query/ask` | [`ask`](./query.py#L211) |
| `POST /query/ask/stream` | [`ask_stream`](./query.py#L221) |
| `POST /api/v1/projects/{project_id}/query` | [`external_ai_query`](./query.py#L244) |
| `GET /query/audit-events` | [`query_audit_events`](./query.py#L254) |
| `GET /query/graph` | [`get_graph`](./query.py#L265) |
| `GET /query/graph/vocabulary` | [`get_project_vocabulary`](./query.py#L274) |
| `GET /query/graph/concepts/{entity}/mapping` | [`get_graph_concept_mapping`](./query.py#L286) |
| `GET /query/graph/projection` | [`get_graph_projection`](./query.py#L325) |
| `GET /query/graph/projection/records` | [`get_projection_records`](./query.py#L336) |
| `GET /query/graph/projection/search` | [`search_projection_nodes`](./query.py#L346) |
| `PATCH /query/graph/projection/records/{entity}` | [`update_projection_record`](./query.py#L356) |
| `GET /query/graph/projection/entity` | [`get_projection_entity`](./query.py#L376) |
| `GET /query/graph/projection/neighbors` | [`get_projection_neighbors`](./query.py#L418) |

### resource_library.py

| 方法與路徑 | 實作 |
| --- | --- |
| `GET /resource-library/sources` | [`list_user_sources`](./resource_library.py#L113) |
| `POST /resource-library/sources` | [`save_user_source`](./resource_library.py#L119) |
| `POST /resource-library/sources/{source_id}/schema` | [`inspect_user_source`](./resource_library.py#L199) |
| `DELETE /resource-library/sources/{source_id}` | [`delete_user_source`](./resource_library.py#L212) |
| `POST /resource-library/imports` | [`upload_workspace_import`](./resource_library.py#L220) |
| `GET /resource-library/imports` | [`list_workspace_imports`](./resource_library.py#L260) |
| `DELETE /resource-library/imports/{upload_id}` | [`delete_workspace_import`](./resource_library.py#L275) |
| `POST /resource-library/data-preflight/batch` | [`analyze_workspace_batch`](./resource_library.py#L283) |
| `POST /resource-library/from-import-batch` | [`save_workspace_batch`](./resource_library.py#L356) |
| `GET /resource-library` | [`list_resources`](./resource_library.py#L478) |
| `GET /resource-library/catalog` | [`list_resource_catalog`](./resource_library.py#L486) |
| `POST /resource-library/from-project` | [`save_project_resource`](./resource_library.py#L503) |
| `DELETE /resource-library/{resource_id}` | [`delete_resource`](./resource_library.py#L582) |
| `POST /resource-library/{resource_id}/apply/{project_id}` | [`apply_resource`](./resource_library.py#L593) |

### teams.py

| 方法與路徑 | 實作 |
| --- | --- |
| `GET /teams` | [`list_teams`](./teams.py#L181) |
| `POST /teams` | [`create_team`](./teams.py#L187) |
| `GET /teams/{team_id}` | [`get_team`](./teams.py#L194) |
| `PATCH /teams/{team_id}` | [`update_team`](./teams.py#L201) |
| `DELETE /teams/{team_id}` | [`delete_team`](./teams.py#L209) |
| `DELETE /teams/{team_id}/members/{member_user_id}` | [`remove_team_member`](./teams.py#L219) |
| `PATCH /teams/{team_id}/members/{member_user_id}` | [`update_team_member_role`](./teams.py#L232) |
| `POST /teams/{team_id}/invitations` | [`invite_team_members`](./teams.py#L243) |
| `DELETE /teams/{team_id}/invitations/{invitation_id}` | [`revoke_invitation`](./teams.py#L286) |
| `GET /teams/invitations/preview` | [`preview_invitation`](./teams.py#L295) |
| `POST /teams/invitations/accept` | [`accept_invitation`](./teams.py#L310) |
| `GET /collaboration/projects/{project_id}/shares` | [`list_project_shares`](./teams.py#L324) |
| `POST /collaboration/projects/{project_id}/teams` | [`share_project_team`](./teams.py#L331) |
| `DELETE /collaboration/projects/{project_id}/teams/{team_id}` | [`unshare_project_team`](./teams.py#L343) |
| `PATCH /collaboration/projects/{project_id}/teams/{team_id}` | [`update_project_team_role`](./teams.py#L352) |
| `POST /collaboration/projects/{project_id}/users` | [`share_project_user`](./teams.py#L363) |
| `PATCH /collaboration/projects/{project_id}/users/{member_user_id}` | [`update_project_user_role`](./teams.py#L378) |
| `DELETE /collaboration/projects/{project_id}/users/{member_user_id}` | [`unshare_project_user`](./teams.py#L387) |

## Verification

從 `backend/` 執行 `PYTHONPATH=. python -m unittest discover -s tests -v`。相關涵蓋專案隔離、工作區、外部 Key、批次建置與圖譜投影。路由由 [main.py](../main.py) 註冊。

## 圖譜快速編輯與資料夾

| 端點 | 說明 |
| --- | --- |
| `PATCH /builder/projects/{project_id}/graph/concepts/{entity}/display` | 只修改概念的顯示名稱、說明與欄位顯示名稱，不動 Entity 代號、來源欄位對應與關係。 |
| `GET /builder/projects/{project_id}/graph/concepts/display-audit-events` | 列出快速編輯與資料夾移動的稽核紀錄。 |
| `POST /builder/projects/{project_id}/graph/folders` | 新增圖譜資料夾（一層，可為空）。 |
| `PATCH` / `DELETE /builder/projects/{project_id}/graph/folders/{folder_id}` | 重新命名或刪除資料夾；改名會更新成員 Mapping 裡的名稱，刪除後概念回到原本分組。 |
| `PUT /builder/projects/{project_id}/graph/concepts/{entity}/folder` | 把概念放進資料夾，`folder_id: null` 則移出。 |

資料夾清單存在 `graph_folders`（空資料夾也要能顯示）；概念屬於哪個資料夾寫在該概念 Mapping 的 `metadata.graph_folder`（`{id, label}`），Builder 儲存時未提到就保留。
這些「只影響呈現」的修改都立即生效：草稿原本與最新發布版本一致時，直接改寫最新版本（`amend_latest_mapping_version`），不增加版本號；草稿另有未發布變更時則併入草稿。每次修改寫入 `concept_display_audit_events`。
