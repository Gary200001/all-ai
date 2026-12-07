from pathlib import Path

from all_ai.workers import WORKERS, WorkerCall, build_argv, parse_output


def _call(worker, wd, model=None, write=True, images=None, extra=None):
    return WorkerCall(worker, "t", wd, model, write, images or [], **({"extra_allowed_tools": extra} if extra else {}))


def test_workers_constant():
    assert WORKERS == ("claude", "codex", "gemini")


def test_claude_write_blocks_delete_and_install(tmp_path):
    argv = build_argv(_call("claude", tmp_path, "sonnet"), tmp_path / "o")
    joined = " ".join(argv)
    assert "--strict-mcp-config" in argv and "Bash(rm:*)" in joined and "Bash(pip install:*)" in joined
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    assert argv[argv.index("--output-format") + 1] == "json"
    assert argv[argv.index("--mcp-config") + 1].endswith("empty_mcp.json")


def test_claude_prompt_precedes_variadic_flags(tmp_path):
    argv = build_argv(_call("claude", tmp_path), tmp_path / "o")
    assert argv.index("t") < argv.index("--disallowedTools")


def test_claude_readonly_disallows_edit(tmp_path):
    argv = build_argv(_call("claude", tmp_path, write=False), tmp_path / "o")
    assert "Edit" in argv[argv.index("--disallowedTools") + 1:]
    assert argv[argv.index("--allowedTools") + 1:argv.index("--allowedTools") + 4] == ["Read", "Glob", "Grep"]
    assert "--permission-mode" not in argv


def test_claude_no_model_flag_when_none(tmp_path):
    assert "--model" not in build_argv(_call("claude", tmp_path), tmp_path / "o")


def test_claude_extra_allowed_tools(tmp_path):
    argv = build_argv(_call("claude", tmp_path, extra=["WebSearch", "WebFetch"]), tmp_path / "o")
    assert "WebSearch" in argv and "WebFetch" in argv


def test_claude_images_in_prompt(tmp_path):
    img = tmp_path / "圖 1.png"
    argv = build_argv(_call("claude", tmp_path, images=[img]), tmp_path / "o")
    assert str(img) in argv[argv.index("-p") + 1]


def test_codex_readonly_sandbox(tmp_path):
    argv = build_argv(_call("codex", tmp_path, write=False), tmp_path / "o")
    assert argv[argv.index("-s") + 1] == "read-only" and "-m" not in argv
    assert argv[argv.index("-o") + 1] == str(tmp_path / "o")
    assert "--ignore-user-config" in argv


def test_codex_write_sandbox_and_model(tmp_path):
    argv = build_argv(_call("codex", tmp_path, "gpt-x"), tmp_path / "o")
    assert argv[argv.index("-s") + 1] == "workspace-write"
    assert argv[argv.index("-m") + 1] == "gpt-x"
    assert "--skip-git-repo-check" in argv


def test_codex_images(tmp_path):
    argv = build_argv(_call("codex", tmp_path, images=[tmp_path / "a.png", tmp_path / "b.png"]), tmp_path / "o")
    assert argv.count("-i") == 2
    assert argv[-1] == "t" and argv[-2] == "--"


def test_gemini_uses_antigravity_cli_plan_when_readonly(tmp_path):
    argv = build_argv(_call("gemini", tmp_path, write=False), tmp_path / "o")
    assert argv[0] == "agy"
    assert argv[argv.index("--mode") + 1] == "plan"
    assert argv[argv.index("--output-format") + 1] == "json"


def test_gemini_accept_edits_model_and_image(tmp_path):
    img = tmp_path / "a.png"
    argv = build_argv(_call("gemini", tmp_path, "gemini-4-neon-medium", images=[img]), tmp_path / "o")
    assert argv[argv.index("--mode") + 1] == "accept-edits"
    assert argv[argv.index("--model") + 1] == "gemini-4-neon-medium"
    assert str(img) in argv[argv.index("-p") + 1]
    assert "--dangerously-skip-permissions" not in argv


def test_gemini_no_model_flag_when_none(tmp_path):
    assert "--model" not in build_argv(_call("gemini", tmp_path), tmp_path / "o")


def test_executable_names():
    from all_ai.workers import EXECUTABLE

    assert EXECUTABLE == {"claude": "claude", "codex": "codex", "gemini": "agy"}


def test_unicode_workdir_preserved():
    wd = Path("G:/範例資料夾/專案")
    assert str(wd) in build_argv(WorkerCall("codex", "t", wd, None, True, []), Path("o"))


def test_parse_claude_json():
    assert parse_output("claude", '{"result":"完成"}', Path("x")) == "完成"


def test_parse_gemini_json():
    assert parse_output("gemini", '{"status":"SUCCESS","response":"好"}', Path("x")) == "好"


def test_parse_codex_reads_out_file(tmp_path):
    (tmp_path / "o").write_text("答案", "utf-8")
    assert parse_output("codex", "noise", tmp_path / "o") == "答案"


def test_parse_falls_back_to_stdout_on_bad_json(tmp_path):
    assert parse_output("claude", "plain text", tmp_path / "o") == "plain text"
    assert parse_output("codex", "plain", tmp_path / "missing") == "plain"


def test_resolve_command_unwraps_npm_cmd_shim(tmp_path, monkeypatch):
    from all_ai import workers

    shim = tmp_path / "tool.cmd"
    shim.write_text('@ECHO off\r\nendLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  '
                    '"%dp0%\\node_modules\\pkg\\bin\\tool.js" %*\r\n', "utf-8")
    monkeypatch.setattr(workers.shutil, "which", lambda n: str(shim) if n == "tool" else "C:/node/node.exe")
    cmd = workers.resolve_command("tool")
    assert cmd == ["C:/node/node.exe", str(tmp_path / "node_modules" / "pkg" / "bin" / "tool.js")]


def test_resolve_command_plain_exe(monkeypatch):
    from all_ai import workers

    monkeypatch.setattr(workers.shutil, "which", lambda n: "C:/bin/claude.exe")
    assert workers.resolve_command("claude") == ["C:/bin/claude.exe"]


def test_resolve_command_missing(monkeypatch):
    from all_ai import workers

    monkeypatch.setattr(workers.shutil, "which", lambda n: None)
    assert workers.resolve_command("nope") is None


def test_parse_gemini_empty_response_reports_denied_actions(tmp_path):
    out = '{"status":"SUCCESS","response":"","denied_actions":[{"action":"command","display_name":"Bash"}]}'
    ans = parse_output("gemini", out, tmp_path / "o")
    assert "Bash" in ans and "拒絕" in ans and "{" not in ans


def test_parse_gemini_empty_response_no_denied(tmp_path):
    assert parse_output("gemini", '{"status":"SUCCESS","response":""}', tmp_path / "o") == ""


# ---- audit fixes (2026-12-06)
def test_codex_ignores_user_config_and_account_connectors(tmp_path):
    argv = build_argv(_call("codex", tmp_path), tmp_path / "o")
    assert "--ignore-user-config" in argv
    disabled = {argv[i + 1] for i, a in enumerate(argv) if a == "--disable"}
    assert {"apps", "plugins", "browser_use", "browser_use_external", "computer_use", "image_generation",
            "tool_suggest"} <= disabled
    assert "mcp_servers={}" not in argv        # that override was measured to have no effect
    assert argv.index("--") > max(i for i, a in enumerate(argv) if a in ("--ignore-user-config", "--disable"))


def test_codex_keeps_the_windows_sandbox_setting_without_user_config(tmp_path):
    argv = build_argv(_call("codex", tmp_path), tmp_path / "o")
    assert any(a.startswith("windows.sandbox=") for a in argv)


def test_gemini_pins_credits_off_with_a_session_settings_file(tmp_path):
    import json

    argv = build_argv(_call("gemini", tmp_path), tmp_path / "o")
    settings = Path(argv[argv.index("--settings") + 1])
    assert settings.is_file() and json.loads(settings.read_text("utf-8"))["useG1Credits"] is False


def test_gemini_mode_can_be_overridden_by_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ALL_AI_GEMINI_MODE", "auto")
    argv = build_argv(_call("gemini", tmp_path), tmp_path / "o")
    assert argv[argv.index("--mode") + 1] == "auto"
    monkeypatch.setenv("ALL_AI_GEMINI_MODE", "bypass-everything")      # unknown values are ignored
    assert build_argv(_call("gemini", tmp_path), tmp_path / "o")[argv.index("--mode") + 1] == "accept-edits"


def test_denied_without_answer_is_detected_only_for_an_empty_gemini_reply():
    from all_ai.workers import denied_without_answer

    denied = '{"response":"","denied_actions":[{"action":"read_file","display_name":"ReadFile"}]}'
    assert "ReadFile" in denied_without_answer("gemini", denied)
    assert denied_without_answer("gemini", '{"response":"好","denied_actions":[{"display_name":"Bash"}]}') is None
    assert denied_without_answer("gemini", '{"response":""}') is None
    assert denied_without_answer("claude", denied) is None
    assert denied_without_answer("gemini", "not json") is None


# ---- agy plan mode answers questions with a pointer to implementation_plan.md (measured: 0 of 4 plain questions answered)
def test_gemini_consult_prompt_asks_for_a_direct_answer_instead_of_a_plan(tmp_path):
    from all_ai.workers import CONSULT_PREFIX

    ro = build_argv(_call("gemini", tmp_path, write=False), tmp_path / "o")
    prompt = ro[ro.index("-p") + 1]
    assert prompt.startswith(CONSULT_PREFIX) and prompt.endswith("t")
    rw = build_argv(_call("gemini", tmp_path, write=True), tmp_path / "o")
    assert rw[rw.index("-p") + 1] == "t"
    other = build_argv(_call("claude", tmp_path, write=False), tmp_path / "o")
    assert CONSULT_PREFIX not in other[other.index("-p") + 1]


POINTER = ('{"status":"SUCCESS","response":"已建立執行計畫：[implementation_plan.md]'
           '(file:///C:/Users/someone/.gemini/antigravity-cli/brain/6c0d68ed/implementation_plan.md)。請確認是否同意？"}')


def test_a_plan_pointer_instead_of_an_answer_is_detected_only_for_a_short_gemini_reply():
    from all_ai.workers import plan_without_answer

    assert "重試" in plan_without_answer("gemini", POINTER)
    long_answer = '{"response":"' + "說明 implementation_plan.md 是什麼。" * 60 + '"}'
    assert plan_without_answer("gemini", long_answer) is None
    assert plan_without_answer("gemini", '{"response":"OK"}') is None
    assert plan_without_answer("claude", POINTER) is None
    assert plan_without_answer("gemini", "not json") is None
