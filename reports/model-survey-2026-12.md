# 2026-12 每月模型調查報告

調查日期: 2026-12-06。結論: **本月建議不更動分派表**(changes 為空)。本機使用統計樣本極少,網路資訊多處互相矛盾,不足以支持任何改動。

## 一、本機事實

- CLI 版本: claude 2.1.336, codex-cli 0.170.0, gemini 0.72.0
- Ollama 已裝: qwen-tw:latest, qwen3.5:9b
- 過去 30 天使用統計: 只有 debate 1 次(失敗率 0、升級 heavy 0、平均 32.17 秒)。其他任務類型沒有紀錄,**無法用實際數據判斷現行分派好壞**。
- config/models.yaml 的 tier 對照已於 2026-12-06 驗證過,本次不修改。

## 二、各家模型整理

### Anthropic
- Claude Platform Docs 列出 Fable 5.2、Opus 5.5、Sonnet 5.5、Haiku 5.5(皆 1M 上下文)。
- 擅長: Fable 5.2 最難的推理; Opus 5.5 長時間代理式寫程式; Sonnet 5.5 速度與能力均衡; Haiku 5.5 大量、低成本。
- 訂閱/免費: 不確定。Engadget 文章稱免費用戶只能用較小的兩個模型、不含旗艦,但其模型名稱與官方文件不一致,**無法確認 2026-12 的額度**。Opus/Fable 視為 paid: true,不放 primary。
- 與現行比較: haiku/sonnet/opus 別名指向最新版,無需修改。code_impl、debugging、academic_writing 維持 Claude standard。

### OpenAI (Codex)
- 2026-11-17 發布 GPT-6.2 Astra 與更新的 GPT-6.2 Sol,可在 Codex 與 ChatGPT Work 使用。
- 擅長: Astra 為最強,處理最難或高風險工作; Sol 為較便宜的日常模型; Luna 為較早的輕量模型。
- 訂閱: 報導列 Plus、Pro、Business、Enterprise、Edu,免費版可用性未獲證實。現行表已用 Sol 當 standard、Astra 只在升級 heavy 時使用,維持不動。
- 與現行比較: 現行 codex tier 與最新發布一致。

### Google (Gemini)
- Gemini 3.5 Flash 於 2026-05 正式推出(Vertex AI 文件)。擅長快速與長上下文,適合 long_reading。
- 訂閱/免費: **有重大不確定性**。有來源稱 Gemini CLI 對個人/Pro/Ultra 帳號已於 2026-06-18 停止服務,改由 Antigravity CLI 接手; 另有來源稱免費帳號僅限 Flash、Pro 需付費。因本機 gemini 0.72.0 仍可列出模型(models.yaml 已驗證),暫維持現行。gemini-2.5-pro (heavy) 視為可能付費,不放 primary。
- 建議使用者自行確認 Gemini 實際可用額度; 若失效,long_reading primary 需改為 Claude。

### Ollama 模型庫
- Qwen 3.5(0.8b 到 122b,多模態,256K 上下文)、Qwen 3.6(27b、35b,新近釋出)、Gemma 4(e2b、e4b、26b、31b)。
- 本機已有 qwen3.5:9b,尚未實測,不納入 primary。qwen-tw:latest 針對繁體中文,維持 summarize_translate 與 data_tidy primary。
- **僅建議,未下載**: 可考慮 `ollama pull gemma4:e4b` 作為 data_tidy 的測試對象。此資訊未能從官方頁面完整確認,請使用者自行決定與實測。

## 三、建議理由

1. 現行 8 個任務類型的 primary 全為 paid: false,符合規則。
2. 統計只有 1 筆 debate,沒有失敗或升級證據,沒有理由調整。
3. 新模型(GPT-6.2、Gemma 4、Qwen 3.6)的優劣多來自廠商或媒體報導,且是否含在訂閱內不明,不符合「不建議需付費方案選項」的條件。
4. 下月待辦: 累積實際使用紀錄; 實測 qwen3.5:9b 與 qwen-tw 在 summarize_translate 上的差別; 確認 Gemini 免費額度是否仍有效。

## 四、changes

無。config/routing.proposed.yaml 內容與現行 routing.yaml 相同,僅多一個空的 changes 清單。

## 來源

- [Claude Platform Docs 模型總覽](https://platform.claude.com/docs/en/about-claude/models/overview)
- [Engadget: Claude AI 免費額度 2026](https://engadget.com/2185772/claude-ai-free-2026-limits-workarounds/)
- [9to5Mac: GPT-6.2 Astra 與 Sol](https://9to5mac.com/2026/11/17/openai-upgrades-chatgpt-and-codex-with-new-gpt-6-2-astra-and-sol-models?extended-comments=1)
- [GHacks: GPT-6.2 價格與方案](https://www.ghacks.net/2026/11/18/openai-releases-gpt-6-2-astra-and-sol-with-lower-api-prices-and-ultrafast-for-pro-200/)
- [Vertex AI: Gemini 3.5 Flash](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models/gemini/3-5-flash)
- [Gemini CLI Quotas and pricing](https://geminicli.com/docs/quota-and-pricing)
- [Ollama qwen3.5](https://www.ollama.com/library/qwen3.5)
