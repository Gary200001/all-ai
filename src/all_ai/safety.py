"""Workdir validation, env scrubbing, callee guard, blocked commands, quota detection."""
from __future__ import annotations

import os
import re
from pathlib import Path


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
]

_QUOTA_RE = re.compile(
    r"usage limit|resource has been exhausted|insufficient (credits?|quota)|billing|quota exceeded|rate limit|upgrade (your )?plan",
    re.IGNORECASE,
)


def validate_workdir(path: str) -> Path:
    p = Path(path)
    if not p.exists() or not p.is_dir():
        raise SafetyError(f"工作資料夾不存在：{path}")
    r = p.resolve()
    if r == Path(r.anchor):
        raise SafetyError(f"工作資料夾不可以是磁碟根目錄：{r}")
    if r == Path.home().resolve():
        raise SafetyError(f"工作資料夾不可以是使用者家目錄：{r}")
    low = str(r).lower().replace("/", "\\")
    for prefix in ("c:\\windows", "c:\\program files"):
        if low == prefix or low.startswith(prefix):
            raise SafetyError(f"工作資料夾不可以在系統資料夾底下：{r}")
    return r


def scrub_env(base: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in base.items() if k not in KEY_VARS}
    env["ALL_AI_CALLEE"] = "1"
    return env


def is_callee() -> bool:
    return os.environ.get("ALL_AI_CALLEE") == "1"


def looks_like_quota_error(text: str) -> bool:
    return bool(_QUOTA_RE.search(text or ""))
