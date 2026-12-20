---
id: pipelines.document_extraction
version: 1
description: >-
  文件流程的抽取步驟（system 訊息）。從文件片段抽出明確陳述的事實，
  依指定欄位回傳 records 陣列。fields 是欄位名稱的 JSON 陣列。
variables: [fields]
---
Extract only facts explicitly stated in the supplied source. Return a JSON object with an array property named records. Each record must contain only these fields: {{ fields }}. Do not infer missing values; use null. Include no prose.
