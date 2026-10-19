# 製造業供應鏈示範資料

這組示範資料模擬 ERP 與 MES 分開存放的供應鏈資訊：SQLite 的 ERP 包含物料、庫存、BOM、產品與客戶訂單；PostgreSQL 的 MES 包含供應商、供應物料與工單。

建立 SQLite 資料庫：

```sh
sqlite3 erp_demo.db < backend/data/manufacturing_demo/erp.sqlite.sql
```

將 `mes.postgresql.sql` 載入 PostgreSQL 的 `vkg_demo` 資料庫：

```sh
docker exec -i sogavkg-postgres psql -U vkg_app -d vkg_demo < backend/data/manufacturing_demo/mes.postgresql.sql
```

建立兩個來源設定時，SQLite 路徑填入 `erp_demo.db` 的絕對路徑；PostgreSQL 使用 Docker 對外連接埠與既有帳號。SQL 使用 `ft_demo_` 前綴的獨立資料表，重複執行會略過既有範例列，不會清除其他資料表。

接著在同一個專案中新增兩個資料來源，並分別透過現有「資料模型」精靈讀取 Schema。精靈的「選擇要使用的資料」步驟可套用「製造業供應鏈」語意範本，再依實際資料表選擇概念、檢查欄位並調整關係。跨來源關係仍須經資料品質預覽後發布；範本只提供建議，不會修改資料庫或直接發布關係。

可用 AI 檢索詢問例如：`SUP-A 供應哪些物料？` 或 `哪些未完成工單使用 MAT-CTRL-01？`。查詢需以已發布 Mapping 和 Relation Rules 為準。這份資料集沒有工單與供應商的實際分配欄位，因此不能據此判定某張工單必然受特定供應商停供影響；它也不包含專用的庫存風險計算頁面或固定分析 API。
