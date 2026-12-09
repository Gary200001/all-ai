# 儀表板分頁：分派表編輯 + 討論過程（設計）

日期：2026-12-10。大小：中等，一個功能（all-ai-view 加兩個分頁）。

## 為什麼
Gary 想在一個介面裡：①看 AI 即時在做什麼（已完成）②直接改分派（例如某類任務從 Claude 換成 Codex）③看 AI 之間的討論過程。

## 目標 / 非目標 / 反目標
- 目標：同一個視窗三個分頁（即時／分派表／討論過程）；分派表由 Gary 按「儲存」才寫入；討論過程唯讀。
- 非目標：派工按鈕、改 models.yaml、改每月調查流程、網頁版、手機觀看。
- 反目標：讓任何 AI 能透過 MCP 工具改分派表（routing.yaml 標明只能由使用者核准後更動，不能開這個後門）；把 paid 設成 true；自動推上 GitHub。

## 做法（Gary 選了 A：分頁式 Tkinter）
考慮過 B 本機網頁（要伺服器，本機位址可被網頁偷打，風險較高）、C 只做命令列（不是 Gary 要的「在介面點」）。選 A。

## 設計
**共用**：`all_ai/view.py` 改成 `ttk.Notebook` 三個分頁；現有「即時」分頁邏輯不動。新程式拆成 `view_routing.py`、`view_debates.py`，各自可獨立測試。

**分派表**
- 讀 `config/routing.yaml`，每種任務一列：主要 AI、備用 AI、等級（light／standard／heavy）三個下拉選單，理由可編輯。AI 只能選 claude／codex／gemini／ollama；模型欄由 models.yaml 的等級對應顯示（唯讀），不另存（維持 `model: null`，Ollama 例外沿用原值）。
- 「儲存」：先用 `survey.validate_routing` 驗證（含不可 paid）→ 把舊檔留一份 `routing.yaml.bak`（只留最近一份）→ 寫入（保留未改動欄位與 `paid` 原值）→ 本機 `git commit` 只含 `config/routing.yaml`，訊息列出改了哪些列。**不 push**。失敗時顯示原因、不寫入。
- 「還原」：重新讀檔、放棄未儲存的修改。有未儲存修改時關視窗會先問。
- 寫入只在 Gary 按按鈕時發生；視窗是獨立程式，不是 MCP 工具。
- 若有待處理的每月調查（`pending_survey`），分頁頂端顯示一行提醒，不在這裡處理。

**討論過程**
- 讀 `%LOCALAPPDATA%\ai-relay\logs\calls.jsonl`，只看最近 14 天、最多 200 筆。
- 左側清單：`task_type == "debate"` 的紀錄（題目、時間、幾輪、共識幾項、爭議幾點）；下方另一個清單「一般呼叫」（誰叫誰、狀態、結果摘要）。
- 點一筆 debate：右側依輪次顯示每位參與者的完整原文，最後是各輪共識與爭議（A/B）。資料來自該筆的 `result_full`（逐輪逐人原文）。
- 唯讀；檔案壞行略過；原文很長時只顯示、不截斷儲存。

## 留給實作的
字型、欄寬、顏色；列表重新整理頻率（每 5 秒檢查檔案有沒有變）；測試：驗證、寫入、備份、git 提交、解析 calls.jsonl 都做成不依賴畫面的函式來測，畫面只做啟動煙霧測試。
