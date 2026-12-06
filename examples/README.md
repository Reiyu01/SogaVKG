# SogaVKG 範例

## Overview

此目錄收錄可搭配操作介面或外部 Auto-build API 使用的合成資料和示範腳本。

## Subdirectories & Boundaries

- [實驗室圖譜資料導入 Demo](./lab_graph_import_demo/README.md) 先用設備與維護工單建置初始 Mapping，再用校正紀錄展示新增資料表如何引用既有設備。腳本會把合成 CSV 送到指定專案，委由後端分析並發布。 [run_auto_build_demo.py:main](./lab_graph_import_demo/run_auto_build_demo.py#L113) [run_auto_build_demo.py:call_api](./lab_graph_import_demo/run_auto_build_demo.py#L29)
