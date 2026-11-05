# AI 查詢如何尋找資料類型

## 查詢方式

AI 查詢會先依問題尋找相關的資料類型 Schema，再決定要查詢哪些來源資料。Schema 包含資料類型名稱、語意描述、欄位與 Mapping 關係，不包含資料列。

例如問「高階光達感測器有哪些維護工單？」時，AI 會先找到 `Assets` 與 `MaintenanceTickets` 的欄位及關係，接著查資產名稱取得資產代碼，再用代碼查維護工單。若一開始提供的 Schema 不足，AI 可以再搜尋其他資料類型。

## 撰寫語意描述

建立 Mapping 時，在「資料類型語意描述」說明這個資料類型代表什麼、記錄哪些內容，以及與專案內其他類型的差異。也可以按「由 AI 生成」取得草稿，再檢查和修改。

例如：

```text
記錄實驗室設備的故障、校正與維修工作，包含工單狀態、優先級、負責團隊和處理說明。可透過資產代碼關聯到資產資料。
```

描述應提供領域語意，不需要把所有欄位逐一重複。欄位名稱、顯示名稱及已設定關係會一併納入 Schema 導航。

## Embedding 設定

系統管理者可在後端環境設定 OpenAI 相容的 Embedding 服務：

```dotenv
MY_EMBEDDING_BASE_URL=https://embedding.example/v1
MY_EMBEDDING_MODEL=your-embedding-model
MY_EMBEDDING_API_KEY=your-embedding-key
```

發布 Mapping 後，系統以每個資料類型的 Schema 建立向量索引，儲存在平台自己的資料庫。索引不儲存來源資料列或資料來源憑證。設定 Embedding 後，Mapping Schema 文字會送到所設定的 Embedding endpoint；請使用經核准的服務。

未設定 Embedding 或服務暫時無法使用時，查詢會改用資料類型名稱、欄位與描述進行詞彙比對，仍可繼續查詢。

