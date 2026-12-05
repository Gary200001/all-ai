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


# ---- audit fixes (2026-12-06): workdir hardening + billing-route env scrubbing
import subprocess  # noqa: E402

from all_ai.config import PROJECT_DIR  # noqa: E402


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    h = tmp_path / "Users" / "someone"
    for d in (".claude", ".ssh", ".codex/skills", "AppData/Roaming/App", "AppData/Local/Programs/X",
              "AppData/Local/Temp/job", "Projects/p", "Documents"):
        (h / d).mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: h)
    return h


@pytest.mark.parametrize("rel", [".claude", ".ssh", ".codex/skills", "AppData/Roaming/App", "AppData/Local/Programs/X"])
def test_rejects_config_and_appdata_folders_under_home(fake_home, rel):
    with pytest.raises(SafetyError, match="設定"):
        validate_workdir(str(fake_home / rel))


def test_rejects_parent_of_home(fake_home):
    with pytest.raises(SafetyError, match="家目錄"):
        validate_workdir(str(fake_home.parent))


def test_accepts_normal_folders_under_home(fake_home):
    assert validate_workdir(str(fake_home / "Projects" / "p")) == (fake_home / "Projects" / "p").resolve()
    assert validate_workdir(str(fake_home / "Documents")) == (fake_home / "Documents").resolve()


def test_accepts_temp_folder_under_appdata(fake_home):
    d = fake_home / "AppData" / "Local" / "Temp" / "job"
    assert validate_workdir(str(d)) == d.resolve()


def test_rejects_junction_that_points_into_ssh(fake_home):
    link = fake_home / "Projects" / "innocent"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(fake_home / ".ssh")], capture_output=True)
    if r.returncode != 0:
        pytest.skip("cannot create a junction here")
    with pytest.raises(SafetyError, match="設定"):
        validate_workdir(str(link))


def test_rejects_unc_path_before_touching_it():
    with pytest.raises(SafetyError, match="網路"):
        validate_workdir("\\\\no-such-host\\share\\dir")


def test_rejects_project_folder_for_writing_but_not_reading():
    with pytest.raises(SafetyError, match="呼叫站"):
        validate_workdir(str(PROJECT_DIR / "src"), allow_write=True)
    assert validate_workdir(str(PROJECT_DIR / "src"), allow_write=False) == (PROJECT_DIR / "src").resolve()


def test_scrub_removes_every_route_that_could_bill():
    billing = ["CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_BASE_URL",
               "ANTHROPIC_FOUNDRY_API_KEY", "ANTHROPIC_VERTEX_PROJECT_ID", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
               "AWS_SESSION_TOKEN", "AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK", "OPENAI_BASE_URL", "AZURE_OPENAI_API_KEY",
               "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_CLOUD_PROJECT", "GEMINI_API_KEY",
               "SOME_PROXY_BASE_URL"]
    env = scrub_env({k: "v" for k in billing})
    assert not (set(billing) & set(env))


def test_scrub_keeps_subscription_login_and_normal_vars():
    keep = {"PATH": "p", "USERPROFILE": "u", "LOCALAPPDATA": "l", "CLAUDE_CODE_OAUTH_TOKEN": "t", "CODEX_HOME": "c",
            "CLAUDE_CONFIG_DIR": "d", "PYTHONUTF8": "1"}
    env = scrub_env(dict(keep))
    assert all(env[k] == v for k, v in keep.items())


def test_blocked_patterns_also_cover_the_usual_ways_around_the_basic_ones():
    # equivalents and wrappers of the original entries: other package managers / installers, a shell wrapped around rm/del,
    # whole-tree deletion by git or robocopy, and anything that leaves the machine through git
    for p in ["pip3 install", "pip uninstall", "python -m pip", "python3 -m pip", "py -m pip", "pipx", "npx",
              "npm uninstall", "npm ci", "pnpm install", "yarn install",
              "cmd /c", "powershell", "pwsh",
              "git clean", "git reset", "git push", "robocopy", "diskpart", "format", "taskkill", "Stop-Process"]:
        assert p in BLOCKED_COMMAND_PATTERNS, p
    assert len(BLOCKED_COMMAND_PATTERNS) == len(set(BLOCKED_COMMAND_PATTERNS))
