# 後端持久化介面

## 概覽

`PlatformStateRepository` 將平台中繼資料儲存在平台資料庫：`SOGAVKG_DATABASE_URL` 指定的 PostgreSQL，未設定時為專用 SQLite 檔案。建構時接受檔案路徑或資料庫 URL，並先執行 Alembic 升級（`backend/migrations/`）。資料來源 Adapter 負責讀取專案來源資料。 [platform_state.py:PlatformStateRepository] [../core/config.py:PLATFORM_STATE_DATABASE_URL] [../core/database.py:PlatformDatabase] [../adapters/source_adapter.py:SourceAdapter]

## 介面

| 介面 | 職責 |
| --- | --- |
| `AssetRepository` | 宣告 `get_all()`、`get_by_code()` 與 `search()` 的抽象方法。 [base.py:AssetRepository] |
| 帳號與存取 | `PlatformStateRepository` 提供帳號和工作階段、專案存取、團隊及邀請、團隊共享與專案 API 金鑰操作。 [platform_state.py:PlatformStateRepository.create_user] [platform_state.py:PlatformStateRepository.create_session] [platform_state.py:PlatformStateRepository.project_role] [platform_state.py:PlatformStateRepository.list_user_projects] [platform_state.py:PlatformStateRepository.share_project_with_team] [platform_state.py:PlatformStateRepository.create_team] [platform_state.py:PlatformStateRepository.accept_team_invitation] [platform_state.py:PlatformStateRepository.create_api_key] [platform_state.py:PlatformStateRepository.consume_api_key_request] |
| 資料來源與建置 | 提供專案來源和個人來源設定、憑證、分頁、圖譜摘要、匯入工作及 auto-build 嘗試記錄。 [platform_state.py:PlatformStateRepository.save_source] [platform_state.py:PlatformStateRepository.list_source_page] [platform_state.py:PlatformStateRepository.list_graph_sources] [platform_state.py:PlatformStateRepository.save_source_credential] [platform_state.py:PlatformStateRepository.save_user_source] [platform_state.py:PlatformStateRepository.save_user_source_credential] [platform_state.py:PlatformStateRepository.create_job] [platform_state.py:PlatformStateRepository.claim_auto_build_attempt] [platform_state.py:PlatformStateRepository.finish_auto_build_attempt] |
| 語意模型與索引 | `create_mapping_version()`、`get_mapping_version()`、`latest_mapping_version()`、`list_mapping_versions()`、`mapping_version_fingerprint()` 管理 Mapping 版本。另提供 Relation Rule、Entity Alignment、Schema 向量、專案詞彙和稽核寫入。 [platform_state.py:PlatformStateRepository.create_mapping_version] [platform_state.py:PlatformStateRepository.get_mapping_version] [platform_state.py:PlatformStateRepository.latest_mapping_version] [platform_state.py:PlatformStateRepository.list_mapping_versions] [platform_state.py:PlatformStateRepository.mapping_version_fingerprint] [platform_state.py:PlatformStateRepository.save_relation_rule] [platform_state.py:PlatformStateRepository.save_entity_alignment] [platform_state.py:PlatformStateRepository.upsert_schema_vector] [platform_state.py:PlatformStateRepository.replace_project_vocabulary_entity] [platform_state.py:PlatformStateRepository.record_query_audit_event] [platform_state.py:PlatformStateRepository.record_graph_edit_audit_event] |
| 重用資源及文件流程 | 提供資源套件、文件流程定義與執行紀錄。 [platform_state.py:PlatformStateRepository.save_reusable_resource] [platform_state.py:PlatformStateRepository.list_reusable_resources] [platform_state.py:PlatformStateRepository.save_document_pipeline] [platform_state.py:PlatformStateRepository.create_document_pipeline_run] |
| 自動化與通知 | 提供流程定義、到期排程領取、執行紀錄、資料快照、個人已讀狀態、Google OAuth 狀態和連線、Webhook Token 雜湊與審批紀錄。 [platform_state.py:PlatformStateRepository.save_automation_flow] [platform_state.py:PlatformStateRepository.claim_due_automation_flows] [platform_state.py:PlatformStateRepository.create_automation_flow_run] [platform_state.py:PlatformStateRepository.replace_automation_snapshot] [platform_state.py:PlatformStateRepository.create_notification] [platform_state.py:PlatformStateRepository.mark_notification_read] [platform_state.py:PlatformStateRepository.consume_google_oauth_state] [platform_state.py:PlatformStateRepository.save_google_connection] [platform_state.py:PlatformStateRepository.set_automation_webhook] [platform_state.py:PlatformStateRepository.decide_automation_approval] |

## 不變條件

- 專案權限從擁有者、直接成員與所屬團隊共享取得，取最高角色。舊 `member` 依 `editor` 處理。有效工作階段須歸屬於啟用中的帳號並在期限內。 [platform_state.py:PlatformStateRepository.project_role] [platform_state.py:PlatformStateRepository.get_session_user]
- 平台憑證方法接收上游提供的雜湊或密文。專案來源憑證讀取須符合來源、專案和憑證類型，個人來源憑證讀取須符合來源及擁有者。 [platform_state.py:PlatformStateRepository.create_api_key] [platform_state.py:PlatformStateRepository.get_source_credential] [platform_state.py:PlatformStateRepository.get_user_source_credential] [platform_state.py:PlatformStateRepository.save_google_connection]
- Mapping 版本在同專案內遞增。第 1 版及每隔 32 版保存完整定義，其餘保存差異及必要的次序，讀取時由最近的完整版本還原。發布支援 `expected_version` 並可同一交易寫入成功的 auto-build 回應。 [platform_state.py:MAPPING_CHECKPOINT_INTERVAL] [platform_state.py:PlatformStateRepository._mapping_version_payload] [platform_state.py:PlatformStateRepository._restore_mappings] [platform_state.py:PlatformStateRepository.create_mapping_version]
- 領取到期流程及推進 `next_run_at` 於同一寫入交易完成（SQLite 為 `BEGIN IMMEDIATE`，PostgreSQL 為交易範圍的 advisory lock）。快照以 `project_id`、`flow_id`、`node_id` 為範圍，首次只建立基準。通知的個人已讀狀態以通知與使用者為索引。 [platform_state.py:PlatformStateRepository.claim_due_automation_flows] [platform_state.py:PlatformStateRepository.replace_automation_snapshot] [platform_state.py:PlatformStateRepository.mark_notification_read]

## 副作用

- 建立 Repository 會建立資料庫的父目錄、建表、補齊既有資料庫欄位並將舊自動化通知同步到共用通知表。 [platform_state.py:PlatformStateRepository.__init__] [platform_state.py:PlatformStateRepository._initialize] [platform_state.py:PlatformStateRepository._sync_legacy_automation_notifications]
- 停用帳號或重設密碼會撤除該帳號的工作階段。刪除專案時會清理專案中繼資料、專案限定的重用資源和相關讀取狀態，並解除其他重用資源的來源專案參照。 [platform_state.py:PlatformStateRepository.update_user] [platform_state.py:PlatformStateRepository.reset_user_password] [platform_state.py:PlatformStateRepository.delete_project]
- 替換單一 Entity 的專案詞彙在同一交易刪除舊詞彙並新增新詞彙。建立、更新或刪除概念對應也會寫入稽核事件。 [platform_state.py:PlatformStateRepository.replace_project_vocabulary_entity] [platform_state.py:PlatformStateRepository.replace_entity_alignments] [platform_state.py:PlatformStateRepository.save_entity_alignment] [platform_state.py:PlatformStateRepository.delete_entity_alignment]

## 驗證

- 從 `backend/` 執行 `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_platform_state.py' -v`。
