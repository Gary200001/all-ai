from pathlib import Path

import pytest

from all_ai.safety import (
    BLOCKED_COMMAND_PATTERNS,
    SafetyError,
    is_callee,
    looks_like_quota_error,
    scrub_env,
    validate_workdir,
)


def test_rejects_drive_root():
    with pytest.raises(SafetyError):
        validate_workdir("G:\\")


def test_rejects_home():
    with pytest.raises(SafetyError):
        validate_workdir(str(Path.home()))


def test_rejects_windows_dir():
    with pytest.raises(SafetyError):
        validate_workdir("C:\\Windows\\Temp")


def test_rejects_program_files():
    with pytest.raises(SafetyError):
        validate_workdir("C:\\Program Files (x86)")


def test_rejects_missing(tmp_path):
    with pytest.raises(SafetyError):
        validate_workdir(str(tmp_path / "nope"))


def test_error_message_is_chinese(tmp_path):
    with pytest.raises(SafetyError, match="工作資料夾"):
        validate_workdir(str(tmp_path / "nope"))


def test_accepts_unicode_dir(tmp_path):
    d = tmp_path / "我的 雲端"
    d.mkdir()
    assert validate_workdir(str(d)) == d.resolve()


def test_scrub_removes_keys_and_marks_callee():
    env = scrub_env({"OPENAI_API_KEY": "x", "XAI_API_KEY": "y", "PATH": "p"})
    assert "OPENAI_API_KEY" not in env and "XAI_API_KEY" not in env
    assert env["PATH"] == "p" and env["ALL_AI_CALLEE"] == "1"


def test_scrub_removes_all_seven_keys():
    keys = ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
            "GEMINI_API_KEY", "GOOGLE_API_KEY", "XAI_API_KEY"]
    env = scrub_env({k: "v" for k in keys})
    assert not (set(keys) & set(env))


def test_is_callee(monkeypatch):
    monkeypatch.delenv("ALL_AI_CALLEE", raising=False)
    assert not is_callee()
    monkeypatch.setenv("ALL_AI_CALLEE", "1")
    assert is_callee()


def test_blocked_patterns_cover_spec():
    for p in ["rm", "del", "rd", "rmdir", "Remove-Item", "pip install", "uv add", "uv pip install",
              "npm install", "npm i", "pnpm add", "yarn add", "winget", "choco", "scoop"]:
        assert p in BLOCKED_COMMAND_PATTERNS


@pytest.mark.parametrize("t", ["You've hit your usage limit", "insufficient credits",
                               "billing required", "quota exceeded"])
def test_quota_detect(t):
    assert looks_like_quota_error(t)


def test_quota_no_false_positive():
    assert not looks_like_quota_error("refactored the quota module tests")


def test_quota_detect_gemini_resource_exhausted():
    assert looks_like_quota_error("Resource has been exhausted (e.g. check quota). (Status: 429)")
