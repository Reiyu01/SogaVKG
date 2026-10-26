# 舊程式封存

本目錄集中保存已停用程式及重構前快照；保留原目錄結構，程式以 `.txt` 結尾，不會被應用程式載入或納入測試探索。這是歷史參考，不是可直接啟用的相容套件；還原須連同相依一起處理。

| 路徑 | 原用途與替代方式 |
| --- | --- |
| `backend/app/api/query.py.txt` | 舊 Neo4j 匯入、資料圖譜、統計及停用節點 API 的原始快照。正式入口改用 Builder 發布與 `/query/graph/projection*`。 |
| `backend/app/services/nl_query_graph.py.txt` | 舊單步工具、一次性靜態規劃、LangGraph 節點及 `run_legacy`。正式版本只保留自適應逐步查詢與一般聊天。 |
| `backend/app/services/semantic_query_planner.py.txt` | 含 `execute_static` 的版本。正式版本保留自適應執行與歷史步驟驗證。 |
| `backend/app/services/ingestion_job.py.txt` | 舊背景匯入 runner。正式版本仍保留 Builder 使用的工作狀態與紀錄。 |
| `backend/app/services/query_service.py.txt`、`backend/app/semantic/cypher_query_builder.py.txt` | SemanticQuery → Cypher → Neo4j 執行流程。 |
| `backend/app/semantic/ingestion_pipeline.py.txt`、`backend/scripts/ingest_to_neo4j.py.txt` | 將來源資料實體匯入 Neo4j，現改為來源資料即時投影。 |
| `backend/app/adapters/` | 舊 DatabaseAdapter、Neo4j adapter、未實作 PostgreSQL adapter、SQLite 舊碼及工廠。正式使用 `source_adapter.py` 與各來源 SourceAdapter。 |
| `backend/app/semantic/query_builder.txt` | 舊 SQL 查詢組裝器。 |
| `backend/app/repositories/asset_repository_nouse.md.txt` | 已停用的資產 repository 草稿。 |
| `backend/tests/`、`backend/scripts/test_*.txt`、`backend/scripts/demo情境範本.md.txt` | 舊 Cypher／匯入測試及直接查詢示範。正式測試改驗證逐步執行與跨來源 handoff。 |
| `frontend/src/SemanticGraph.jsx.txt`、`frontend/src/pages/` | 已無路由引用的舊概念圖元件、GraphPage 包裝及 Neo4j 匯入頁。現用 ProjectGraphPage 與來源投影。 |
| `frontend/src/ProjectedGraph.jsx.txt` | 舊版一次載入節點的來源投影圖譜元件。現行專案使用 `LazyProjectedGraph.jsx`，提供按需展開、實例搜尋與保存展開狀態；舊元件沒有路由引用。對應投影 API 暫時保留以維持 API 相容。 |
| `TODO.md.txt` | 整理前路線圖，包含已撤回的靜態／混合規劃及每專案 Neo4j 部署方向。 |

已移除的路由：`POST /query/`、`POST /query/plan/static`、`POST /query/graph/deactivate`、`GET /query/graph/stats`、`GET /query/graph/data`、`POST /query/ingest`、`GET /query/ingest/{job_id}`。

共用的 Mapping、SourceAdapter、SemanticQueryService、關聯規則、投影、工作紀錄仍保留。沒有刪除來源資料、Mapping 或專案資料庫。正式依賴不再要求 Neo4j 與 LangGraph。
