# 自訂 HTTP JSON API 來源教學

本教學說明如何把只提供 HTTP GET 與 JSON 回應的外部 API 接到 SogaVKG，並走完資料表檢視、Mapping、圖譜與 AI 查詢。API 來源是唯讀的；平台不會呼叫外部 API 的新增、修改或刪除端點。

## 完成後會看到什麼

以 JSONPlaceholder 的 `/posts` 為例，完成設定後：

1. 「資料導入」的連線檢查會把 `posts` 列為一張虛擬資料表，並從回應樣本辨識欄位。
2. Mapping 可將 `id` 設為主鍵、`title` 設為節點顯示欄位，其他欄位成為實例屬性。
3. 圖譜顯示 `posts` 概念節點；展開後載入第一批最多 50 筆實例。
4. 概念節點右鍵選單中的 API 讀取設定會顯示端點、每批筆數及 ID 直查能力。選「載入下一批」會向來源 API 取下一批，並以新批次替換該資料類型目前顯示的實例。
5. AI 可依 Mapping 的 `id` 欄位搜尋；若 API 有 `/posts/{id}` 單筆端點，系統會直接呼叫它，不必先把整個列表抓回來。

圖譜中的「載入下一批」需要來源 API 有可用的 offset/page/cursor 分頁方式。若外部 API 只回傳固定的前 N 筆，又沒有分頁參數或下一頁游標，平台無法知道下一批在哪裡；此時圖譜會如實顯示目前 API 可提供的結果。

## 從資料導入建立 API 來源

1. 開啟左側「資料導入」，選擇要使用的專案。
2. 在「選擇資料來源」選「HTTP JSON API」。
3. 輸入來源名稱與 API 的 HTTPS Base URL。Base URL 只填主機根路徑，例如 `https://jsonplaceholder.typicode.com`，不要把 Token、密碼或查詢參數寫進 URL。
4. 選擇驗證方式：無驗證、Bearer Token、API Key 標頭或 Basic 帳密。需要驗證時在憑證欄位輸入資料；憑證由平台加密保存，不會放進 Mapping YAML 或交給 LLM。
5. 加入一個或多個 API 資源。每個資源會成為一張虛擬資料表。
6. 按「測試連線並載入資料表」，確認欄位及樣本正確，再繼續 AI 建議與 Mapping。

在專案內的「建置資料」也可建立相同類型來源；後續 Mapping、關係設定與發布流程沿用既有步驟。

## API 資源欄位是什麼

| 設定 | 意義 | 例子 |
|---|---|---|
| `name` | 平台顯示的資料表名稱 | `posts` |
| `path` | 集合查詢的相對 API 路徑 | `/posts` |
| `records_path` | JSON 回應中「資料列陣列」的位置；根節點本身是陣列就留空 | `data.items` |
| `pagination` | 平台如何向 API 取分頁 | `{"type":"auto","page_size":50}` |
| `params` | 每次呼叫都會附上的固定查詢參數 | `{"status":"active"}` |
| `filter_params` | 將 Mapping 欄位對應成 API 查詢參數 | `{"asset_code":"code"}` |
| `api_parameters` | API 宣告支援的 Query／Path 參數；供分頁與查詢自動辨識 | `[{"name":"_start","in":"query"}]` |
| `lookup` | 單筆查詢路徑，例如 `/posts/{id}` | `{"path":"/posts/{id}","parameter":"id","column":"id"}` |

### `records_path` 範例

若 API 回應是根陣列：

```json
[
  {"id": 1, "title": "第一篇"},
  {"id": 2, "title": "第二篇"}
]
```

`records_path` 留空。

若 API 回應是包在 `data.items`：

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

`records_path` 填 `data.items`。路徑從 JSON 最外層開始，以點號分隔。物件會展平成 `owner.email` 這類欄名；陣列欄位會以 JSON 文字保留。

## 可直接照做的範例：JSONPlaceholder

### 1. 來源基本設定

```text
來源名稱：JSONPlaceholder 示範 API
來源類型：HTTP JSON API
Base URL：https://jsonplaceholder.typicode.com
驗證方式：無驗證
```

### 2. API 資源設定

在資源 JSON 編輯器輸入以下設定。這是手動指定 Offset 分頁的版本，不需要 `api_parameters` 才能啟用分頁：

```json
[
  {
    "name": "posts",
    "path": "/posts",
    "records_path": "",
    "pagination": {
      "type": "offset",
      "page_size": 50,
      "max_pages": 100,
      "offset_param": "_start",
      "limit_param": "_limit"
    },
    "params": {},
    "filter_params": {
      "id": "id",
      "userId": "userId"
    },
    "api_parameters": []
  }
]
```

### 這份 JSON 的參數

| 參數 | 本例設定 | 意義 |
|---|---|---|
| `name` | `posts` | 在 SogaVKG 裡顯示的虛擬資料表名稱。 |
| `path` | `/posts` | 集合資料的 GET 路徑；與 Base URL 組成 `https://jsonplaceholder.typicode.com/posts`。 |
| `records_path` | 空字串 | 表示回應根節點就是資料列陣列。若回應包在 `data.items`，就填 `data.items`。 |
| `pagination.type` | `offset` | 明確指定起始位置分頁。若為 `none`，系統只呼叫一次，不會取得下一批。 |
| `page_size` | `50` | 每次 API 請求要求的列數；圖譜每批也最多顯示 50 筆。 |
| `max_pages` | `100` | 單次 Adapter 讀取最多走訪的 API 頁數上限，不是圖譜只能按 100 次「下一批」。 |
| `offset_param` | `_start` | API 用來指定從第幾筆開始；第一批是 `_start=0`，下一批是 `_start=50`。 |
| `limit_param` | `_limit` | API 用來指定每次回傳幾筆；本例每次是 `_limit=50`。 |
| `params` | `{}` | 每次請求都附帶的固定查詢參數；有租戶或固定狀態條件時才填。不要把密碼或 Token 放這裡。 |
| `filter_params` | `id` 對 `id`、`userId` 對 `userId` | 左側是 Mapping 的來源欄位，右側是 API 查詢參數。AI 用 `id = 42` 查詢時會呼叫 `/posts?id=42`。 |
| `api_parameters` | `[]` | OpenAPI 匯入時會記錄 API 宣告的 Query／Path 參數，供 `auto` 分頁辨識或單筆路徑使用。本例已手動指定 `type: offset`，所以留空即可。 |

這份設定會讓圖譜第一批使用 `_start=0&_limit=50`，下一批使用 `_start=50&_limit=50`。`_start` 和 `_limit` 必須是外部 API 真正支援的參數名稱；如果你的 API 用 `offset`／`limit`，就把兩個欄位也改成 `offset`／`limit`。

如果匯入 OpenAPI 規格，資源路徑、Query／Path 參數及符合 `{id}` 樣式的單筆 GET 端點會由規格帶入；仍請檢查 Base URL、資料列位置與實際 API 行為。若手動輸入，不確定 API 有沒有宣告參數時，請依該 API 文件確認，不要只因參數名稱相似就假設服務支援它。

### 3. 預期欄位與 Mapping

連線檢查後，`posts` 應包含 `userId`、`id`、`title`、`body` 等欄位。欄位型別由樣本推測，請在 Mapping 確認：

| API 欄位 | Mapping 建議 | 用途 |
|---|---|---|
| `id` | 主鍵 | 唯一識別每篇文章，供實例定位與單筆查詢 |
| `title` | 節點顯示欄位 | 圖譜節點顯示文章標題，而非只顯示數字 ID |
| `userId` | 一般欄位或關係來源欄位 | 可再與 `users.id` 建立關係 |
| `body` | 一般文字欄位 | 供 AI 搜尋與回答內文內容 |

JSONPlaceholder 另有 `/users` 集合與 `/users/{id}` 單筆端點。若再加一個 `users` 資源並完成 Mapping，建立 `posts.userId → users.id` 關係後，圖譜才會呈現文章實例連到作者實例的關係線。只有 `posts` 一張表時，不會自動產生作者關係。

### 4. 驗證圖譜分批讀取

發布 Mapping 後到「知識圖譜」：

1. 點擊 `posts` 概念節點，第一次載入最多 50 筆。
2. 對概念節點按右鍵，打開 Mapping 與讀取設定。
3. 面板顯示 `https://jsonplaceholder.typicode.com/posts`、每批 50 筆及分頁模式。
4. 點「載入下一批」，系統以 `_start=50&_limit=50` 向 API 讀取下一頁，移除 `posts` 目前顯示的上一批實例和連線，再顯示新批次；再按一次會繼續切換至後續頁。

系統以「Entity＋主鍵」識別實例。切換批次時會清除該資料類型上一批的實例節點及其連線，其他資料類型的圖譜節點保留；載入筆數及是否還有下一批會顯示在概念節點資訊面板。

### 5. 驗證 AI 查詢

可試著問：

```text
查詢 ID 為 42 的文章，並摘要標題和內容。
```

LLM 根據 Mapping 選擇 `posts` 與 `id` 條件；Adapter 依這份設定將條件轉成 `/posts?id=42`，再由 LLM 整理回傳資料中的 `title` 與 `body`。API 憑證不會交給 LLM。

若 API 提供 `/posts/{id}` 單筆端點，且 OpenAPI 規格有宣告對應的 Path Parameter，匯入規格後可額外設定 `lookup`，讓 Adapter 直接呼叫單筆路徑。若 API 不支援伺服器端條件，Adapter 只能在有限讀取範圍內過濾，無法保證找到列表後段的資料，因此建議使用 API 原生的 ID、搜尋及分頁端點。

## OpenAPI 匯入方式

1. 在來源設定上傳 OpenAPI 3.0／3.1 JSON 或 YAML 檔。
2. 選擇代表集合的 GET 路徑，例如 `/posts`。
3. 系統帶入該操作宣告的參數，也會尋找相同集合旁的單筆路徑，例如 `/posts/{id}`。
4. 檢查單筆路徑的 Path Parameter 是否對應資料表主鍵。這個對應會形成 `lookup`，用於 AI 的等值 ID 查詢。
5. 確認 `records_path` 指向集合回應的陣列，再測試連線。

規格檔在本機解析，不會下載外部 `$ref`。如端點命名不規則或 OpenAPI 沒有宣告參數，請改用手動資源設定並按 API 文件填入參數。

## 分頁與查詢參數規則

- `auto` 會根據 OpenAPI 匯入或手動提供的 `api_parameters` 辨識常見名稱：`offset/start/skip` 搭配 `limit/page_size/per_page/count`，或 `page` 搭配每頁筆數參數。
- 若 API 使用其他名稱，請在 `pagination` 明確設定 `type: offset|page|cursor` 及對應參數名稱。Cursor API 還要提供回應中下一個 Cursor 的 `cursor_path`。
- 圖譜每次最多要求 50 筆；Adapter 會將這個讀取位置換成 API 的分頁參數。後端另設每頁、頁數、回應大小及操作時間上限，避免單次請求無限制讀取。
- `filter_params` 格式是「Mapping 來源欄位：API Query Parameter」。例如 `{"asset_code":"code"}` 代表 `asset_code = "A-1"` 會變成 `?code=A-1`。
- `params` 是每次都附帶的固定條件，例如租戶或狀態。請勿把 Token、密碼、API Key 或簽章放在 `params`；改用加密的驗證欄位。
- 等值條件可送到 API；其他條件則由 Adapter 依目前讀回的列做本機比對。若希望搜尋全量資料，應優先確認 API 有支援對應的 Query Parameter。

## 安全與限制

- 僅允許 HTTPS GET，TLS 驗證開啟且不跟隨轉址。
- 僅連線公開網路主機；本機、私有網路與雲端 metadata 位址會拒絕。
- 憑證經加密保存，查詢時只由 Adapter 使用，不送給 LLM，也不放在 YAML、圖譜資料或 API 回應中。
- 單一回應最多 5 MiB、單次操作最多 25 MiB／50,000 列；每頁最多 500 列、最多 100 頁；連線及操作時間也有上限。
- API 的速率限制仍由外部服務決定。遇到 429 時請依錯誤訊息等待或降低查詢頻率。
- API 若不提供可辨識的分頁或下一頁標記，平台不能自行推知外部資料總數或尚未回傳的列。

## 常見狀況

| 現象 | 檢查方式 |
|---|---|
| 顯示沒有可用資料表 | 確認 Base URL、資源 `path` 及憑證正確，並確認端點回傳 JSON。 |
| 回應 JSON 有資料但欄位清單為空 | 確認 `records_path` 指向物件陣列；根陣列留空。 |
| 連線讀到物件卻說不是陣列 | 若端點回傳單筆物件，請把它設為單筆 `lookup`；集合資源需回傳陣列，並在 `records_path` 指向該陣列。 |
| 點下一批仍是相同資料 | 確認 API 確實支援設定的分頁參數及其語意；例如 `_start` 是起始列位置而非頁碼。 |
| AI 找不到較後面的 ID | 確認 `lookup` 路徑或 `filter_params` 對應正確，且 API 本身包含該 ID；不要依賴只回傳前幾筆的無分頁清單。 |
| API 回 401／403 | 檢查 Token／API Key、標頭名稱及該憑證是否有讀取權限。 |
| API 回 429 | 外部 API 配額已達上限；降低讀取頻率並依服務端配額等待重試。 |
