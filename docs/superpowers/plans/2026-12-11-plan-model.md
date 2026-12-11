# plan-model：三家共用的「規劃用強模型、執行用一般模型」Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 Claude Code、agy（Gemini）用 `/plan-model`，在 Codex 用 `$plan-model`，三家都走同一套流程：先用強模型和使用者確認目標與計畫，使用者同意後才用一般模型執行。

**Architecture:** all-ai（MCP）負責真正派工與選模型。`routing.yaml` 新增保留鍵 `phases`，把階段（plan / execute / chore）對應到 tier，`ask_*` 加上 `phase` 參數。一份共用的 `skills/plan-model/SKILL.md` 用安裝腳本複製到三家的 skill 資料夾。每月調查多查各家官網對規劃與執行模型的建議，可以提案修改 `phases`。各家原生的模型切換（Claude Code `opusplan`、Codex `plan_mode_reasoning_effort`、agy Orchestrator）放在最後一個任務，要使用者同意才改設定檔。

**Tech Stack:** Python 3.14、FastMCP、PyYAML、pytest、PowerShell

**Spec:** 本對話中使用者已確認的內容（2026-12-11），重點如下：
- Claude Code 和 agy 打 `/plan-model`，Codex 打 `$plan-model`，名稱一樣。
- 規劃階段：先跟使用者確認目標和做法。如果目前這家換不了強模型，就透過 all-ai 用 heavy 等級找強模型規劃。計畫要使用者同意才進下一步。
- 執行階段：使用者同意計畫後，改用一般等級執行；雜事交給 all-ai 的 light 等級或 Ollama。
- 要用哪個模型：從 routing.yaml 讀，那份清單由每月調查依各家官網的推薦更新，skill 裡不會把模型名稱寫死。

## Global Constraints

- 只用訂閱登入；`phases` 不得指向 paid 選項，調查不能改 `paid`。
- skill 內不得出現具體模型名稱（例如 `opus`、`sonnet`、`gpt-`、`gemini-4`、`Orchestrator (`）；一律寫「all-ai 的 phases 表」或「heavy／standard／light」。
- skill 名稱固定 `plan-model`（資料夾名稱與 frontmatter `name` 相同）。
- 改使用者個人設定檔（`~/.claude/settings.json`、`~/.codex/config.toml`）前必須先問，得到同意才改；改之前先備份成 `.bak-plan-model-<日期>`。
- `routing.yaml` 的保留鍵：`changes`、`phases`。任何會逐列處理任務類型的程式碼都要跳過這兩個鍵。
- 被叫的 AI（`ALL_AI_CALLEE=1`）不受影響：仍然只開放 `list_workers`。

## Review Focus

1. **舊版 routing.yaml 沒有 `phases`**：`load_phases()` 要回傳預設值（plan→heavy、execute→standard、chore→light），`ask_*` 帶 `phase` 也照常運作。→ Task 1 `test_load_phases_defaults_when_missing`
2. **儀表板的分派表分頁讀到 `phases`**：不能顯示成任務列或當掉，按儲存後 `phases` 要原樣保留。→ Task 1 `test_save_preserves_phases`、`test_task_rows_skip_reserved_keys`
3. **同時給 `tier` 和 `phase`**：明確的 `tier` 優先，`phase` 只在沒給 `tier` 時才有作用。→ Task 2 `test_explicit_tier_beats_phase`
4. **打錯階段名稱（例如 `planning`）**：要回清楚的錯誤並列出可用的階段，不能默默改用 standard。→ Task 2 `test_unknown_phase_is_an_error`
5. **調查提案把 `phases.plan.tier` 改成不存在的等級**：驗證要擋下，現行設定檔不被改到。→ Task 3 `test_phase_change_with_bad_tier_rejected`

---

### Task 1: routing.yaml 的 `phases` 保留鍵（讀取、驗證、儀表板保留）

**Files:**
- Modify: `config/routing.yaml`（檔尾加上 `phases`）
- Modify: `src/all_ai/config.py`（`RESERVED_KEYS`、`load_phases`；`load_routing` 跳過保留鍵）
- Modify: `src/all_ai/survey.py:46-61`（`validate_routing` 跳過並另外驗證 `phases`）
- Modify: `src/all_ai/view_tabs.py:56`、`src/all_ai/view_routing.py:39-48`（跳過保留鍵）
- Test: `tests/test_routing.py`、`tests/test_survey.py`、`tests/test_view_routing.py`

**Interfaces:**
- Produces:
  - `config.RESERVED_KEYS: frozenset[str] = frozenset({"changes", "phases"})`
  - `config.DEFAULT_PHASES: dict[str, dict] = {"plan": {"tier": "heavy", "reason": "確認目標與計畫"}, "execute": {"tier": "standard", "reason": "照已同意的計畫執行"}, "chore": {"tier": "light", "reason": "摘要、整理等雜事"}}`
  - `config.load_phases(path: Path | None = None) -> dict[str, dict]`：讀 `routing.yaml` 的 `phases`；沒有這個鍵就回 `DEFAULT_PHASES`。
  - `survey.validate_phases(phases: dict) -> None`：每個階段必須有 `tier` 且屬於 `VALID_TIERS`，錯了丟 `SurveyError`。

`config/routing.yaml` 檔尾加入：

```yaml
phases:   # 階段 -> 等級（每月調查可提案修改；ask_* 的 phase 參數用這張表）
  plan:    {tier: heavy,    reason: "確認目標與計畫：用強模型"}
  execute: {tier: standard, reason: "照已同意的計畫執行：用一般模型"}
  chore:   {tier: light,    reason: "摘要、整理等雜事：本地或最便宜的模型"}
```

- [ ] **Step 1: 寫失敗的測試**

```python
# tests/test_routing.py
def test_load_phases_reads_routing_yaml(tmp_path):
    p = tmp_path / "routing.yaml"
    p.write_text("phases:\n  plan: {tier: heavy, reason: x}\n", encoding="utf-8")
    assert load_phases(p)["plan"]["tier"] == "heavy"

def test_load_phases_defaults_when_missing(tmp_path):
    p = tmp_path / "routing.yaml"
    p.write_text("code_impl:\n  primary: {worker: claude, tier: standard, paid: false}\n  backup: {worker: codex, tier: standard, paid: false}\n", encoding="utf-8")
    assert load_phases(p) == DEFAULT_PHASES

def test_load_routing_skips_phases(tmp_path):
    p = tmp_path / "routing.yaml"
    p.write_text(<上面那份 code_impl> + "phases:\n  plan: {tier: heavy}\n", encoding="utf-8")
    assert set(load_routing(p)) == {"code_impl"}

# tests/test_survey.py
def test_routing_with_phases_is_valid():
    data = proposal(); data["phases"] = {"plan": {"tier": "heavy"}}
    validate_routing(data)  # 不丟例外

def test_routing_with_bad_phase_tier_rejected():
    data = proposal(); data["phases"] = {"plan": {"tier": "ultra"}}
    with pytest.raises(SurveyError, match="plan"):
        validate_routing(data)

# tests/test_view_routing.py
def test_save_preserves_phases(proj):
    # proj 的 routing.yaml 先寫入 phases；用 with_edit 改 code_impl 的 worker 後 save
    # 斷言：重新讀檔，phases 與原本完全相同
def test_describe_changes_ignores_phases():
    assert describe_changes({"phases": {"plan": {"tier": "heavy"}}}, {"phases": {"plan": {"tier": "heavy"}}}) == []

def test_task_rows_skip_reserved_keys():
    # 抽出 view_tabs 建立列的迴圈成 view_routing.task_items(routing: dict) -> list[tuple[str, dict]]
    assert [k for k, _ in task_items({"a": {}, "phases": {}, "changes": []})] == ["a"]
```

- [ ] **Step 2: 執行，確認失敗**

Run: `uv run pytest tests/test_routing.py tests/test_survey.py tests/test_view_routing.py -q`
Expected: FAIL（`load_phases`、`task_items` 未定義；`validate_routing` 把 `phases` 當任務類型）

- [ ] **Step 3: 實作**
  - `config.py`：加 `RESERVED_KEYS`、`DEFAULT_PHASES`、`load_phases`；`load_routing` 的條件改成 `if name not in RESERVED_KEYS`。
  - `survey.py`：`validate_routing` 跳過 `RESERVED_KEYS`；有 `phases` 時呼叫 `validate_phases`。
  - `view_routing.py`：加 `task_items(routing) -> list[tuple[str, dict]]`（跳過 `RESERVED_KEYS`）；`describe_changes` 改用它。
  - `view_tabs.py:56`：改成 `for task, v in view_routing.task_items(self.routing):`。`save()` 寫回整份 dict，`phases` 自然保留。
  - `config/routing.yaml` 加上 `phases` 區塊。

- [ ] **Step 4: 執行，確認通過（含全部舊測試）**

Run: `uv run pytest -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add config/routing.yaml src/all_ai/config.py src/all_ai/survey.py src/all_ai/view_routing.py src/all_ai/view_tabs.py tests/
git commit -m "feat: phases table in routing.yaml (plan/execute/chore -> tier)"
```

---

### Task 2: `ask_*` 的 `phase` 參數，`list_workers` 回傳 phases

**Files:**
- Modify: `src/all_ai/routing.py`（`tier_for_phase`）
- Modify: `src/all_ai/server.py:72-117`（`_dispatch` 與 `ask_claude`/`ask_codex`/`ask_gemini`）、`server.py:299-314`（`list_workers`）
- Test: `tests/test_routing.py`、`tests/test_server.py`

**Interfaces:**
- Consumes: `config.load_phases()`（Task 1）
- Produces:
  - `routing.tier_for_phase(phase: str | None, tier: str | None) -> str | None`：`tier` 有值就回 `tier`；`phase` 為 None 回 None；否則回 `load_phases()[phase]["tier"]`；查不到丟 `RoutingError("未知的階段 xxx，可用：chore, execute, plan")`。
  - `ask_claude / ask_codex / ask_gemini(..., phase: str | None = None)`：放在 `tier` 後面。`_dispatch` 先 `tier = tier_for_phase(phase, tier)` 再呼叫 `resolve`。紀錄 meta 加 `"phase": phase`。
  - `list_workers()` 回傳多一個鍵 `"phases": load_phases()`。

docstring 各加一句：「phase 可填 plan（規劃，用強模型）、execute（執行，一般模型）、chore（雜事，最便宜）；有給 tier 時以 tier 為準。」

- [ ] **Step 1: 寫失敗的測試**

```python
# tests/test_routing.py
def test_phase_plan_maps_to_heavy(monkeypatch):
    monkeypatch.setattr(routing, "load_phases", lambda: DEFAULT_PHASES)
    assert tier_for_phase("plan", None) == "heavy"

def test_explicit_tier_beats_phase(monkeypatch):
    monkeypatch.setattr(routing, "load_phases", lambda: DEFAULT_PHASES)
    assert tier_for_phase("plan", "light") == "light"

def test_unknown_phase_is_an_error(monkeypatch):
    monkeypatch.setattr(routing, "load_phases", lambda: DEFAULT_PHASES)
    with pytest.raises(RoutingError, match="planning.*chore, execute, plan"):
        tier_for_phase("planning", None)

# tests/test_server.py（沿用現有 fake worker / job manager 的 fixture）
async def test_ask_claude_phase_plan_uses_heavy_model(...):
    r = await ask_claude("x", workdir=str(tmp), phase="plan", allow_write=False)
    assert r["model"] == load_models()["claude"]["heavy"]

async def test_ask_with_unknown_phase_fails_cleanly(...):
    r = await ask_codex("x", workdir=str(tmp), phase="planning")
    assert r["status"] == "failed" and "planning" in r["error"]

async def test_list_workers_includes_phases(...):
    assert "plan" in (await list_workers())["phases"]

async def test_callee_still_refused_with_phase(monkeypatch, ...):
    monkeypatch.setenv("ALL_AI_CALLEE", "1")
    assert (await ask_gemini("x", workdir=str(tmp), phase="plan")) == REFUSED
```

- [ ] **Step 2: 執行，確認失敗**

Run: `uv run pytest tests/test_routing.py tests/test_server.py -q`
Expected: FAIL（`tier_for_phase` 未定義、`phase` 不是合法參數）

- [ ] **Step 3: 實作** `tier_for_phase`；`_dispatch` 多收一個 `phase`，`RoutingError` 照現有方式轉成 `_fail`；三個 `ask_*` 加參數與 docstring；`list_workers` 加 `phases`。

- [ ] **Step 4: 執行，確認通過**

Run: `uv run pytest -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add src/all_ai/routing.py src/all_ai/server.py tests/
git commit -m "feat: phase parameter on ask_* (plan/execute/chore), list_workers shows phases"
```

---

### Task 3: 每月調查加查各家官網的規劃與執行模型建議，可提案修改 phases

**Files:**
- Modify: `src/all_ai/survey.py:64-79`（`validate_proposal`）、`133-157`（`build_survey_prompt`）、`202-229`（`apply_decisions`）
- Test: `tests/test_survey.py`

**Interfaces:**
- Consumes: `validate_phases`、`load_phases`（Task 1）
- Produces: 調查提案的 change 可以是 `{"task_type": "phases", "field": "<階段>.tier" 或 "<階段>.reason", ...}`。其他 field 一律拒絕。

prompt 加一段（第 1 點之後）：

```
1b. 查 Anthropic、OpenAI、Google 官網對「規劃／確認目標」與「執行」各推薦什麼模型或設定
   （例如 Claude Code 的 opusplan、Codex 的 plan_mode_reasoning_effort、Antigravity 的 Orchestrator）。
   報告裡要附官網連結。若建議改變 phases（plan/execute/chore 對應的 tier），在 changes 用
   task_type: phases、field: "plan.tier" 這種寫法提出。
```

並把 `【現行階段表 phases】` 與 `load_phases()` 的 yaml 放進 prompt。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_build_prompt_mentions_phases_and_official_sites():
    p = build_survey_prompt({}, {}, {}, "2026-12", phases=DEFAULT_PHASES)
    assert "phases" in p and "官網" in p and "plan.tier" in p

def test_phase_change_accepted_and_applied(tmp_repo):
    # 提案 changes = [{id: c1, task_type: phases, field: plan.tier, old: heavy, new: standard, reason: r}]
    apply_decisions(["c1"], tmp_repo, push=False)
    assert load_phases(tmp_repo / "config" / "routing.yaml")["plan"]["tier"] == "standard"

def test_phase_change_with_bad_tier_rejected(tmp_repo):
    # new: "ultra" -> SurveyError，routing.yaml 內容不變
def test_phase_change_on_unknown_field_rejected(tmp_path):
    # field: "plan.worker" -> SurveyError
```

- [ ] **Step 2: 執行，確認失敗**

Run: `uv run pytest tests/test_survey.py -q`
Expected: FAIL

- [ ] **Step 3: 實作** `build_survey_prompt(..., phases: dict | None = None)`（`main` 傳入 `load_phases()`）；`validate_proposal` 遇到 `task_type == "phases"` 時改檢查 `<階段>.tier|reason`；`apply_decisions` 對 phases 的 change 用 `_set_path(routing["phases"], field, new)`（沒有 `phases` 就先放入 `DEFAULT_PHASES` 的複本），寫檔前照舊跑 `validate_routing`。

- [ ] **Step 4: 執行，確認通過**

Run: `uv run pytest -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add src/all_ai/survey.py tests/test_survey.py
git commit -m "feat: monthly survey checks vendors' plan/execute model advice and can propose phases changes"
```

---

### Task 4: 共用的 `plan-model` skill 與安裝腳本

**Files:**
- Create: `skills/plan-model/SKILL.md`
- Create: `scripts/install_skills.ps1`
- Test: `tests/test_skill_plan_model.py`
- Modify: `docs/connect.md`（新增「/plan-model」一節）、`README.md`（一行說明）

**Interfaces:**
- Consumes: `list_workers()["phases"]`、`ask_*(..., phase=...)`（Task 2）
- Produces: 安裝後的三個位置：`~/.claude/skills/plan-model/`、`~/.gemini/skills/plan-model/`、`~/.agents/skills/plan-model/`（Codex 的使用者層 skill 資料夾）。

`SKILL.md` frontmatter（不加 `model:`，避免把模型寫死；Claude Code 的模型切換靠 Task 5 的 opusplan 搭配計畫模式）：

```yaml
---
name: plan-model
description: 使用者打 /plan-model 或 $plan-model 時使用。先用強模型確認目標與計畫，使用者同意後才用一般模型執行，雜事交給最便宜的模型。適用 Claude Code、Codex、Antigravity（agy）。
---
```

正文要寫的規則（中文，三家共用，依「目前是哪一家」分支）：
1. 先呼叫 all-ai 的 `list_workers`，讀 `phases` 表；讀不到就說明 all-ai 沒連上，請使用者稍等或重開，不要自己猜模型。
2. **規劃階段**：
   - Claude Code：呼叫進入計畫模式的工具（EnterPlanMode）；設定為 opusplan 時這段會自動用強模型。
   - agy：若目前模型不是 Orchestrator，提醒使用者用 `/model` 選 Orchestrator（選一次會保留）。
   - Codex：請使用者切到計畫模式（設定了 `plan_mode_reasoning_effort` 時會自動提高思考強度）。
   - 若目前這家換不了強模型，把「整理目標、提出計畫草稿」交給 all-ai，`phase="plan"`、`allow_write=False`，workdir 指到只放相關檔案的資料夾。
   - 和使用者一來一往確認目標與做法，最後列出計畫，**明確問是否同意**；沒有同意不進入執行。
3. **執行階段**（使用者同意後）：離開計畫模式；自己執行或用 all-ai `phase="execute"`；摘要、整理、翻譯用 `ask_ollama` 或 `phase="chore"`。
4. 不寫任何具體模型名稱；要說明用哪個模型時，引用 `phases` 表與 `list_workers` 的結果。
5. 被叫的 worker（看到 all-ai 只剩 `list_workers`）不要執行這個 skill 的派工部分。

`scripts/install_skills.ps1`：把 `skills/*` 每個資料夾複製到上面三個位置（`Copy-Item -Recurse -Force`），目標資料夾不存在就建立，最後列出複製了哪些。支援 `-WhatIf` 只列不做。

- [ ] **Step 1: 寫失敗的測試**

```python
# tests/test_skill_plan_model.py
SKILL = PROJECT_DIR / "skills" / "plan-model" / "SKILL.md"

def test_skill_frontmatter_name_matches_folder():
    fm = yaml.safe_load(SKILL.read_text(encoding="utf-8").split("---")[1])
    assert fm["name"] == "plan-model" and "description" in fm and "model" not in fm

@pytest.mark.parametrize("word", ["opus", "sonnet", "haiku", "gpt-", "gemini-4", "hydrogen", "neon", "carbon"])
def test_skill_names_no_specific_model(word):
    assert word not in SKILL.read_text(encoding="utf-8").lower()

def test_skill_mentions_all_three_hosts_and_approval():
    t = SKILL.read_text(encoding="utf-8")
    for s in ("Claude Code", "Codex", "agy", "phase=\"plan\"", "同意"):
        assert s in t
```

- [ ] **Step 2: 執行，確認失敗**

Run: `uv run pytest tests/test_skill_plan_model.py -q`
Expected: FAIL（檔案不存在）

- [ ] **Step 3: 寫 `SKILL.md`、`install_skills.ps1`，更新 `docs/connect.md`、`README.md`**

- [ ] **Step 4: 驗證**

Run: `uv run pytest -q`
Expected: 全部 PASS

Run: `powershell -File scripts/install_skills.ps1 -WhatIf`
Expected: 列出三個目標位置，沒有實際複製

- [ ] **Step 5: Commit**

```bash
git add skills/ scripts/install_skills.ps1 tests/test_skill_plan_model.py docs/connect.md README.md
git commit -m "feat: shared plan-model skill for Claude Code, agy and Codex, with installer"
```

---

### Task 5: 安裝 skill，並設定三家原生的模型切換（要使用者逐項同意）

**Files（都在專案外，屬於使用者個人設定）：**
- `~/.claude/skills/plan-model/`、`~/.gemini/skills/plan-model/`、`~/.agents/skills/plan-model/`（執行 `install_skills.ps1`）
- `~/.claude/settings.json`：`"model": "opusplan"`
- `~/.codex/config.toml`：最上層加 `plan_mode_reasoning_effort = "high"`（保留現有的 `model_reasoning_effort = "low"`）
- agy：由使用者在 agy 裡打 `/model` 選 Orchestrator 一次（官方說明這個選擇會保留）；不改檔案

- [ ] **Step 1: 問使用者**，逐項列出上面四項，取得同意（可以只同意其中幾項）。
- [ ] **Step 2: 備份**，把要改的兩個設定檔各複製成 `.bak-plan-model-20261211`。
- [ ] **Step 3: 套用使用者同意的項目**，並執行 `scripts/install_skills.ps1`。
- [ ] **Step 4: 驗證**
  - Claude Code：開新對話，輸入 `/` 看得到 `plan-model`；`/model` 顯示 opusplan。
  - agy：開新對話（或 `/skills reload`），輸入 `/` 看得到 `plan-model`。
  - Codex：開新對話，輸入 `$` 看得到 `plan-model`；`codex doctor` 沒有設定錯誤。
  - 在任一家呼叫 all-ai 的 `list_workers`，回傳結果裡有 `phases`。
- [ ] **Step 5: 回報**：哪些項目已套用、哪些使用者選擇不套用、備份檔放在哪裡。專案外的檔案不 commit。

---

## Self-Review 紀錄

- Spec 對照：觸發方式 → Task 4/5；規劃階段用強模型、換不了就透過 all-ai 用 heavy → Task 2 + Task 4 第 2 點；同意才執行 → Task 4 第 2 點；執行用一般、雜事用 light 或 Ollama → Task 2 + Task 4 第 3 點；模型從 routing.yaml 讀、不寫死 → Task 1/2 + Task 4 的測試；每月調查依官網更新 → Task 3。
- 型別一致：`load_phases`、`DEFAULT_PHASES`、`RESERVED_KEYS`、`tier_for_phase`、`task_items`、`validate_phases` 在各任務中的名稱一致。
- 尚未確認：agy 有沒有可以寫進設定檔的「預設模型」鍵，所以 Task 5 改由使用者自己用 `/model` 選一次。
