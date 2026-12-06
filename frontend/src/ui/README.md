# Markdown 渲染元件

## Overview

共用 Markdown 元件將 AI 查詢回覆中的文字、清單與表格呈現為 React 元素。

## Interface

- 預設匯出 `Markdown({ source, className = 'markdown-body' })`。`source` 含 Markdown 文字，`className` 提供容器樣式。AI 查詢以回覆的 `reply` 呼叫元件。 `[Markdown.jsx:Markdown]` `[../pages/AskPage.jsx:Answer]`
- 可呈現標題、段落、分隔線、引文、程式碼區塊、清單與表格。行內支援粗體、斜體、程式碼及連結。 `[Markdown.jsx:Markdown]` `[Markdown.jsx:inline]`

## Invariants

- 先移除 BOM 並將 CRLF 正規化。四至六級標題以三級標題呈現。表格可以使用 Markdown 分隔列，也能接受 AI 回覆中只有直線分隔符的表格。單列回覆使用「欄位 1」等預設表頭。 `[Markdown.jsx:Markdown]` `[Markdown.jsx:cells]`
- 原始內容以 React 文字及元素渲染。連結先修剪空白，接受 HTTP(S)、`mailto:`、以單一斜線開頭的路徑及頁內錨點。HTTP(S) 以新分頁開啟並設定 `noopener noreferrer`。 `[Markdown.jsx:inline]` `[Markdown.jsx:Markdown]`

## Side Effects

- None

## 架構觀察

- **低影響｜Markdown 規則分歧。** 教學頁另有區塊解析與行內連結處理，並產生目錄與教學路由連結。AI 渲染器則支援斜體與省略表格分隔列的輸出。兩處功能重疊，格式與連結規則的調整需核對兩個呼叫情境。 [AI 回覆渲染](./Markdown.jsx#L3) · [教學文件渲染](../pages/DocumentationPage.jsx#L19)

## Verification

在 `frontend/` 執行 `npm run lint` 與 `npm run build`。
