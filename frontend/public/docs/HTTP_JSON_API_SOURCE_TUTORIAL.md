# HTTP JSON API 資料來源教學

HTTP JSON API 來源可把支援唯讀 GET 的網路 API 加入專案。每個 API 資源會呈現為一張虛擬資料表，後續沿用一般的資料導入、Mapping、關係設定、圖譜與 AI 查詢流程。

## 建立來源

1. 開啟「資料導入」，選擇專案或通用資源區。
2. 在「新增資料來源」選擇「HTTP JSON API」。
3. 輸入 HTTPS Base URL，例如 `https://api.example.com`。
4. 選擇 API 驗證方式：無驗證、Bearer Token、API Key 標頭或 Basic 帳密。
5. 選擇性匯入 OpenAPI 3.0／3.1 JSON 或 YAML 檔，再選擇 GET 端點；也可以手動建立 API 資源。
6. 為每個資源設定資料表名稱、API 路徑、JSON 資料列路徑與分頁方式，按「測試連線並載入資料表」。

憑證只會加密保存在系統資料庫，不會放入 Mapping YAML 或 API 回應。若不需憑證，選擇「無驗證」。

## API 資源設定

一個來源可包含多個資源，每個資源成為一張資料表。`records_path` 是由 JSON 根節點開始、以點號分隔的路徑；若 API 根節點本身就是陣列，留白即可。

回應範例：

```json
{
  "data": {
    "items": [
      {"asset_code": "ASSET-001", "name": "光達感測器"},
      {"asset_code": "ASSET-002", "name": "熱像儀"}
    ]
  }
}
```

此例的資料列路徑填 `data.items`。巢狀物件會展平成點號欄位名稱，例如 `owner.email`；陣列欄位會以 JSON 文字保留。

### Offset 分頁範例

若端點接受 `offset` 和 `limit`，設定：

- 分頁方式：Offset
- 每頁筆數：100
- 最多頁數：20
- 欄位對應查詢參數：`{"asset_code": "asset_code"}`

系統會用 `asset_code` 查詢 Mapping 欄位，並把相等條件轉成 API 查詢參數；其他條件由系統在已讀取的有限資料列中比對。

Page 分頁預設以 `page`、`page_size` 傳參數；Cursor 分頁預設以 `cursor` 傳參數，並讀取回應中的 `next_cursor`。若 API 使用不同名稱，可在「進階分頁參數」JSON 覆寫，例如：

```json
{
  "offset_param": "start",
  "limit_param": "count",
  "page_param": "page_number",
  "page_size_param": "per_page",
  "cursor_param": "continuation",
  "cursor_path": "paging.next_cursor"
}
```

進階設定會套用到本次來源中的所有 API 資源。

固定查詢參數與欄位對應參數都是 JSON 物件，例如：

```json
{
  "status": "active",
  "tenant": "lab-a"
}
```

不要將 Token、密碼、API Key 或存取憑證放在查詢參數；請使用加密的驗證設定。

## OpenAPI 匯入

上傳 OpenAPI 3.0 或 3.1 JSON／YAML 規格後，系統列出可選的 GET 端點。規格在本機解析，不會下載規格中的外部 `$ref`。選取端點後仍需確認 Base URL、JSON 資料列路徑、分頁與欄位查詢參數，再進行連線檢查。

必填 Path Parameter 的操作不會列入快速匯入清單；請先使用固定路徑，或另行調整資源路徑設計。

## 安全與讀取限制

- 僅允許 HTTPS GET，TLS 憑證驗證保持啟用，且不跟隨轉址。
- 僅連線公開網路主機；本機、私有網路與雲端 metadata 位址會遭拒絕。
- 單次 API 回應最多 5 MiB、單次操作最多 25 MiB／50,000 列；每頁最多 500 列、最多 100 頁。
- 連線逾時 4 秒、讀取閒置逾時 20 秒、單次 Adapter 操作最長 120 秒；429 與暫時性服務錯誤會提供可重試診斷。
- 系統先解析並檢查所有 IP，再固定連線到已檢查的公開 IP，同時用原主機名驗證 TLS 憑證；不跟隨轉址。
- 生產環境仍應以主機防火牆或容器網路出口規則限制後端可連線的目的地，作為額外防護。

API 本身的速率限制仍由 API 服務管理；需要穩定大量查詢時，建議選擇有分頁、伺服器端過濾與明確配額的端點。
