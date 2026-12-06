# SogaVKG 前端

## Overview

React 與 Vite 構成瀏覽器單頁應用程式。使用者登入後可管理專案、資料來源與資料模型，並透過知識圖譜、AI 查詢和自動化流程使用專案資料。Vite 開發伺服器提供熱更新，Oxlint 檢查 React Hooks 規則。

## Interface

- HTML 入口以 `zh-Hant` 宣告頁面語言，在 `#root` 掛載 `/src/main.jsx`。`[index.html:root]`
- Vite 使用 `@vitejs/plugin-react`，套件提供 `dev`、`build`、`lint` 與 `preview` 指令。 `[vite.config.js:defineConfig]` `[package.json:scripts]`
- 開發環境可在 `.env.local` 設定 `VITE_API_BASE_URL`，例如 `http://127.0.0.1:8000`。留空可沿用瀏覽器同源部署，或使用 Vite 的開發代理。 `[.env.example:VITE_API_BASE_URL]` `[src/config.js:API_BASE_URL]` `[vite.config.js:server.proxy]`
- [前端原始碼契約](./src/README.md)涵蓋登入狀態、路由、API 用戶端、圖譜與頁面模組。 `[src/main.jsx:createRoot]` `[src/App.jsx:App]`

## Invariants

- 保留 `#root` 與 JavaScript 入口的配對。API 路徑以同源或已配置的基底網址為起點。 `[index.html:root]` `[src/main.jsx:createRoot]` `[src/config.js:apiUrl]`
- 開發代理預設將前綴 `/auth`、`/teams`、`/collaboration`、`/builder`、`/query`、`/api/v1`、`/health`、`/notifications`、`/resource-library` 轉至 `http://127.0.0.1:8000`。 `[vite.config.js:server.proxy]`
- 現有設定使用 React Vite 外掛及 Oxlint 的 `react`、`oxc` 外掛。Oxlint 將 Hooks 規則設為錯誤，將元件匯出規則設為警告並允許常數匯出。 `[vite.config.js:plugins]` `[.oxlintrc.json:rules]`

## Side Effects

- 開發伺服器會將匹配前綴的請求轉送 FastAPI。瀏覽器的 API 請求帶有登入憑證。 `[vite.config.js:server.proxy]` `[src/api.js:authenticatedFetch]`
- 教學頁透過同源 `/docs/` 讀取 `public/docs/` 中的 Markdown 資產。 `[src/pages/DocumentationPage.jsx:documents]` `[src/pages/DocumentationPage.jsx:DocumentationPage]`

## Verification

在 `frontend/` 執行下列指令。現有單元測試使用 Node 原生測試執行器，涵蓋建議問題及模型版本差異。

```sh
npm run lint
npm run build
node --test tests/*.test.js
```
