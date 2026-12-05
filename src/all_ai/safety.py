"""Workdir validation, env scrubbing, callee guard, blocked commands, quota detection."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .config import PROJECT_DIR


class SafetyError(Exception):
    pass


KEY_VARS = (
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "XAI_API_KEY",
)

BLOCKED_COMMAND_PATTERNS: list[str] = [
    "rm", "del", "rd", "rmdir", "Remove-Item",
    "pip install", "uv add", "uv pip install",
    "npm install", "npm i", "pnpm add", "yarn add",
    "winget", "choco", "scoop",
    # the usual ways round the entries above (best effort: the real audit is the before/after file snapshot)
    "pip3 install", "pip uninstall", "python -m pip", "python3 -m pip", "py -m pip", "pipx", "npx",
    "npm uninstall", "npm ci", "pnpm install", "yarn install",
    "cmd /c", "powershell", "pwsh",
    "git clean", "git reset", "git push", "robocopy", "diskpart", "format", "taskkill", "Stop-Process",
]

_QUOTA_RE = re.compile(
    r"usage limit|resource has been exhausted|insufficient (credits?|quota)|billing|quota exceeded|rate limit|upgrade (your )?plan",
    re.IGNORECASE,
)


_SYSTEM_ENV = ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData")
_SYSTEM_DEFAULTS = ("C:\\Windows", "C:\\Program Files", "C:\\Program Files (x86)", "C:\\ProgramData")


def _system_roots() -> list[Path]:
    roots = [Path(p) for p in _SYSTEM_DEFAULTS]
    roots += [Path(os.environ[n]) for n in _SYSTEM_ENV if os.environ.get(n)]
    return roots


def _is_unc(p: str) -> bool:
    s = p.replace("/", "\\")
    return s.startswith("\\\\") and not s.startswith("\\\\?\\")


def validate_workdir(path: str, allow_write: bool = True) -> Path:
    """Reject folders a called AI must never work in. `allow_write` is the caller's intent: the relay's own
    folder may be read (e.g. to review it) but never written."""
    if _is_unc(str(path)):
        raise SafetyError(f"工作資料夾不可以是網路路徑（UNC）：{path}")
    p = Path(path)
    if not p.exists() or not p.is_dir():
        raise SafetyError(f"工作資料夾不存在：{path}")
    r = p.resolve()  # follows symlinks and junctions, expands 8.3 names, fixes case
    if _is_unc(str(r)):
        raise SafetyError(f"工作資料夾不可以指到網路路徑（UNC）：{r}")
    if r == Path(r.anchor):
        raise SafetyError(f"工作資料夾不可以是磁碟根目錄：{r}")
    home = Path.home().resolve()
    if home.is_relative_to(r):  # the home folder itself, or any parent of it such as C:\Users
        raise SafetyError(f"工作資料夾不可以是使用者家目錄或它的上層：{r}")
    if any(r.is_relative_to(root) for root in _system_roots()):
        raise SafetyError(f"工作資料夾不可以在系統資料夾底下：{r}")
    if r.is_relative_to(home):
        top = r.relative_to(home).parts[0]
        if top.startswith("."):
            raise SafetyError(f"工作資料夾不可以在家目錄的設定資料夾底下（{top}，內有登入與設定檔）：{r}")
        if top.lower() == "appdata" and not r.is_relative_to(home / "AppData" / "Local" / "Temp"):
            raise SafetyError(f"工作資料夾不可以在 AppData 設定資料夾底下（只有 Temp 可以）：{r}")
    if allow_write and r.is_relative_to(PROJECT_DIR):
        raise SafetyError(f"不可以讓被叫的 AI 寫入呼叫站自己的資料夾（唯讀可以）：{r}")
    return r


# Anything that can move a worker from the subscription login onto metered billing: API keys, cloud-provider
# switches and credentials (Bedrock/Vertex/Foundry/Azure), and endpoint overrides. The subscription logins
# themselves (CLAUDE_CODE_OAUTH_TOKEN, CODEX_HOME, CLAUDE_CONFIG_DIR) are deliberately kept.
_BILLING_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_USE_", "OPENAI_", "AZURE_", "AWS_", "GOOGLE_", "GEMINI_", "XAI_")
_BILLING_SUFFIXES = ("_BASE_URL",)


def _routes_to_billing(name: str) -> bool:
    n = name.upper()
    return n in KEY_VARS or n.startswith(_BILLING_PREFIXES) or n.endswith(_BILLING_SUFFIXES)


def scrub_env(base: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in base.items() if not _routes_to_billing(k)}
    env["ALL_AI_CALLEE"] = "1"
    return env


def is_callee() -> bool:
    return os.environ.get("ALL_AI_CALLEE") == "1"


def looks_like_quota_error(text: str) -> bool:
    return bool(_QUOTA_RE.search(text or ""))
