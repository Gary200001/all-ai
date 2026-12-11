import json

import pytest

from all_ai import status_checks as sc
from all_ai.ollama import OllamaDown
from all_ai.status_checks import CHECKS, CheckResult, run_check, summarize


@pytest.fixture
def fake_exe(tmp_path):
    exe = tmp_path / ".venvs" / "all-ai" / "Scripts" / "all-ai.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    return exe


@pytest.fixture
def project(tmp_path, monkeypatch):
    p = tmp_path / "proj"
    p.mkdir()
    monkeypatch.setattr(sc, "PROJECT_DIR", p)
    return p


def test_checks_list_is_stable():
    assert [k for k, _ in CHECKS] == ["env", "handshake", "cfg_claude", "cfg_codex", "cfg_agy",
                                      "login_claude", "login_codex", "login_gemini", "ollama", "survey"]


# ---------------------------------------------------------------- env / handshake
def test_env_missing_exe_is_error(tmp_path):
    r = run_check("env", home=tmp_path)
    assert r.state == "error" and "uv sync" in r.fix


def test_env_ok(tmp_path, fake_exe):
    assert run_check("env", home=tmp_path).state == "ok"


def test_handshake_ok(tmp_path, fake_exe, monkeypatch):
    monkeypatch.setattr(sc, "_handshake", lambda exe: ["list_workers", "ask_claude"])
    assert run_check("handshake", home=tmp_path).state == "ok"


def test_handshake_failure_is_error_with_fix(tmp_path, fake_exe, monkeypatch):
    def boom(exe):
        raise RuntimeError("ModuleNotFoundError: No module named 'httpx'\nmore")
    monkeypatch.setattr(sc, "_handshake", boom)
    r = run_check("handshake", home=tmp_path)
    assert r.state == "error" and "httpx" in r.summary and "more" not in r.summary and "關掉所有 AI" in r.fix


def test_handshake_without_list_workers_is_error(tmp_path, fake_exe, monkeypatch):
    monkeypatch.setattr(sc, "_handshake", lambda exe: [])
    assert run_check("handshake", home=tmp_path).state == "error"


# ---------------------------------------------------------------- configs
def test_config_ok(tmp_path, fake_exe):
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {"all-ai": {"command": str(fake_exe)}}}), "utf-8")
    r = run_check("cfg_claude", home=tmp_path)
    assert r.state == "ok" and "重開" in r.summary


def test_config_missing_section_is_error(tmp_path, fake_exe):
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text('model = "x"\n', "utf-8")
    r = run_check("cfg_codex", home=tmp_path)
    assert r.state == "error" and "connect.md" in r.fix


def test_config_file_missing_is_error(tmp_path, fake_exe):
    assert run_check("cfg_agy", home=tmp_path).state == "error"


def test_codex_config_ok(tmp_path, fake_exe):
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text(
        f"[mcp_servers.all-ai]\ncommand = '{fake_exe}'\n", "utf-8")
    assert run_check("cfg_codex", home=tmp_path).state == "ok"


def test_config_points_to_missing_exe(tmp_path, fake_exe):
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {"all-ai": {"command": "C:/nope/all-ai.exe"}}}), "utf-8")
    r = run_check("cfg_claude", home=tmp_path)
    assert r.state == "error" and ".claude.json" in r.summary and str(fake_exe) in r.fix


def test_agy_disabled_is_warn(tmp_path, fake_exe):
    d = tmp_path / ".gemini" / "config"
    d.mkdir(parents=True)
    (d / "mcp_config.json").write_text(json.dumps({"mcpServers": {"all-ai": {"command": str(fake_exe), "disabled": True}}}), "utf-8")
    assert run_check("cfg_agy", home=tmp_path).state == "warn"


# ---------------------------------------------------------------- logins
def test_login_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_auth", lambda name: {"available": True, "reason": None})
    assert run_check("login_claude", home=tmp_path).state == "ok"


def test_login_unavailable_offers_copy_action(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_auth", lambda name: {"available": False, "reason": "尚未登入"})
    r = run_check("login_codex", home=tmp_path)
    assert r.state == "error" and r.action == "copy:codex login" and "尚未登入" in r.summary


def test_cli_timeout_is_warn_not_hang(tmp_path, monkeypatch):
    def slow(name):
        raise TimeoutError()
    monkeypatch.setattr(sc, "_auth", slow)
    r = run_check("login_claude", home=tmp_path)
    assert r.state == "warn" and "沒有回應" in r.summary


def test_gemini_low_quota_is_warn_with_goto_routing(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_auth", lambda name: {"available": True, "reason": None,
                                                   "quota": {"five_hour_remaining": "12%", "weekly_remaining": "80%"}})
    r = run_check("login_gemini", home=tmp_path)
    assert r.state == "warn" and r.action == "goto_routing" and "12%" in r.summary


def test_gemini_quota_used_up_is_error(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_auth", lambda name: {"available": False, "reason": "Gemini 每週額度已用完，週一 重置"})
    r = run_check("login_gemini", home=tmp_path)
    assert r.state == "error" and "用完" in r.summary


# ---------------------------------------------------------------- Ollama
def _ollama_app(tmp_path):
    app = tmp_path / "AppData" / "Local" / "Programs" / "Ollama" / "ollama app.exe"
    app.parent.mkdir(parents=True)
    app.write_bytes(b"")
    return app


def test_ollama_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_ollama_models", lambda: ["qwen-tw:latest"])
    assert run_check("ollama", home=tmp_path).state == "ok"


def test_ollama_down_offers_start(tmp_path, monkeypatch):
    _ollama_app(tmp_path)

    def down():
        raise OllamaDown()
    monkeypatch.setattr(sc, "_ollama_models", down)
    r = run_check("ollama", home=tmp_path)
    assert r.state == "error" and r.action == "start_ollama"


def test_ollama_not_installed_has_no_start_action(tmp_path, monkeypatch):
    def down():
        raise OllamaDown()
    monkeypatch.setattr(sc, "_ollama_models", down)
    r = run_check("ollama", home=tmp_path)
    assert r.state == "error" and r.action is None and "安裝" in r.fix


def test_ollama_missing_default_model_is_warn(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_ollama_models", lambda: ["qwen3.5:9b"])
    r = run_check("ollama", home=tmp_path)
    assert r.state == "warn" and "ollama pull qwen-tw" in r.fix


# ---------------------------------------------------------------- survey / misc
def test_pending_survey_is_warn(tmp_path, project):
    (project / "待決定").mkdir()
    (project / "待決定" / "2027-01.md").write_text("x", "utf-8")
    r = run_check("survey", home=tmp_path)
    assert r.state == "warn" and r.action == "open_pending" and "1" in r.summary


def test_no_pending_survey_is_ok(tmp_path, project):
    assert run_check("survey", home=tmp_path).state == "ok"


def test_unexpected_exception_becomes_error(tmp_path, monkeypatch):
    def boom(name):
        raise ValueError("壞掉了")
    monkeypatch.setattr(sc, "_auth", boom)
    r = run_check("login_codex", home=tmp_path)
    assert r.state == "error" and "壞掉了" in r.summary


def test_unknown_key_is_error(tmp_path):
    assert run_check("nope", home=tmp_path).state == "error"


def test_summarize_counts():
    rs = [CheckResult("a", "A", "ok", ""), CheckResult("b", "B", "error", ""), CheckResult("c", "C", "warn", "")]
    assert summarize(rs) == ("error", "2 項需要處理，其餘 1 項正常")
    assert summarize([CheckResult("a", "A", "ok", "")]) == ("ok", "全部正常")
    assert summarize([CheckResult("a", "A", "ok", ""), CheckResult("c", "C", "warn", "")]) == ("warn", "1 項需要處理，其餘 1 項正常")


def test_preload_imports_the_modules_checks_share():
    import sys
    sc.preload()
    for m in ("all_ai.server", "all_ai.ollama", "mcp.client.stdio"):
        assert m in sys.modules


def test_preload_never_raises(monkeypatch):
    import builtins
    real = builtins.__import__

    def broken(name, *a, **k):
        if name.startswith("mcp") or name.endswith("server"):
            raise ImportError("broken env")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", broken)
    sc.preload()


# ---------------------------------------------------------------- review fixes
def test_timeout_text_does_not_promise_ten_seconds(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_auth", lambda name: (_ for _ in ()).throw(TimeoutError()))
    assert "10 秒" not in run_check("login_codex", home=tmp_path).summary


def test_handshake_timeout_is_plain_language(tmp_path, fake_exe, monkeypatch):
    monkeypatch.setattr(sc, "_handshake", lambda exe: (_ for _ in ()).throw(TimeoutError()))
    r = run_check("handshake", home=tmp_path)
    assert r.state == "error" and "TimeoutError" not in r.summary and "20 秒" in r.summary


def test_unknown_login_method_is_warn_not_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_auth", lambda name: {"available": True, "reason": "無法確認登入方式"})
    assert run_check("login_claude", home=tmp_path).state == "warn"


def test_config_fix_text_names_sections_that_exist(tmp_path):
    from all_ai.config import PROJECT_DIR
    doc = (PROJECT_DIR / "docs" / "connect.md").read_text(encoding="utf-8")
    headings = [line[3:] for line in doc.splitlines() if line.startswith("## ")]
    for key in ("cfg_claude", "cfg_codex", "cfg_agy"):
        fix = run_check(key, home=tmp_path).fix
        section = fix.split("「")[1].split("」")[0]
        assert any(h.startswith(section) for h in headings), (key, section)
