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
tool_timeout_sec = 900
```

`debate` 要等好幾個 AI 輪流發言，一次常要數分鐘；Codex 預設每次工具呼叫最多等 60 秒，所以 Codex 當大腦時一定要加
`tool_timeout_sec`，否則 debate 會被它自己切掉。其他大腦若有類似的工具逾時設定，也要調高。

## Gemini CLI（`~/.gemini/settings.json`）

```json
{
  "mcpServers": {
    "all-ai": {
      "command": "C:\\Users\\<使用者名稱>\\.venvs\\all-ai\\Scripts\\all-ai.exe",
      "env": { "ALL_AI_BRAIN": "gemini" }
    }
  }
}
```

（注意：舊的 `gemini` CLI 0.72 已被 Google 停止支援，回報 "This client is no longer supported"。
呼叫站的 Gemini worker 改走 Antigravity CLI（指令 `agy`）。Antigravity 本身的 MCP 設定用 `agy mcp add`。）

## Antigravity（`~/.gemini/config/mcp_config.json`）

用 `agy mcp add` 加入，或直接編輯這個檔：

```json
{
  "mcpServers": {
    "all-ai": {
      "command": "C:\\Users\\<使用者名稱>\\.venvs\\all-ai\\Scripts\\all-ai.exe",
      "env": { "ALL_AI_BRAIN": "gemini" }
    }
  }
}
```

改完要重開 Antigravity。若 all-ai 被停用（`"disabled": true`），在 Antigravity 的 MCP 設定打開它。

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
- 每次呼叫都帶 `--settings config/agy_settings.json`（內容 `{"useG1Credits": false}`），把「用付費 AI 額度」的路徑固定關掉，
  只吃訂閱內的 Gemini 額度。`list_workers` 會顯示 Gemini 剩餘額度（來自 `agy usage`）。

## Gemini（agy）無人值守的限制

agy 的無人值守模式（`-p`）跟 Claude、Codex 不一樣，用之前要知道：

1. **沒有真正的唯讀模式。** `plan` 只是「模型自己不去改檔」，不是沙箱；`accept-edits` 能改工作資料夾裡的任何檔，
   也沒有參數能封鎖 `rm`、安裝指令。呼叫站能做的是事後的檔案比對（snapshot diff），看到越界會寫進 `changes` 和紀錄檔。
   所以要唯讀的事（看圖、讀文件、出意見），把 `workdir` 指到一個只放該給它看的檔案的資料夾，不要指到整個專案。
2. **需要核准的動作會被默默拒絕。** 無人值守時沒有人可以按「允許」，agy 的做法是：拒絕、結束碼仍是 0、回覆是空的，
   只在 JSON 裡的 `denied_actions` 留下被拒絕的動作。呼叫站遇到「回覆是空的又有 denied_actions」，會回
   `status: failed`，`error` 寫出被拒絕的動作名稱與重試建議，不會把空白當成答案。
3. **偶發的空回覆（skills 讀取被拒）。** agy 會自己去讀 `C:\Users\<使用者名稱>\.gemini\skills` 底下的 skill 檔，
   那在工作資料夾之外，無人值守時被拒絕，模型就可能整個答不出來。症狀是上一點說的 failed；重試通常就會成功。
   各模型（Carbon、Neon、Hydrogen）表現一樣，跟選哪個模型無關。
4. **逃生口 `ALL_AI_GEMINI_MODE`。** 設成 `accept-edits`、`plan` 或 `auto` 可以蓋掉呼叫站依 `allow_write` 選的模式
   （其他值會被忽略）。`auto` 會自動允許工作資料夾以外的讀取和安全指令，能避開第 3 點，但也比較寬鬆，
   所以預設不開，只在你確定要時才設。
5. **plan 模式會把問題當成「要先規劃的工作」。** 實測 `allow_write=False`（plan 模式）時，單純的問題 4 次有 4 次
   只回「已建立執行計畫：implementation_plan.md」的連結，沒有答案（它在等一個無人值守時不會來的核准）。
   所以呼叫站在唯讀的 Gemini 任務前面自動加一段「純諮詢，直接用文字回答，不要建立計畫或檔案」的前綴（同樣 4 次實測 4 次直接回答），
   萬一還是只回計畫檔連結，會回 `status: failed` 並建議重試，不會把連結當答案。
6. **徹底解決第 3 點需要改你自己的 agy 設定，已在 2026-12-06 經你同意建立。** 做法是在 `~/.gemini/antigravity-cli/settings.json`
   加一條允許規則：`read_file(C:/Users/<使用者名稱>/.gemini/skills)`（磁碟機代號加正斜線、資料夾形式才有效）。
   檔案：`~/.gemini/antigravity-cli/settings.json`；要撤銷就刪掉這個檔案。

## worker 的隔離

被叫的 AI 都是呼叫站開的子行程，不是你平常互動的那個工作階段，所以呼叫站替每一家關掉用不到的東西：

| worker | 做法 |
| --- | --- |
| claude | `--strict-mcp-config --mcp-config config/empty_mcp.json`：不載入任何 MCP 伺服器；寫入模式另外擋 `rm`、安裝類指令 |
| codex | `--ignore-user-config`，加上 `--disable apps/plugins/browser_use/browser_use_external/computer_use/image_generation/tool_suggest`；沙箱 `read-only` 或 `workspace-write`；`-c windows.sandbox="unelevated"` |
| gemini（agy） | `--settings config/agy_settings.json`（關掉付費 AI 額度）；見上一節的限制 |

實測 Codex：沒加這些旗標時，被叫的 Codex 會載入你帳號底下的連接器（Obsidian、3ds Max、Firebase、gitnexus、Gmail、
GitHub、Notion、Canva 等）；加了之後問它「你載入了哪些 MCP、外掛、連接器」，答案是一個都沒有。

所有 worker 共通：
- 環境變數會先過濾：`ANTHROPIC_*`、`OPENAI_*`、`GOOGLE_*`、`GEMINI_*`、`AWS_*`、`AZURE_*`、`XAI_*`、`*_BASE_URL` 等
  能把訂閱登入切到按量計費的變數都會移除，訂閱登入本身（`CLAUDE_CODE_OAUTH_TOKEN`、`CODEX_HOME`、`CLAUDE_CONFIG_DIR`）保留。
- 工作資料夾會先檢查：不接受網路路徑（UNC）、磁碟根目錄、家目錄或它的上層、系統資料夾、家目錄底下以 `.` 開頭的設定資料夾
  （內有登入檔）、AppData（只有 Temp 可以）。要寫入時，呼叫站自己的專案資料夾也不行（唯讀可以）。
- 指令列太長（Windows 上限約 32,767 字）時會直接回 failed 並說明：長內容請存成檔案放進工作資料夾，任務只寫檔名。
- 任務超過 600 秒會被結束；被叫的 AI 啟動的子行程（例如它自己開的 helper）會跟著一起結束，不會留在背景。
- Codex 和 agy 的「不要越界」主要靠各家自己的沙箱或模式，呼叫站在它們前後各拍一次檔案快照比對，算是事後稽核，
  不是事前擋住。

## 用手機控制電腦上的 AI

手機只當遙控器，所有 AI 與 all-ai 仍在電腦上跑，用的還是訂閱額度。

**Claude Code（已確認指令存在）**：在電腦上用終端機進專案資料夾執行

```
claude remote-control --name all-ai
```

然後在手機的 Claude App 或 claude.ai/code 找到這個工作階段就能接手。電腦必須開著、不睡眠、這個行程不能關。
斷線後可用 `claude remote-control --continue` 接回（約 4 小時內）。
已在跑的對話也可以用 `claude --remote-control` 開啟。大腦是 Claude Code，all-ai 的工具照常可用。

**注意**
- 手機上看得到的是同一個工作階段：電腦端要按的核准，手機也要按（或事先放行）。
- 不要為了遠端控制把 all-ai 或電腦的連接埠開到公開網路（隧道、port forward）。
- **Codex**：OpenAI 的 ChatGPT 手機 App 可遙控電腦上的 Codex，但 2026-12-06 查到的官方說明是只支援 macOS 版 Codex 桌面程式；Windows 版與 CLI 還不能設定手機遙控。Windows 使用者目前用不到。
- **Gemini（agy）**：沒有確認過等價功能，先不要假設有。
- 要遠端用 Codex 或 Gemini，請先遙控 Claude Code，再由它透過 all-ai 派工。
- 電腦要保持 VPN 等登入狀態是另一回事，AI 不處理帳密。

## 儀表板（all-ai-view）：狀態、即時輸出、分派表、討論過程

**開啟方式：** 桌面的 `all-ai` 捷徑（用 `powershell -File scripts\make_shortcut.ps1` 建立，不會多開黑色視窗）。
也可以執行 `scripts\all-ai-view.cmd`，或 `%USERPROFILE%\.venvs\all-ai\Scripts\python.exe -m all_ai.view`。
參數：`--top` 開啟時就釘選在最上層；`--tab live|routing|debates` 開啟時停在別的分頁（預設 `status`）。

all-ai 本身不需要「先打開」：每個 AI 會自己在背景啟動一份。儀表板只是讓你看狀態，關掉它不影響任何 AI。

四個分頁：

- **狀態（預設）**：連不到時先看這裡。一列一項，燈號是 ● 正常、▲ 提醒、✕ 異常、◌ 檢查中，非正常的列會寫「怎麼修」。
  檢查 all-ai 執行環境、all-ai 能不能真的啟動（模擬 AI 連一次）、Claude Code／Codex／Antigravity 的設定是否接上 all-ai、
  三家的訂閱登入與 Gemini 剩餘額度、Ollama、每月調查是否有待決定的事。按「重新檢查」再跑一次。
  按鈕只做安全的事：啟動 Ollama、複製登入指令、前往分派表、打開「待決定」資料夾；不會關掉或重開任何 AI，也不會改設定檔。
- **即時**：橫排三格（Claude、Codex、Gemini），各顯示自己最新工作的輸出（Ollama 不顯示），只讀。有工作在跑時頁籤顯示「即時 ●」。
  每個工作的輸出邊跑邊寫進 `%LOCALAPPDATA%\ai-relay\live\<worker>_<工作編號>.log`（保留 24 小時）。
- **分派表**：每種任務一列，用下拉選單改「主要 AI」「備用 AI」和等級，理由可直接打字。改了沒存時右上顯示「● 尚未儲存」；
  按「儲存」才寫入 `config/routing.yaml`（先檢查、留 `routing.yaml.bak`、本機 git 紀錄，**不推上 GitHub**）。
  這個畫面是獨立程式，不是 MCP 工具，AI 不能叫它改分派表。
- **討論過程**：讀 `calls.jsonl`（最近 14 天、最多 200 筆）。左上是 `debate` 清單，左下是一般呼叫，點一筆右邊顯示完整內容。只讀。

外觀：Windows 11 風格，跟著 Windows 的淺色／深色模式。若有安裝 `sv-ttk` 套件會用它畫 Win11 元件，沒有也能正常使用。
預設不置頂，右上角「釘選最上層」可切換；視窗大小位置記在 `%LOCALAPPDATA%\ai-relay\view.json`（換螢幕跑出畫面外會自動重設）。

限制：Claude `-p` 和 `agy -p` 通常跑完才一次輸出，所以「即時」的格子常常先空白一陣子。
重新 `uv sync` 時，all-ai 正在被任何 AI 使用就無法替換 all-ai.exe，要先關掉它們。

## /plan-model：先用強模型規劃，同意後才用一般模型執行

一份共用的 skill（`skills/plan-model/SKILL.md`），三家用同一個名字呼叫：

| | 呼叫方式 | 規劃時怎麼用到強模型 |
| --- | --- | --- |
| Claude Code | `/plan-model` | 進入計畫模式；模型設成 `opusplan` 時，計畫模式整段用 Opus，離開後用 Sonnet |
| agy | `/plan-model` | `/model` 選 Orchestrator（選一次會保留），規劃模型想、執行模型做 |
| Codex | `$plan-model`（Codex 的 skill 一律用 `$`） | 計畫模式加 `plan_mode_reasoning_effort = "high"`；換不了模型，計畫草稿另外透過 all-ai 找強模型 |

安裝或更新（改完 `skills/` 底下的檔案後重跑一次）：

```
powershell -File scripts\install_skills.ps1
```

會複製到 `~/.claude/skills`、`~/.gemini/skills`、`~/.agents/skills`（Codex 的使用者層 skill 資料夾）。加 `-WhatIf` 只列不做。

all-ai 這邊：`ask_claude`、`ask_codex`、`ask_gemini` 多一個 `phase` 參數（plan、execute、chore），
對應 `config/routing.yaml` 裡的 `phases` 表（plan→heavy、execute→standard、chore→light）。有給 `tier` 時以 `tier` 為準。
`phases` 表由每月調查依各家官網的建議提案修改，你同意才會寫入。

**取消：** 對話中說「取消 plan-model」（或「不用規劃了」），三家都一樣，Codex 不用加 `$`。
AI 會停下規劃、離開計畫模式、不改任何檔案。永久移除：`powershell -File scripts\install_skills.ps1 -Uninstall`；
若也想還原模型設定，用 `~/.claude/settings.json.bak-plan-model-*`、`~/.codex/config.toml.bak-plan-model-*` 備份檔，agy 用 `/model` 選回原本的模型。

## 每月模型調查的提醒

- 每月 1 號 10:00，Windows 排程（`AllAI-MonthlySurvey`）跑調查。有要你決定的事時，專案裡會多一個 `待決定\<年-月>.md`，用白話列出：
  分派表變動（採用／維持原樣）和不能自動套用的建議（例如新增階段、新模型）。全部決定完，檔案會自動刪掉。
- 每月 1 號 11:00，Claude 桌面 App 的排程任務「【每月1號】all-ai 模型調查：問我要不要採用」會開一個對話：
  沒有待決定事項就一句話結束；有的話逐項用選單問你，再幫你套用。需要電腦開著、Claude App 在執行中；錯過了會在下次開 App 時補跑。
- 任何時候也可以在接了 all-ai 的對話裡說「處理模型調查」。
