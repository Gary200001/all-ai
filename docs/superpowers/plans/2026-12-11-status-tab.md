# 儀表板「狀態」分頁、桌面捷徑與整體改版 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** all-ai「連不到」時，使用者點桌面捷徑就能看到每一項檢查的紅、黃、綠燈和白話修法，能自動修的直接按按鈕；儀表板整體換成 Gemini 建議的 Win11 風格，淺色與深色都好看。

**Architecture:** 檢查邏輯放在不碰 UI 的 `status_checks.py`（純函式，回傳 `CheckResult`，可測試）；配色、深色模式偵測、DPI、ttk 樣式放在 `theme.py`；狀態分頁 UI 放在 `view_status.py`，背景執行緒跑檢查，經 `queue.Queue` + `root.after` 回主執行緒更新。既有三個分頁照 Gemini 建議改成 ttk 元件並共用配色。桌面捷徑由 `scripts/make_shortcut.ps1` 建立，直接指向 `pythonw.exe -m all_ai.view`。

**Tech Stack:** Python 3.14、Tkinter/ttk、（選用）sv-ttk、mcp client（握手檢查）、PowerShell

**Spec:** 本對話 2026-12-11 使用者同意的方向，加上 Gemini（Carbon）的 UI 設計建議（下面「設計規格」一節照錄重點）：
- 儀表板加「狀態」分頁 + 桌面捷徑，點兩下打開。
- 一列一項檢查，紅、綠、黃燈 + 白話說明 + 怎麼修；能自動修的有按鈕，不能代勞的寫清楚要使用者做什麼（重開 AI、重新登入由使用者自己做）。
- 「重新檢查」按鈕。
- 檢查項目涵蓋：AI 剛開還在啟動、某個 AI 啟動 all-ai 失敗、Ollama 沒開、某家登入過期或額度用完、all-ai 執行環境壞了、三家設定檔是否接上 all-ai。
- UI 請 Gemini 協助設計，更美觀。

## 設計規格（Gemini 建議，已採用）

- **配色**（淺 / 深）：底 `#FAFAFA`/`#1C1C1C`；卡片 `#FFFFFF`/`#262626`；log 底 `#F4F5F7`/`#141414`；邊框 `#E2E5E9`/`#383838`；主文字 `#1C1C1C`/`#F3F4F6`；次要文字 `#5F6368`/`#A1A1AA`；強調 `#0067C0`/`#4CC2FF`。
- **狀態色**（前景/淡底，淺 → 深）：綠 `#15803D`/`#DCFCE7` → `#4ADE80`/`#143321`；黃 `#B45309`/`#FEF3C7` → `#FBBF24`/`#3B2A0F`；紅 `#B91C1C`/`#FEE2E2` → `#F87171`/`#3F191B`；灰 `#52525B`/`#E4E4E7` → `#A1A1AA`/`#323236`。
- **字型**：`Microsoft JhengHei UI`；總結 13 bold、列標題 11 bold、內文 10、小字 9；log 用 `Cascadia Mono` 10（沒有就 `Consolas`）。8px 格線；分頁外距 16/12；列內距 12/10。每頁只有一個主動作用強調樣式。
- **狀態分頁版面**：最上面一張總結卡（左 4px 狀態色邊條、總結文字 + 檢查時間、右側「重新檢查」）；下面每列三欄：左 96px 燈號 + 狀態詞（`● 正常`、`▲ 提醒`、`✕ 異常`、`◌ 檢查中`，不只靠顏色）；中間標題「項目 - 白話現況」，非正常才多一行「怎麼修」；右 130px 動作按鈕。檢查中：總結列顯示「正在檢查…（已完成 n/N）」+ 細進度條，按鈕停用；各列逐項回填，列高固定不跳動。
- **預設分頁**：狀態（頁籤順序：狀態 → 即時 → 分派表 → 討論過程）。即時有工作在跑時，頁籤顯示「即時 ●」。
- **置頂**：預設不置頂（避免擋住使用者照指示開的終端機），右上角放「釘選最上層」勾選框；`--top` 參數可預設置頂。
- **實作注意**：建立 `tk.Tk()` 前呼叫 `SetProcessDpiAwareness(2)`；深色模式讀 `HKCU\...\Themes\Personalize\AppsUseLightTheme`，深色時用 `DwmSetWindowAttribute(…, 20, …)` 讓標題列變暗；子行程一律 `CREATE_NO_WINDOW` + timeout；子執行緒不碰 UI；`view.json` 的視窗位置超出螢幕時重設。

## Global Constraints

- 不新增必要的第三方依賴。`sv-ttk` 只能是**選用**：`try: import sv_ttk` 失敗就用 `ttk.Style("clam")` + 上面的配色。安裝 sv-ttk 前要先問使用者（下載套件需同意）。
- 狀態分頁的自動修復只做這些：啟動 Ollama、複製登入指令到剪貼簿、跳到分派表分頁、打開「待決定」資料夾。**不關閉、不重開任何 AI 程式，不替使用者登入，不改任何設定檔。**
- 所有檢查在背景執行緒跑，每項有 timeout（CLI 類 10 秒、MCP 握手 20 秒），總時間不讓視窗卡住。
- 子行程一律 `creationflags=subprocess.CREATE_NO_WINDOW`。
- 文字一律台灣繁體中文、白話；不顯示 API 金鑰或 token 內容。
- 使用者路徑不寫死，用 `Path.home()`、`%LOCALAPPDATA%`。

## Review Focus

1. **all-ai 執行環境壞了（all-ai.exe 不存在或啟動就錯）**：儀表板本身也從同一個環境啟動，所以要能在缺 `mcp` 或 `sv_ttk` 時仍然開得起來並顯示紅燈。→ Task 1 `test_handshake_failure_is_error_with_fix`、Task 2 `test_theme_without_sv_ttk_falls_back`
2. **某一家的 CLI 卡住不回應**：那一列在 timeout 後顯示黃燈「沒有回應」，其他列照常完成。→ Task 1 `test_cli_timeout_is_warn_not_hang`
3. **設定檔存在但 all-ai 路徑指到不存在的 exe**（例如重建環境換了位置）：紅燈並寫出設定檔位置與要改成的路徑。→ Task 1 `test_config_points_to_missing_exe`
4. **Ollama 程式沒裝**（找不到 `ollama app.exe`）：「啟動 Ollama」按鈕不出現，改寫「請先安裝 Ollama」。→ Task 1 `test_ollama_not_installed_has_no_start_action`
5. **連按兩次「重新檢查」**：第二次在第一次跑完前不會再開一批執行緒（按鈕停用）。→ Task 3 `test_recheck_ignored_while_running`

---

### Task 1: `status_checks.py`：所有檢查的純邏輯

**Files:**
- Create: `src/all_ai/status_checks.py`
- Test: `tests/test_status_checks.py`

**Interfaces:**
- Produces:
  - `@dataclass CheckResult: key: str; title: str; state: Literal["ok","warn","error","checking"]; summary: str; fix: str = ""; action: str | None = None`（`action` ∈ `{"start_ollama", "copy:<指令>", "goto_routing", "open_pending"}`）
  - `CHECKS: list[tuple[str, str]]`：`[("env","all-ai 執行環境"), ("handshake","all-ai 能不能啟動"), ("cfg_claude","Claude Code 設定"), ("cfg_codex","Codex 設定"), ("cfg_agy","Antigravity 設定"), ("login_claude","Claude 登入"), ("login_codex","Codex 登入"), ("login_gemini","Gemini 登入與額度"), ("ollama","Ollama"), ("survey","每月模型調查")]`
  - `run_check(key: str, home: Path = Path.home()) -> CheckResult`：不丟例外；任何例外都轉成 `error` 並把訊息放進 `summary`。
  - `summarize(results: list[CheckResult]) -> tuple[str, str]`：回 `(state, 文字)`，例如 `("error", "2 項需要處理，其餘 8 項正常")`、`("ok", "全部正常")`。
- 各檢查的判斷：
  - `env`：`home/.venvs/all-ai/Scripts/all-ai.exe` 存在 → ok；否則 error，fix 寫重建指令（`docs/connect.md` 那段）。
  - `handshake`：用 `mcp` 的 stdio client 啟動 all-ai.exe、`initialize` + `list_tools`，20 秒內拿到 `list_workers` → ok；失敗 → error，summary 帶錯誤的第一行，fix：「三家都會連不到。先關掉所有 AI 再重新檢查；仍失敗就重建執行環境」。`mcp` import 失敗也算 error。
  - `cfg_*`：讀各家設定檔（Claude `~/.claude.json` 的 `mcpServers.all-ai.command`；Codex `~/.codex/config.toml` 的 `mcp_servers.all-ai.command`；Antigravity `~/.gemini/config/mcp_config.json` 的 `mcpServers.all-ai`，含 `disabled`）。沒有這段 → error（fix 指向 `docs/connect.md` 對應段落）；command 指到不存在的檔 → error（寫出設定檔位置與正確路徑）；`disabled: true` → warn；正確 → ok，summary「已接上 all-ai，改過設定要重開這個 AI」。
  - `login_*`：沿用 `server._auth_status` / `_check_worker` 的判斷（改成同步包裝，timeout 10 秒）。不可用 → error 並附 `action="copy:<登入指令>"`（`claude auth login`、`codex login`、`agy`）；Gemini 額度 < 15% → warn，fix「可到分派表把重度任務改派其他 AI」+ `action="goto_routing"`；timeout → warn「沒有回應」。
  - `ollama`：`ollama.list_models()` 成功且有 `qwen-tw:latest` → ok；連不到 → error，`action="start_ollama"`（只有在 `%LOCALAPPDATA%\Programs\Ollama\ollama app.exe` 存在時；不存在就 fix「請先安裝 Ollama」、action None）；連得到但沒有預設模型 → warn，fix 給 `ollama pull` 指令（不自動下載）。
  - `survey`：`<專案>/待決定/*.md` 存在 → warn「有 n 份調查結果等你決定」，`action="open_pending"`；否則 ok。
- `start_ollama() -> None`：以 `CREATE_NO_WINDOW` 啟動 `ollama app.exe`。

- [ ] **Step 1: 寫失敗的測試**（每個檢查用 `tmp_path` 當假的 home，外部呼叫一律 monkeypatch）

```python
def test_env_missing_exe_is_error(tmp_path):
    r = run_check("env", home=tmp_path)
    assert r.state == "error" and "uv sync" in r.fix

def test_config_ok(tmp_path, fake_exe):            # fake_exe: 在 tmp_path/.venvs/all-ai/Scripts/all-ai.exe 放空檔
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {"all-ai": {"command": str(fake_exe)}}}), "utf-8")
    assert run_check("cfg_claude", home=tmp_path).state == "ok"

def test_config_missing_section_is_error(tmp_path): ...   # .codex/config.toml 沒有 [mcp_servers.all-ai] → error，fix 含 "connect.md"
def test_config_points_to_missing_exe(tmp_path): ...       # command 指到不存在 → error，summary 含設定檔路徑
def test_agy_disabled_is_warn(tmp_path, fake_exe): ...     # "disabled": true → warn
def test_login_unavailable_offers_copy_action(monkeypatch, tmp_path): ...   # action == "copy:codex login"
def test_cli_timeout_is_warn_not_hang(monkeypatch, tmp_path): ...           # _auth_status 丟 TimeoutError → warn「沒有回應」
def test_gemini_low_quota_is_warn_with_goto_routing(monkeypatch, tmp_path): ...
def test_ollama_down_offers_start(monkeypatch, tmp_path): ...               # list_models 丟 OllamaDown；ollama app.exe 存在 → action "start_ollama"
def test_ollama_not_installed_has_no_start_action(monkeypatch, tmp_path): ...
def test_ollama_missing_default_model_is_warn(monkeypatch, tmp_path): ...  # fix 含 "ollama pull qwen-tw"
def test_pending_survey_is_warn(tmp_path, monkeypatch): ...                 # 專案路徑 monkeypatch 到 tmp
def test_handshake_failure_is_error_with_fix(monkeypatch, tmp_path): ...    # 握手函式丟例外 → error，fix 含「關掉所有 AI」
def test_unexpected_exception_becomes_error(monkeypatch, tmp_path): ...
def test_summarize_counts():
    rs = [CheckResult("a","A","ok",""), CheckResult("b","B","error",""), CheckResult("c","C","warn","")]
    assert summarize(rs) == ("error", "2 項需要處理，其餘 1 項正常")
    assert summarize([CheckResult("a","A","ok","")]) == ("ok", "全部正常")
```

- [ ] **Step 2: 執行，確認失敗** — Run: `C:/Users/<使用者名稱>/.venvs/all-ai/Scripts/python.exe -m pytest tests/test_status_checks.py -q -p no:cacheprovider` → Expected: FAIL（模組不存在）
- [ ] **Step 3: 實作 `status_checks.py`**（`_auth_status` 是 async：用 `asyncio.run(asyncio.wait_for(..., 10))` 包；握手用 `mcp.client.stdio.stdio_client` + `ClientSession`，在 `asyncio.wait_for(..., 20)` 內完成）
- [ ] **Step 4: 執行，確認通過** — 同上指令 → PASS；再跑全部測試 → 全部 PASS
- [ ] **Step 5: Commit** — `git commit -m "feat: status checks for the dashboard (env, handshake, configs, logins, Ollama, survey)"`

---

### Task 2: `theme.py`：配色、深色模式、DPI、ttk 樣式

**Files:**
- Create: `src/all_ai/theme.py`
- Test: `tests/test_theme.py`

**Interfaces:**
- Produces:
  - `PALETTE: dict[str, dict[str, str]]`：鍵 `"light"`、`"dark"`，各含 `bg, surface, log_bg, border, fg, fg_muted, accent, ok, ok_bg, warn, warn_bg, error, error_bg, idle, idle_bg`（值 = 設計規格的 hex）。
  - `STATE_STYLE: dict[str, tuple[str, str]]`：`{"ok": ("●", "正常"), "warn": ("▲", "提醒"), "error": ("✕", "異常"), "checking": ("◌", "檢查中")}`
  - `is_dark_mode() -> bool`：讀登錄檔，讀不到回 False。
  - `enable_dpi_awareness() -> None`：在 `tk.Tk()` 前呼叫；失敗靜默。
  - `apply(root) -> dict[str, str]`：有 sv-ttk 就 `sv_ttk.set_theme("dark"|"light")`，沒有就 `clam` + 手動設定 `TFrame/TLabel/TButton/Accent.TButton/TNotebook/TNotebook.Tab/TCombobox/TEntry/Treeview/TProgressbar`；深色時把標題列變暗；回傳目前用的配色 dict。
  - `fonts() -> dict[str, tuple]`：`ui, ui_small, title, summary, log`（log 依序找 `Cascadia Mono`、`Consolas`）。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_palettes_have_same_keys_and_valid_hex():
    assert PALETTE["light"].keys() == PALETTE["dark"].keys()
    assert all(re.fullmatch(r"#[0-9A-Fa-f]{6}", v) for p in PALETTE.values() for v in p.values())

@pytest.mark.parametrize("mode", ["light", "dark"])
def test_text_contrast_at_least_4_5(mode):            # 相對亮度公式，fg/fg_muted 對 bg、surface
    ...

def test_every_state_has_symbol_and_word():
    assert set(STATE_STYLE) == {"ok", "warn", "error", "checking"}

def test_is_dark_mode_reads_registry(monkeypatch): ...  # 假 winreg：0 → True、1 → False、讀不到 → False
def test_theme_without_sv_ttk_falls_back(monkeypatch, tk_root): ...  # 讓 import sv_ttk 失敗 → apply 不丟例外，style.theme_use() == "clam"
```

（`tk_root` fixture：建立 `tk.Tk()`、`withdraw()`；建立失敗就 `pytest.skip`。）

- [ ] **Step 2: 執行，確認失敗** → FAIL
- [ ] **Step 3: 實作 `theme.py`**
- [ ] **Step 4: 執行，確認通過；全部測試 PASS**
- [ ] **Step 5: Commit** — `git commit -m "feat: dashboard theme (Win11 palette, dark mode, DPI), sv-ttk optional"`

---

### Task 3: 狀態分頁 `view_status.py`

**Files:**
- Create: `src/all_ai/view_status.py`
- Test: `tests/test_view_status.py`

**Interfaces:**
- Consumes: `CHECKS`、`run_check`、`summarize`、`start_ollama`、`CheckResult`（Task 1）；`apply`、`fonts`、`STATE_STYLE`、`PALETTE`（Task 2）
- Produces: `class StatusTab: __init__(self, parent, root, colors: dict, on_goto_routing: Callable[[], None], runner=run_check)`；`.frame`；`.recheck()`；`.running: bool`；`.rows: dict[str, Row]`（每列有 `.state`、`.title_text`、`.fix_text`、`.action_button`（無動作時為 None））。

行為：建構時就開始第一次檢查；`recheck()` 在 `running` 時直接 return；每個檢查一個背景執行緒（或 ThreadPoolExecutor，max_workers=4），結果放進 `queue.Queue`，`root.after(100, …)` 取出回填；全部完成後更新總結卡與檢查時間、恢復按鈕。動作按鈕：`start_ollama` → 呼叫後 3 秒自動重檢 ollama 那一列；`copy:` → 放剪貼簿並在該列顯示「已複製，貼到終端機執行」；`goto_routing` → `on_goto_routing()`；`open_pending` → `os.startfile(待決定資料夾)`。

- [ ] **Step 1: 寫失敗的測試**（用假的 `runner` 立即回傳結果；`tk_root` fixture 同 Task 2）

```python
def test_rows_created_for_every_check(tk_root): ...          # len(tab.rows) == len(CHECKS)，初始都是 checking
def test_results_fill_rows_and_summary(tk_root): ...          # 跑完後總結卡文字 == summarize(...) 的文字
def test_ok_row_hides_fix_line(tk_root): ...
def test_action_button_only_when_action(tk_root): ...
def test_recheck_ignored_while_running(tk_root): ...          # runner 卡住（Event 未 set）時連按兩次，runner 呼叫次數 == len(CHECKS)
def test_copy_action_puts_command_on_clipboard(tk_root): ...
```

- [ ] **Step 2: 執行，確認失敗** → FAIL
- [ ] **Step 3: 實作 `view_status.py`**（照「設計規格」的版面）
- [ ] **Step 4: 執行，確認通過；全部測試 PASS**
- [ ] **Step 5: Commit** — `git commit -m "feat: status tab with traffic lights, plain-language fixes and safe one-click actions"`

---

### Task 4: 儀表板整合與三個舊分頁改版

**Files:**
- Modify: `src/all_ai/view.py`（Dashboard：先 `enable_dpi_awareness()`、`theme.apply`；分頁順序與預設分頁；預設不置頂 + 「釘選最上層」勾選框，`--top` 參數取代 `--no-top`（`--no-top` 保留為相容、不做事）；即時三格改用卡片樣式、淡底狀態膠囊、主題 log 色、空狀態文字；即時有工作在跑時頁籤文字加「●」；`view.json` 視窗位置超出螢幕時重設）
- Modify: `src/all_ai/view_tabs.py`（分派表：ttk 元件、`trace_add` 即時顯示「● 尚未儲存」並依 `dirty()` 啟停「儲存」「還原」、群組間距；討論過程：`ttk.PanedWindow` + `ttk.Treeview` 取代兩個 Listbox，選一邊時清掉另一邊的選取，右側 Text 套主題色與標題 tag、空狀態文字）
- Test: `tests/test_view.py`、`tests/test_view_routing.py`（只測邏輯：預設分頁、置頂參數、視窗位置修正函式、dirty 指示）

**Interfaces:**
- Consumes: `StatusTab`（Task 3）、`theme.apply/fonts/PALETTE`（Task 2）
- Produces: `view.fit_geometry(geom: str, screen_w: int, screen_h: int) -> str`（超出就回預設 `"1500x700+60+60"`）；`main(argv)` 支援 `--top`、`--tab {status,live,routing,debates}`（預設 status）。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_fit_geometry_keeps_onscreen_and_resets_offscreen():
    assert fit_geometry("800x600+100+100", 1920, 1080) == "800x600+100+100"
    assert fit_geometry("800x600+3000+100", 1920, 1080) == "1500x700+60+60"

def test_dashboard_defaults_to_status_tab_and_not_topmost(tk_root, tmp_path): ...
def test_top_flag_sets_topmost(tk_root, tmp_path): ...
def test_routing_tab_shows_unsaved_marker_after_edit(tk_root, proj): ...
```

- [ ] **Step 2: 執行，確認失敗** → FAIL
- [ ] **Step 3: 實作**
- [ ] **Step 4: 執行，確認通過；全部測試 PASS；手動開一次儀表板，淺色、深色各截圖一張檢查**（用 `python -m all_ai.view` 啟動）
- [ ] **Step 5: Commit** — `git commit -m "feat: dashboard restyle (Win11 look, status tab first, optional always-on-top)"`

---

### Task 5: 桌面捷徑與文件

**Files:**
- Create: `scripts/make_shortcut.ps1`（UTF-8 BOM）
- Modify: `docs/connect.md`（「看 AI 即時在做什麼」一節：改寫成四個分頁、狀態分頁說明、桌面捷徑、`--top`）、`README.md`（一行）
- Test: `tests/test_scripts.py`（檢查腳本內容：用 `[Environment]::GetFolderPath('Desktop')`、目標是 `pythonw.exe`、參數 `-m all_ai.view`、圖示）

`make_shortcut.ps1`：在桌面建立 `all-ai.lnk`（`WScript.Shell`），Target = `$HOME\.venvs\all-ai\Scripts\pythonw.exe`，Arguments = `-m all_ai.view`，WorkingDirectory = 專案資料夾，Icon = `pythonw.exe,0`（之後可換成專案 .ico），描述「all-ai 狀態與儀表板」。已存在就覆蓋。支援 `-WhatIf`。

- [ ] **Step 1: 寫失敗的測試** → **Step 2: 確認失敗** → **Step 3: 寫腳本與文件** → **Step 4: 全部測試 PASS；`-WhatIf` 試跑** → **Step 5: Commit** — `git commit -m "feat: desktop shortcut for the dashboard; docs"`

---

### Task 6（要使用者同意）：建立捷徑、選用 sv-ttk

- [ ] 問使用者：(1) 在桌面建立 `all-ai` 捷徑？(2) 要不要安裝 `sv-ttk`（從 PyPI 下載，純 Python；不裝也能用，只是外觀少了 Win11 圓角）？
- [ ] 同意後執行，並用 `python -m all_ai.view` 開一次確認；截圖給使用者看。

---

## Self-Review 紀錄

- Spec 對照：狀態分頁 → Task 3；連不到的各種情況 → Task 1 的 `handshake`（啟動失敗／執行環境壞）、`cfg_*`（設定檔）、`login_*`（登入、額度）、`ollama`、`env`；「AI 剛開還在啟動」是那一家自己的狀態，儀表板看不到，改在 `handshake` 列的說明寫「剛開的 AI 等幾秒」；重新檢查 → Task 3；桌面捷徑 → Task 5/6；Gemini 美化 → Task 2/4；不代替使用者重開 AI 或登入 → Global Constraints + Task 1 動作清單。
- 型別一致：`CheckResult`、`run_check`、`summarize`、`start_ollama`、`StatusTab`、`fit_geometry`、`PALETTE`、`STATE_STYLE` 名稱一致。
- 已知限制：sv-ttk 是否支援 Python 3.14 的 Tk 9 是 Gemini 的說法，未查證；所以設計成選用，失敗自動退回 clam。
