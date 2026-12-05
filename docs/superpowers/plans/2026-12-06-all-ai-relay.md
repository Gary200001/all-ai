# All-AI Relay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local Python MCP server ("呼叫站") that lets whichever AI the user picks as the brain (Claude Code, Codex, Gemini CLI, Grok Bot) dispatch work to Claude, Codex, Gemini and Ollama. It also runs structured debates between AIs and keeps a monthly, user-approved task routing table.

**Architecture:** A stdio MCP server built on FastMCP. Each worker is launched as a background subprocess of its existing CLI, using the user's subscription login with API keys scrubbed from the environment. Ollama is called over local HTTP. A job manager returns results within 45 s or hands back a job id. Every call is logged to `%LOCALAPPDATA%\ai-relay\logs`. A routing table (`config/routing.yaml`) picks the AI and model per task type. A monthly scheduled survey proposes changes, which the user approves item by item.

**Tech Stack:** Python 3.14 (via `uv`), `mcp` (FastMCP), `httpx`, `pyyaml`, `pytest`, `pytest-asyncio`, `respx`.

**Spec:** `docs/superpowers/specs/2026-12-06-ai-relay-design.md`

## Global Constraints

- Windows 11. The project lives at `<專案資料夾>`, a path with non-ASCII characters and inside Google Drive. All subprocess I/O uses UTF-8 (`encoding="utf-8", errors="replace"`).
- **No paid usage, ever.** Scrub `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY`, `CODEX_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `XAI_API_KEY` from every worker env. A worker that reports quota, billing or credits stops with status `quota_exhausted`; there is no fallback. Routing entries with `paid: true` are never used.
- Workers never load the relay or any other MCP server. They get env `ALL_AI_CALLEE=1`; when that is set, the relay refuses every tool except `list_workers`.
- Workers write only inside `workdir`. Delete and install commands are blocked. Changes are audited by snapshot diff afterwards (best effort, as the user chose).
- `workdir` must exist and must not be a drive root, the user home, or anything under `C:\Windows` or `C:\Program Files*`.
- Timeouts: job hard limit 600 s; a tool waits at most 45 s before returning a job id.
- One job at a time per worker; different workers run in parallel.
- Ollama default model is `qwen-tw:latest`. File input is limited to 200 KB in total per call.
- Snapshot diff skips `.git`, `node_modules`, `__pycache__`, `.venv`, and caps at 5000 files.
- Debate: 2–3 participants (default `codex`, `claude`), `max_rounds` defaults to 2 with a cap of 4, read-only throughout.
- Logs live in `%LOCALAPPDATA%\ai-relay\logs\` (`calls.jsonl` and `calls.md`), never on Drive.
- Tiers are `light`, `standard` (default) and `heavy`. Escalation is the brain's decision only; the relay never auto-retries.

## Review Focus

1. **Non-ASCII and space-containing paths** (`G:\範例資料夾\...`) passed as `workdir` and file paths: argv and output must survive intact. Tested in Task 5.
2. **CLI missing or not logged in:** return a clear `unavailable` result naming the worker, not a stack trace. Tested in Tasks 7 and 8.
3. **Ollama service down:** `ask_ollama` and debate summarising return a clear error ("Ollama 服務沒有回應"). Tested in Task 6.
4. **Cancel or timeout of a job:** the whole child process tree is killed on Windows, not just the parent. Tested in Task 7.
5. **Huge worker output:** the text returned to the brain is truncated to 20 000 characters with a note, and the full text goes to the log. Tested in Task 7.

---

## File Structure

```
AI串聯/
  pyproject.toml
  config/models.yaml          # tier → model per worker
  config/routing.yaml         # task_type → primary/backup choice (approved)
  src/all_ai/
    config.py                 # load yaml, paths
    routing.py                # resolve (worker, model) from task_type / tier / model
    safety.py                 # workdir validation, env scrub, callee guard, blocked commands
    snapshot.py               # before/after file diff
    logbook.py                # jsonl + md log
    workers.py                # argv builders for claude/codex/gemini + output parsing
    ollama.py                 # HTTP client, file reading
    jobs.py                   # async job manager, locks, timeouts, process-tree kill
    debate.py                 # debate engine
    survey.py                 # monthly survey + apply decisions
    server.py                 # FastMCP tools (entry point)
  scripts/register_survey_task.ps1
  docs/connect.md             # how to attach each brain
  tests/...
```

---

### Task 1: Project scaffold, config and routing

**Files:**
- Create: `pyproject.toml`, `config/models.yaml`, `config/routing.yaml`, `src/all_ai/__init__.py`, `src/all_ai/config.py`, `src/all_ai/routing.py`, `.gitignore`
- Test: `tests/test_routing.py`

**Interfaces:**
- Produces:
  - `config.PROJECT_DIR: Path`, `config.LOG_DIR: Path` (`%LOCALAPPDATA%/ai-relay/logs`)
  - `config.load_models() -> dict[str, dict[str, str]]`, shaped like `{"claude": {"light": "haiku", "standard": "sonnet", "heavy": "opus"}, ...}`
  - `config.load_routing(path=None) -> dict[str, RouteEntry]`
  - `routing.RouteEntry(worker: str, model: str | None, tier: str, reason: str, paid: bool)` (dataclass), with `primary` and `backup` per task type
  - `routing.resolve(worker: str | None, task_type: str | None, tier: str | None, model: str | None) -> tuple[str, str | None]`. It returns `(worker, model)`. Precedence: explicit model, then routing primary for the task type (or backup when primary is `paid`), then the tier map. It raises `RoutingError` when nothing non-paid fits.

- [ ] **Step 1:** Run `uv init --package --name all-ai` in the project root. Add dependencies `mcp httpx pyyaml` and dev dependencies `pytest pytest-asyncio respx`. Set `[project.scripts] all-ai = "all_ai.server:main"` and `all-ai-survey = "all_ai.survey:main"`.
- [ ] **Step 2:** Write `config/models.yaml`.
  - `claude: {light: haiku, standard: sonnet, heavy: opus}`
  - `ollama: {light: "qwen-tw:latest"}`
  - Fill in the Codex and Gemini entries with the current model names, found by running `codex --help` and `gemini --help` and checking each vendor's docs. Leave a `# verified YYYY-MM-DD` comment.
- [ ] **Step 3:** Write `config/routing.yaml`. It covers these task types: `figure_critique`, `code_impl`, `debugging`, `ideation`, `long_reading`, `academic_writing`, `summarize_translate`, `data_tidy`. Each has `primary` and `backup` entries with `{worker, model or null, tier, reason, paid}`. The initial values come from the spec's division of work: Codex for ideation, Claude for implementation, Gemini for long reading, and Ollama for summarising and translating.
- [ ] **Step 4: Write failing tests**

```python
def test_explicit_model_wins(routing_fixture):
    assert resolve("claude", "code_impl", "light", "opus") == ("claude", "opus")

def test_task_type_uses_primary(routing_fixture):
    assert resolve(None, "summarize_translate", None, None) == ("ollama", "qwen-tw:latest")

def test_paid_primary_falls_to_backup(routing_with_paid_primary):
    w, m = resolve(None, "ideation", None, None)
    assert (w, m) == routing_with_paid_primary["ideation"].backup_pair

def test_unknown_task_type_uses_tier():
    assert resolve("claude", "nope", "heavy", None) == ("claude", "opus")

def test_default_tier_is_standard():
    assert resolve("claude", None, None, None) == ("claude", "sonnet")

def test_all_paid_raises(routing_all_paid):
    with pytest.raises(RoutingError):
        resolve(None, "ideation", None, None)
```

- [ ] **Step 5:** Run `uv run pytest tests/test_routing.py -v`. Expected: FAIL (import error).
- [ ] **Step 6:** Implement `config.py` and `routing.py` to the interfaces above.
- [ ] **Step 7:** Run `uv run pytest tests/test_routing.py -v`. Expected: PASS.
- [ ] **Step 8:** Commit with `feat: scaffold project, model and routing config`.

---

### Task 2: Safety rules

**Files:**
- Create: `src/all_ai/safety.py`
- Test: `tests/test_safety.py`

**Interfaces:**
- Produces:
  - `validate_workdir(path: str) -> Path`. It raises `SafetyError` with a Chinese message when the path is missing, a drive root, the home dir, or under `C:\Windows` / `C:\Program Files*`.
  - `scrub_env(base: dict[str, str]) -> dict[str, str]`. It returns a copy without the 7 key variables listed in Global Constraints, plus `ALL_AI_CALLEE="1"`.
  - `is_callee() -> bool`, which reads `os.environ`.
  - `BLOCKED_COMMAND_PATTERNS: list[str]` covers rm, del, rd, rmdir, Remove-Item, pip install, uv add, uv pip install, npm install, npm i, pnpm add, yarn add, winget, choco and scoop.
  - `looks_like_quota_error(text: str) -> bool`

- [ ] **Step 1: Write failing tests**

```python
def test_rejects_drive_root():
    with pytest.raises(SafetyError): validate_workdir("G:\\")
def test_rejects_home():
    with pytest.raises(SafetyError): validate_workdir(str(Path.home()))
def test_rejects_windows_dir():
    with pytest.raises(SafetyError): validate_workdir("C:\\Windows\\Temp")
def test_rejects_missing(tmp_path):
    with pytest.raises(SafetyError): validate_workdir(str(tmp_path / "nope"))
def test_accepts_unicode_dir(tmp_path):
    d = tmp_path / "我的 雲端"; d.mkdir()
    assert validate_workdir(str(d)) == d.resolve()
def test_scrub_removes_keys_and_marks_callee():
    env = scrub_env({"OPENAI_API_KEY": "x", "XAI_API_KEY": "y", "PATH": "p"})
    assert "OPENAI_API_KEY" not in env and "XAI_API_KEY" not in env
    assert env["PATH"] == "p" and env["ALL_AI_CALLEE"] == "1"
@pytest.mark.parametrize("t", ["You've hit your usage limit", "insufficient credits", "billing required", "quota exceeded"])
def test_quota_detect(t): assert looks_like_quota_error(t)
def test_quota_no_false_positive(): assert not looks_like_quota_error("refactored the quota module tests")
```

- [ ] **Step 2:** Run `uv run pytest tests/test_safety.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `safety.py`. Quota detection uses phrase-level regexes (`usage limit`, `insufficient (credits|quota)`, `billing`, `quota exceeded`, `rate limit`, `upgrade (your )?plan`), not bare keywords.
- [ ] **Step 4:** Run `uv run pytest tests/test_safety.py -v`. Expected: PASS.
- [ ] **Step 5:** Commit with `feat: add safety rules`.

---

### Task 3: Snapshot diff and logbook

**Files:**
- Create: `src/all_ai/snapshot.py`, `src/all_ai/logbook.py`
- Test: `tests/test_snapshot.py`, `tests/test_logbook.py`

**Interfaces:**
- Produces:
  - `snapshot.take(root: Path, limit: int = 5000) -> Snapshot | None`. It returns `None` when the file count exceeds the limit. `Snapshot` maps relative path to `(mtime_ns, size)`.
  - `snapshot.diff(before: Snapshot | None, after: Snapshot | None) -> dict` with keys `added`, `modified`, `deleted` (lists) or `{"too_many": True}`, plus `"note": "雲端同步可能造成誤報，僅供參考"`.
  - `logbook.CallRecord` (dataclass): `ts`, `brain`, `worker`, `model`, `tier`, `task_type`, `workdir`, `task`, `status`, `result_full`, `result_summary`, `changes`, `seconds`, `extra: dict`.
  - `logbook.write(rec: CallRecord, log_dir: Path = LOG_DIR) -> None` appends one JSON line to `calls.jsonl` and a readable block to `calls.md`.

- [ ] **Step 1: Write failing tests**

```python
def test_diff_detects_add_modify_delete(tmp_path): ...  # create a, b; snapshot; modify a, delete b, add c
    assert d["added"] == ["c.txt"] and d["modified"] == ["a.txt"] and d["deleted"] == ["b.txt"]
def test_skips_ignored_dirs(tmp_path):  # file under .git and node_modules not in snapshot
def test_over_limit_returns_too_many(tmp_path):
    assert diff(take(tmp_path, limit=3), take(tmp_path, limit=3)) == {"too_many": True, "note": ANY}
def test_log_appends_jsonl_and_md(tmp_path):
    write(rec, tmp_path); write(rec, tmp_path)
    assert len((tmp_path/"calls.jsonl").read_text("utf-8").splitlines()) == 2
    assert "範例資料夾" in (tmp_path/"calls.md").read_text("utf-8")
```

- [ ] **Step 2:** Run `uv run pytest tests/test_snapshot.py tests/test_logbook.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement both modules. The logbook creates `log_dir` if needed and writes UTF-8.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit with `feat: add snapshot diff and logbook`.

---

### Task 4: Worker command builders

**Files:**
- Create: `src/all_ai/workers.py`, `config/empty_mcp.json` (`{"mcpServers": {}}`)
- Test: `tests/test_workers.py`

**Interfaces:**
- Consumes: `safety.BLOCKED_COMMAND_PATTERNS`
- Produces:
  - `WorkerCall(worker: str, task: str, workdir: Path, model: str | None, allow_write: bool, images: list[Path])` (dataclass)
  - `build_argv(call: WorkerCall, out_file: Path) -> list[str]`
  - `parse_output(worker: str, stdout: str, out_file: Path) -> str`, which returns only the final answer
  - `WORKERS = ("claude", "codex", "gemini")`

Flag mapping. The implementer checks every flag against the installed CLI's `--help` and adjusts it here, keeping the tests' intent.

| | write | read-only | no MCP | final answer |
|---|---|---|---|---|
| claude | `-p`, `--permission-mode acceptEdits`, `--disallowedTools` with `Bash(<pattern>:*)` per blocked pattern | `--allowedTools Read Glob Grep`, plus disallow `Edit Write Bash` | `--strict-mcp-config --mcp-config config/empty_mcp.json` | `--output-format json` → `.result` |
| codex | `exec -C <wd> -s workspace-write --skip-git-repo-check` | `-s read-only` | `-c mcp_servers={}` | `-o <out_file>` |
| gemini | `-p`, `--approval-mode auto_edit` | `--approval-mode plan` | `--allowed-mcp-server-names` with no allowed server (verify the flag) | `-o json` → `.response` |

Images: Codex uses `-i <path>` per image. Claude and Gemini get the paths in the prompt text (Gemini uses `@<path>`). `model` adds `--model` / `-m` only when not None. The cwd is always `workdir`, set by the job runner, not by argv.

- [ ] **Step 1: Write failing tests**

```python
def test_claude_write_blocks_delete_and_install(tmp_path):
    argv = build_argv(WorkerCall("claude","t",tmp_path,"sonnet",True,[]), tmp_path/"o")
    joined = " ".join(argv)
    assert "--strict-mcp-config" in argv and "Bash(rm:*)" in joined and "Bash(pip install:*)" in joined
    assert argv[argv.index("--model")+1] == "sonnet"
def test_claude_readonly_disallows_edit(tmp_path): ...
    assert "Edit" in argv[argv.index("--disallowedTools")+1:]
def test_codex_readonly_sandbox(tmp_path):
    argv = build_argv(WorkerCall("codex","t",tmp_path,None,False,[]), tmp_path/"o")
    assert argv[argv.index("-s")+1] == "read-only" and "-m" not in argv
def test_codex_images(tmp_path):
    assert argv.count("-i") == 2
def test_gemini_plan_when_readonly(tmp_path):
    assert argv[argv.index("--approval-mode")+1] == "plan"
def test_unicode_workdir_preserved():
    wd = Path("G:/範例資料夾/專案")
    assert str(wd) in build_argv(WorkerCall("codex","t",wd,None,True,[]), Path("o"))
def test_parse_claude_json():
    assert parse_output("claude", '{"result":"完成"}', Path("x")) == "完成"
def test_parse_codex_reads_out_file(tmp_path):
    (tmp_path/"o").write_text("答案", "utf-8"); assert parse_output("codex", "noise", tmp_path/"o") == "答案"
```

- [ ] **Step 2:** Run `uv run pytest tests/test_workers.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `workers.py` to the table.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit with `feat: add worker command builders`.

---

### Task 5: Ollama client

**Files:**
- Create: `src/all_ai/ollama.py`
- Test: `tests/test_ollama.py`

**Interfaces:**
- Produces:
  - `OLLAMA_URL = "http://127.0.0.1:11434"`
  - `async ask(task: str, text: str | None = None, files: list[Path] | None = None, images: list[Path] | None = None, model: str = "qwen-tw:latest", json_mode: bool = False) -> str`. It uses `POST /api/chat`, `stream: false` and `format: "json"` when `json_mode`, with images base64-encoded.
  - `read_files(files: list[Path], workdir: Path, limit: int = 200_000) -> list[str]`. It reads UTF-8 files under `workdir` only (raising `SafetyError` otherwise) and returns chunks of at most `limit` bytes each.
  - `async summarize_chunks(task, chunks, model) -> str`. It summarises each chunk, then summarises the summaries (map-reduce) when there is more than one chunk.
  - `async list_models() -> list[str]`
  - `OllamaDown(Exception)` carries the message `"Ollama 服務沒有回應，請確認 Ollama 已開啟"`.

- [ ] **Step 1: Write failing tests** (respx mocks the HTTP layer)

```python
async def test_ask_returns_message(respx_mock): ... assert await ask("摘要", text="x") == "好"
async def test_down_raises_clear_error(respx_mock):  # ConnectError
    with pytest.raises(OllamaDown, match="Ollama 服務沒有回應"): await ask("t", text="x")
def test_read_files_rejects_outside_workdir(tmp_path):
    with pytest.raises(SafetyError): read_files([Path("C:/Windows/win.ini")], tmp_path)
def test_read_files_chunks_over_limit(tmp_path):
    f = tmp_path/"big.txt"; f.write_text("字"*100_000, "utf-8")  # 300 KB
    assert len(read_files([f], tmp_path, limit=200_000)) == 2
async def test_json_mode_sets_format(respx_mock): ... assert sent["format"] == "json"
```

- [ ] **Step 2:** Run `uv run pytest tests/test_ollama.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `ollama.py` with `httpx.AsyncClient` and a 300 s read timeout.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit with `feat: add Ollama client`.

---

### Task 6: Job manager

**Files:**
- Create: `src/all_ai/jobs.py`
- Test: `tests/test_jobs.py`, `tests/fake_cli.py` (a tiny script that sleeps, prints, or spawns a grandchild, driven by argv)

**Interfaces:**
- Consumes: `workers.build_argv`, `workers.parse_output`, `safety.scrub_env`, `safety.looks_like_quota_error`, `snapshot.take/diff`, `logbook.write`
- Produces:
  - `JobResult` (dataclass): `job_id`, `status` (one of `running`, `done`, `failed`, `timeout`, `cancelled`, `quota_exhausted`, `unavailable`), `worker`, `model`, `answer` (≤ 20 000 chars, with `"…(已截斷，完整內容見紀錄檔)"` appended when cut), `changes`, `seconds`, `error`
  - `class JobManager`:
    - `__init__(self, wait_s=45, hard_timeout_s=600, argv_builder=build_argv)`
    - `async submit(self, call: WorkerCall, meta: dict) -> JobResult`. It waits up to `wait_s` and returns a `running` result with `job_id` if not done.
    - `async get_result(self, job_id: str, wait_s: float = 45) -> JobResult`
    - `async cancel(self, job_id: str) -> JobResult`
  - One `asyncio.Lock` per worker name. The child is started with `CREATE_NEW_PROCESS_GROUP`. A kill uses `taskkill /T /F /PID` so the whole tree dies.
  - A missing executable (`FileNotFoundError`) gives status `unavailable` with the error `"找不到 <worker> 指令，請確認已安裝並登入"`.
  - On a non-zero exit, check `looks_like_quota_error(stdout+stderr)` and return `quota_exhausted` with no retry.
  - A snapshot is taken before and after; every final state is logged once.

- [ ] **Step 1: Write failing tests** (inject `argv_builder` that runs `tests/fake_cli.py`)

```python
async def test_fast_job_returns_done(mgr): r = await mgr.submit(call("echo:完成"), {}); assert r.status=="done" and r.answer=="完成"
async def test_slow_job_returns_running_then_done(): m = JobManager(wait_s=0.2); r = await m.submit(call("sleep:1"), {})
    assert r.status == "running"; assert (await m.get_result(r.job_id, wait_s=3)).status == "done"
async def test_hard_timeout_kills_tree(): m = JobManager(wait_s=5, hard_timeout_s=1)
    r = await m.submit(call("grandchild_sleep:30"), {}); assert r.status == "timeout"; assert not grandchild_alive()
async def test_cancel_kills_tree(): ... assert (await m.cancel(r.job_id)).status == "cancelled" and not grandchild_alive()
async def test_same_worker_serialised(): two claude jobs of 0.5 s take ≥ 1.0 s; claude + codex take < 0.9 s
async def test_quota_error_no_retry(): r = ...("fail:You've hit your usage limit"); assert r.status=="quota_exhausted"; assert runs==1
async def test_missing_cli_unavailable(): argv_builder returns ["no_such_exe_xyz"]; assert r.status=="unavailable" and "找不到" in r.error
async def test_long_output_truncated(): r = ...("echo_n:50000"); assert len(r.answer) <= 20_100 and "已截斷" in r.answer
async def test_env_scrubbed(monkeypatch): monkeypatch.setenv("OPENAI_API_KEY","x"); fake prints env → answer lacks OPENAI_API_KEY and has ALL_AI_CALLEE=1
```

- [ ] **Step 2:** Run `uv run pytest tests/test_jobs.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `jobs.py`.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit with `feat: add job manager`.

---

### Task 7: MCP server tools

**Files:**
- Create: `src/all_ai/server.py`
- Test: `tests/test_server.py`

**Interfaces:**
- Consumes: everything above.
- Produces these FastMCP tools. The docstrings carry the spec 6.6 selection rules, in Chinese, because they are what the brain reads.
  - `ask_claude` / `ask_codex` / `ask_gemini(task: str, workdir: str, task_type: str | None = None, tier: str | None = None, model: str | None = None, allow_write: bool = True, images: list[str] | None = None) -> dict` (a JobResult as a dict)
  - `ask_ollama(task: str, text: str | None = None, files: list[str] | None = None, workdir: str | None = None, images: list[str] | None = None, model: str | None = None) -> dict`. `files` requires `workdir`.
  - `get_result(job_id: str) -> dict`, `cancel(job_id: str) -> dict`
  - `list_workers() -> dict`, which returns:
    - `workers`: per-worker availability, where `available: false` comes with a `reason`
    - `routing`: the table
    - `rules`: the six selection rules
    - `pending_survey`: the path of an unapproved proposal, or null
  - Availability check: the executable is on PATH, and the CLI's auth status shows a subscription login, not an API key. The implementer picks each CLI's status command (for example `claude auth status`, `codex login status`); unknown counts as available, with `reason: "無法確認登入方式"`. Ollama is checked via `list_models()`.
  - Callee guard: when `is_callee()`, every tool except `list_workers` returns `{"status": "refused", "error": "被叫的 AI 不能再呼叫其他 AI"}`.
  - `main()` runs stdio.

- [ ] **Step 1: Write failing tests** (call tool functions directly with a stubbed JobManager)

```python
async def test_callee_refused(monkeypatch): monkeypatch.setenv("ALL_AI_CALLEE","1")
    assert (await ask_codex("t", str(tmp))) ["status"] == "refused"
async def test_callee_can_list(monkeypatch): ... assert "workers" in await list_workers()
async def test_bad_workdir_refused(): assert (await ask_claude("t", "C:\\Windows"))["status"] == "failed"
async def test_task_type_routes_model(stub): await ask_claude("t", str(tmp), task_type="code_impl"); assert stub.last.model == routing["code_impl"].primary.model
async def test_ollama_files_need_workdir(): assert (await ask_ollama("t", files=["a.txt"]))["status"] == "failed"
async def test_list_workers_marks_missing_cli(monkeypatch): PATH without codex → workers["codex"]["available"] is False
```

- [ ] **Step 2:** Run `uv run pytest tests/test_server.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `server.py`.
- [ ] **Step 4:** Run `uv run pytest -v` (the whole suite). Expected: PASS.
- [ ] **Step 5:** Commit with `feat: add MCP server tools`.

---

### Task 8: Real-CLI smoke test and connecting the brains

**Files:**
- Create: `tests/smoke/test_real_clis.py` (marked `@pytest.mark.smoke`, skipped by default), `docs/connect.md`

- [ ] **Step 1:** Write smoke tests. For each worker, ask "回覆 OK 兩個字" in a temp dir with `tier="light"` and `allow_write=False`, and assert status `done`. Also write one test per worker that asks it to create `hello.txt` in a temp dir under a Chinese-named folder, and assert that `changes.added == ["hello.txt"]`.
- [ ] **Step 2:** Run `uv run pytest -m smoke -v`. Expected: PASS for every worker the user has logged in. Fix any flag mismatches in `workers.py`, re-run Task 4's tests, and record the confirmed flags in a comment at the top of `workers.py`.
- [ ] **Step 3:** Write `docs/connect.md` in Chinese, covering how to register the relay as a stdio MCP server (`uv run --directory <project> all-ai`) in:
  - Claude Code (`claude mcp add`)
  - Codex (`config.toml`)
  - Gemini CLI (`settings.json`)
  - Grok Bot (its MCP settings; Grok Bot accepts `type: "stdio"`)
- [ ] **Step 4:** Connect the relay to Claude Code. In a new session, call `list_workers` and `ask_ollama("用一句話打招呼")`. Expected: both return normally.
- [ ] **Step 5:** Connect the relay to Grok Bot, call `list_workers`, and confirm it responds. If stdio fails, record the error. The http fallback is a follow-up and is not built in this plan; report it to the user.
- [ ] **Step 6:** Commit with `test: add real CLI smoke tests; docs: connection guide`.

---

### Task 9: Debate

**Files:**
- Create: `src/all_ai/debate.py`
- Modify: `src/all_ai/server.py`, to add the `debate` tool
- Test: `tests/test_debate.py`

**Interfaces:**
- Consumes: `JobManager.submit` and `get_result` (all participants run `allow_write=False`), `ollama.ask(json_mode=True)`, `logbook.write`
- Produces:
  - `async run_debate(topic: str, participants: list[str], workdir: Path, files: list[Path], max_rounds: int, tier: str | None, task_type: str | None, jm: JobManager) -> DebateResult`
  - `DebateResult` (dataclass) holds:
    - `agreed: list[str]`
    - `disputed: list[Disputed]`
    - `rounds: int`
    - `per_participant: dict[str, dict]` (model, seconds)
    - `transcript_log_id: str`
  - `Disputed` holds `point: str` and `options: list[Option]`. `Option` holds `label` ("A"/"B"/"C"), `participant`, `position` and `reason`.
  - MCP tool `debate(topic, workdir, participants=["codex","claude"], files=None, max_rounds=2, tier=None, task_type="figure_critique") -> dict`. It validates 2 ≤ participants ≤ 3 and clamps `max_rounds` to 1–4. Its docstring tells the brain to show `disputed` to the user as A/B choices (a selection menu when the brain has one) and to stop after the revision, without re-running debate unless the user asks.
- Flow (spec 6.7.1):
  - Round 1: independent critiques, run in parallel.
  - Rounds 2..N: each participant gets only the other participants' latest round plus the current agreed list, and must answer with lines tagged `同意:` / `不同意:` / `新提議:`.
  - After each round, Ollama, in JSON mode, returns `{"agreed": [...], "disputed": [{"point", "positions": {participant: {"position","reason"}}}]}`.
  - Stop when `disputed` is empty or the round cap is reached.
  - If a participant's job fails, end the debate with its status and the partial result. Do not substitute another worker.
  - If Ollama is down, fall back to returning the raw latest positions, with `agreed=[]` and `error="Ollama 服務沒有回應，未整理共識"`.

- [ ] **Step 1: Write failing tests** (stub JobManager answers and Ollama JSON)

```python
async def test_stops_when_all_agreed(): ollama returns disputed=[] after round 1 → result.rounds == 1
async def test_respects_max_rounds(): always disputed → rounds == 2 with default; max_rounds=9 clamps to 4
async def test_round2_prompt_has_only_latest_and_agreed(): assert round-1 text of self not in claude's round-2 prompt; other's latest is
async def test_disputed_become_labeled_options(): assert [o.label for o in r.disputed[0].options] == ["A","B"] and options[0].participant == "codex"
async def test_participants_readonly(): assert all(c.allow_write is False for c in stub.calls)
async def test_participant_failure_ends_debate(): codex quota_exhausted → result has error mentioning codex, no extra worker called
async def test_ollama_down_returns_raw_positions(): assert r.agreed == [] and "Ollama" in r.error
async def test_tool_rejects_one_participant(): assert (await debate("t", wd, participants=["claude"]))["status"] == "failed"
```

- [ ] **Step 2:** Run `uv run pytest tests/test_debate.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `debate.py` and add the tool in `server.py`.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS.
- [ ] **Step 5:** Smoke-test the debate for real: run it on any PNG with codex and claude at `tier="light"`, `max_rounds=1`, and check the result shape by eye.
- [ ] **Step 6:** Commit with `feat: add debate tool`.

---

### Task 10: Monthly model survey

**Files:**
- Create: `src/all_ai/survey.py`, `scripts/register_survey_task.ps1`, `reports/.gitkeep`
- Modify: `src/all_ai/server.py`, to add the `survey_decisions` and `apply_survey` tools
- Test: `tests/test_survey.py`

**Interfaces:**
- Produces:
  - `collect_local_facts() -> dict` covers:
    - CLI versions
    - `ollama.list_models()`
    - per-task-type stats from the last 30 days of `calls.jsonl`: count, failure rate, how often it was escalated to heavy, mean seconds
  - `build_survey_prompt(facts: dict, routing: dict, models: dict) -> str` asks Claude to research each vendor's current models with web search. Each model gets three questions: what it is good at, and whether it is included in a subscription or free tier (`paid` true/false). Claude then writes `reports/model-survey-YYYY-MM.md` and `config/routing.proposed.yaml` with the same schema as `routing.yaml`, plus a `changes:` list of `{id, task_type, field, old, new, reason}`. It recommends Ollama models but never pulls them.
  - `main()`, the `all-ai-survey` entry point:
    - It collects the facts and runs Claude through `JobManager` with `workdir=PROJECT_DIR`, `tier="standard"` and `allow_write=True`. The survey run additionally allows `WebSearch`/`WebFetch`, passed as an `extra_allowed_tools` option on `WorkerCall` with default `[]`, so Task 4 needs a backward-compatible field.
    - It validates the proposed yaml (schema, no `paid: true` primary).
    - It commits and pushes `reports/` and `routing.proposed.yaml`.
    - If the month's report already exists, it exits 0.
  - `pending_survey() -> Path | None`
  - MCP tool `survey_decisions() -> dict` returns the change list as choices (`id`, description, `採用` / `維持原樣`).
  - MCP tool `apply_survey(accepted_ids: list[str]) -> dict` applies only the accepted changes to `routing.yaml`. It deletes the proposal, commits `chore: apply model survey YYYY-MM`, pushes, and returns a summary.
  - `register_survey_task.ps1` registers a scheduled task named `AllAI-MonthlySurvey`:
    - monthly on day 1 at 10:00, with `StartWhenAvailable` so a missed run catches up at next boot
    - runs `uv run --directory "<project>" all-ai-survey`
    - only as the current user, only when the user is logged on

- [ ] **Step 1: Write failing tests**

```python
def test_facts_counts_failures(tmp_log): two code_impl calls, one failed → facts["usage"]["code_impl"]["fail_rate"] == 0.5
def test_proposal_with_paid_primary_rejected(tmp_path): with pytest.raises(SurveyError): validate_proposal(p)
def test_apply_only_accepted(tmp_repo): apply_survey(["c1"]) → routing has c1's new value, c2's old value; proposal file gone
def test_pending_survey_none_when_no_proposal(tmp_path): assert pending_survey() is None
def test_main_skips_if_month_done(tmp_repo): report for this month exists → main() returns 0 without calling JobManager
```

- [ ] **Step 2:** Run `uv run pytest tests/test_survey.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `survey.py`, the tools and the PowerShell script.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS.
- [ ] **Step 5:** Run `all-ai-survey` once by hand. Expected:
  - a report and a proposal file are created and pushed
  - `list_workers` shows `pending_survey`
  - in Claude Code, `survey_decisions` and then `apply_survey` work end to end
- [ ] **Step 6:** Run `scripts/register_survey_task.ps1`, then `Get-ScheduledTask AllAI-MonthlySurvey`. Expected: the task exists with a monthly trigger.
- [ ] **Step 7:** Commit with `feat: add monthly model survey`. Push. Remind the user to turn off any "extra usage / overage" auto-purchase in their Claude, OpenAI and Google account settings (spec 2.1).
