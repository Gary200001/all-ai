---
name: plan-model
description: 使用者打 /plan-model（Claude Code、agy）或 $plan-model（Codex）時使用。先用強模型和使用者確認目標與計畫，使用者同意後才用一般模型執行，雜事交給最便宜的模型。模型由 all-ai 的 phases 表決定。
---

# plan-model：先用強模型規劃，同意後再用一般模型執行

呼叫方式：Claude Code 和 agy 打 `/plan-model`，Codex 打 `$plan-model`。三家流程相同。

這份 skill 不寫任何模型名稱。各階段該用哪個等級，以 all-ai 的 `list_workers` 回傳的 `phases` 表為準
（plan 規劃、execute 執行、chore 雜事）。那張表由每月調查依各家官網的建議更新，使用者同意後才會改。

## 0. 先確認 all-ai

1. 呼叫 all-ai 的 `list_workers`，讀出 `phases` 表和可用的 worker。
2. 讀不到（工具不存在或還在連線中）：告訴使用者「all-ai 還沒連上，請稍等幾秒或重開這個 AI」，不要自己猜模型。
3. 如果 all-ai 的派工工具都被拒絕、只剩 `list_workers`，代表你是被 all-ai 叫起來的 worker：
   不要執行這份 skill 的派工部分，只照使用者的話直接回答。

## 1. 規劃階段（phase="plan"）

先讓目前這個 AI 用強模型，做不到就借 all-ai：

- **Claude Code**：進入計畫模式（呼叫 EnterPlanMode 工具）。
  如果使用者的模型設定是「計畫模式自動用強模型」的組合，整段規劃都會是強模型，直到離開計畫模式。
  沒有這個設定時，告訴使用者可以設定一次（`/model` 選規劃時用強模型的那個選項），這次則改用下面的 all-ai 做法。
- **agy（Antigravity）**：如果目前模型不是 Orchestrator，提醒使用者打 `/model` 選 Orchestrator
  （它會自動用規劃模型想、用執行模型做，選一次會保留）。這次還沒切換的話，改用下面的 all-ai 做法。
- **Codex**：請使用者切到計畫模式；若 config 設了 `plan_mode_reasoning_effort`，計畫模式會自動提高思考強度。
  Codex 沒辦法在計畫模式換成另一個模型，所以計畫草稿一律加上下面的 all-ai 做法。

**all-ai 做法**（目前這家換不了強模型時）：
把「整理目標、列出做法與風險、寫計畫草稿」交給 all-ai，呼叫 `ask_claude`、`ask_codex` 或 `ask_gemini` 其中一個，
帶 `phase="plan"`、`allow_write=False`，`workdir` 指到只放相關檔案的資料夾（不要指到整個專案）。
挑哪一家照 `list_workers` 的 routing 表；同一家的強模型也可以（例如在 Claude Code 裡用 `ask_claude` 帶 `phase="plan"`）。

規劃的進行方式：

1. 先問清楚目標、範圍、限制，一次問一件事，直到你能用一兩句話講出使用者要的結果。
2. 提出做法：有取捨時列 2–3 個選項並給建議。
3. 寫出計畫：要改哪些東西、怎麼驗證做完了。
4. **明確問使用者是否同意這份計畫。沒有得到同意，不進入執行階段，也不修改任何檔案。**

## 2. 執行階段（phase="execute"）

使用者同意計畫後：

- **Claude Code**：離開計畫模式（ExitPlanMode），之後會回到一般模型。
- **agy**：Orchestrator 會自己把執行交給執行模型；沒用 Orchestrator 就照目前模型做。
- **Codex**：離開計畫模式，回到平常的思考強度。
- 要派給其他 AI 的工作，帶 `phase="execute"`。
- 摘要、整理、翻譯這類雜事：優先用 `ask_ollama`（本地、不花額度），或其他 `ask_*` 帶 `phase="chore"`。
- 執行中發現計畫要大改：停下來，回到規劃階段重新問使用者同意。

## 取消

使用者說「取消 plan-model」、「不用規劃了」、「停止規劃」或類似的話（三家都一樣，Codex 不用加 `$`）時：

1. 立刻停止這份 skill 的流程，不再派工，也不修改任何檔案。已經派出去還沒做完的 all-ai 工作，用 `cancel` 取消。
2. Claude Code、Codex：離開計畫模式，回到平常的模式。agy：不用動模型設定。
3. 回一句「已取消 plan-model，之後照一般方式回答」，然後照使用者接下來的話正常回答。

要永久移除（三家都不再有 plan-model）：執行 all-ai 專案的 `scripts\install_skills.ps1 -Uninstall`。

## 3. 回報

做完時用幾句話說明：做了什麼、怎麼驗證的、哪些部分交給了 all-ai 的哪一家。
說到模型時，引用 `phases` 表或 all-ai 回傳的結果，不要憑記憶寫模型名稱。
