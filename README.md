# all-ai

一個本機的 MCP 伺服器（stdio），讓你正在用的 AI（稱為「大腦」）把工作派給其他 AI：Claude Code、Codex、Gemini（Antigravity CLI，指令 `agy`）和本地 Ollama。簡單的事交給便宜或本地的模型，少花 token。

目前只在 Windows 11 上測過。

## 原則

- **只用訂閱登入，不花按量費用。** 啟動每個被叫的 AI 前，會移除 `*_API_KEY`、`*_BASE_URL` 等會改走付費的環境變數。額度用完時回報 `quota_exhausted` 並停下，不會自動換成付費路線。
- **不處理帳號密碼。** 各家 CLI 請你自己先登入。
- **不形成轉叫。** 被叫的 AI 只能使用 `list_workers`。
- **工作資料夾有限制。** 不接受網路路徑、磁碟根目錄、家目錄、系統資料夾與設定資料夾；寫入前後會做檔案快照比對，當作事後稽核。

## 提供的工具

`ask_claude`、`ask_codex`、`ask_gemini`、`ask_ollama`、`get_result`、`cancel`、`list_workers`、`debate`（讓 2～3 個 AI 輪流辯論並整理修改清單）、`survey_decisions` 與 `apply_survey`（每月模型調查的分派表變動）。

## 需要什麼

| worker | 需要 | 沒有時 |
| --- | --- | --- |
| Ollama | 本機安裝 Ollama 與模型，免費 | 該 worker 不可用 |
| Claude Code | 已用訂閱帳號登入 `claude` | 該 worker 不可用 |
| Codex | 已用 ChatGPT 帳號登入 `codex`。免費帳號是否有額度以 OpenAI 公告為準，可在 CLI 內輸入 `/status` 查看 | 該 worker 不可用 |
| Gemini | 已登入 Antigravity CLI（`agy`） | 該 worker 不可用 |

不需要四個都有。`list_workers` 會顯示目前哪些可用，大腦只會挑可用的派工。

## 安裝

需要 Python 3.14 以上與 [uv](https://docs.astral.sh/uv/)。

```
git clone https://github.com/Gary200001/all-ai.git
cd all-ai
uv sync
uv run pytest -q
```

接到各個大腦（Claude Code、Codex、Gemini、Grok Bot）的設定方式見 [docs/connect.md](docs/connect.md)。

連不到或想看各家 AI 在做什麼：打開桌面的 `all-ai` 捷徑（儀表板，預設停在「狀態」分頁）。

三家共用的 `/plan-model`（Codex 是 `$plan-model`）：先用強模型確認目標與計畫，你同意後才用一般模型執行。安裝方式同見該文件。若專案放在雲端同步資料夾，請把虛擬環境放到別處，詳見該文件。

## 注意

- `apply_survey` 會把分派表的變動 commit 並 push 到你的 git 遠端，只有在你明確選定要採用某項變動時才會呼叫。不想要這個行為，就不要啟用每月調查（`scripts/register_survey_task.ps1`）。
- 這是個人專案，沒有保證。把寫入權限交給 AI 之前，請先確認工作資料夾有備份或版本控制。

## 授權

MIT，見 [LICENSE](LICENSE)。
