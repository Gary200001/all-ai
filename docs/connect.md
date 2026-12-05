# 接上各個大腦

呼叫站是一個 stdio MCP 伺服器，誰接上誰就能當大腦。四家都用同一個啟動指令：

```
C:\Users\<使用者名稱>\.venvs\all-ai\Scripts\all-ai.exe
```

> 為什麼不直接用 `uv run --directory <專案>`：專案資料夾在 Google 雲端硬碟裡，虛擬環境放在雲端硬碟會很慢又會一直同步，
> 所以環境放在 `C:\Users\<使用者名稱>\.venvs\all-ai`。重建環境：
> `set UV_PROJECT_ENVIRONMENT=C:\Users\<使用者名稱>\.venvs\all-ai` 然後在專案資料夾執行 `uv sync`。
> 若想用 `uv run`，必須同時帶 `UV_PROJECT_ENVIRONMENT` 和 `UV_LINK_MODE=copy` 兩個環境變數。

被叫的 AI 會帶 `ALL_AI_CALLEE=1`，呼叫站看到就只開放 `list_workers`，不會形成轉叫。
想在紀錄裡標示是哪個大腦，可加環境變數 `ALL_AI_BRAIN=claude-code`（或 codex / gemini / grok）。

## Claude Code

```
claude mcp add --scope user all-ai -e ALL_AI_BRAIN=claude-code -- C:\Users\<使用者名稱>\.venvs\all-ai\Scripts\all-ai.exe
```

## Codex（`~/.codex/config.toml`）

```toml
[mcp_servers.all-ai]
command = 'C:\Users\<使用者名稱>\.venvs\all-ai\Scripts\all-ai.exe'
env = { ALL_AI_BRAIN = "codex" }
```

## Gemini CLI（`~/.gemini/settings.json`）

```json
{
  "mcpServers": {
    "all-ai": {
      "command": "C:\Users\<使用者名稱>\.venvs\all-ai\Scripts\all-ai.exe",
      "env": { "ALL_AI_BRAIN": "gemini" }
    }
  }
}
```

（注意：舊的 `gemini` CLI 0.72 已被 Google 停止支援，回報 "This client is no longer supported"。
呼叫站的 Gemini worker 改走 Antigravity CLI（指令 `agy`）。Antigravity 本身的 MCP 設定用 `agy mcp add`。）

## Grok Bot

在 Grok Bot 的 MCP 設定新增一個伺服器：`type: "stdio"`，`command` 填上面的 all-ai.exe 路徑，
環境變數 `ALL_AI_BRAIN=grok`。若 stdio 接不上，後備是本地 http 模式（只聽 127.0.0.1），尚未實作。

## 驗證

在大腦的新對話中呼叫 `list_workers`，再呼叫 `ask_ollama("用一句話打招呼")`，兩者都應該正常回應。
紀錄檔在 `%LOCALAPPDATA%\ai-relay\logs\calls.md`。

## 一定要做：關掉超額自動加購

到 Claude、OpenAI、Google 帳號設定關掉「超額用量／額外用量」自動購買，確保不會產生任何額外費用。

## Gemini worker（Antigravity CLI）

- 指令 `agy`（`agy models` 看模型，`agy usage` 看額度，Gemini 額度與 Claude/GPT 額度分開計算）。
- 寫入模式 `--mode accept-edits`，唯讀 `--mode plan`（會拒絕修改檔案，但回應較慢，常超過 45 秒而回工作編號）。
- agy 沒有封鎖 rm/安裝指令的參數，只能靠事後的檔案比對（snapshot diff）發現越界。
