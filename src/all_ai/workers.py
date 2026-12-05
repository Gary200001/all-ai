"""Argv builders and output parsers for the claude / codex / gemini CLIs.

Flags are checked against the installed CLIs (claude 2.1.336, codex 0.170, agy 1.5.25 for gemini).
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .config import CONFIG_DIR
from .safety import BLOCKED_COMMAND_PATTERNS

WORKERS = ("claude", "codex", "gemini")
EXECUTABLE = {"claude": "claude", "codex": "codex", "gemini": "agy"}
EMPTY_MCP = CONFIG_DIR / "empty_mcp.json"


@dataclass
class WorkerCall:
    worker: str
    task: str
    workdir: Path
    model: str | None
    allow_write: bool
    images: list[Path]
    extra_allowed_tools: list[str] = field(default_factory=list)


def _prompt_with_images(call: WorkerCall, prefix: str = "") -> str:
    if not call.images:
        return call.task
    refs = "\n".join(f"{prefix}{p}" for p in call.images)
    return f"{call.task}\n\n圖片檔案：\n{refs}"


def _claude(call: WorkerCall) -> list[str]:
    # prompt must precede the variadic --allowedTools / --disallowedTools
    argv = ["claude", "-p", _prompt_with_images(call), "--output-format", "json",
            "--strict-mcp-config", "--mcp-config", str(EMPTY_MCP)]
    if call.model:
        argv += ["--model", call.model]
    if call.allow_write:
        argv += ["--permission-mode", "acceptEdits"]
        if call.extra_allowed_tools:
            argv += ["--allowedTools", *call.extra_allowed_tools]
        argv += ["--disallowedTools", *[f"Bash({p}:*)" for p in BLOCKED_COMMAND_PATTERNS]]
    else:
        argv += ["--allowedTools", "Read", "Glob", "Grep", *call.extra_allowed_tools]
        argv += ["--disallowedTools", "Edit", "Write", "Bash"]
    return argv


def _codex(call: WorkerCall, out_file: Path) -> list[str]:
    sandbox = "workspace-write" if call.allow_write else "read-only"
    argv = ["codex", "exec", "-C", str(call.workdir), "-s", sandbox, "--skip-git-repo-check",
            "-c", "mcp_servers={}", "-o", str(out_file)]
    if call.model:
        argv += ["-m", call.model]
    for img in call.images:
        argv += ["-i", str(img)]
    return argv + ["--", call.task]


def _gemini(call: WorkerCall) -> list[str]:
    """Gemini runs through Google's Antigravity CLI (`agy`); the old gemini CLI is no longer supported."""
    mode = "accept-edits" if call.allow_write else "plan"
    argv = ["agy", "-p", _prompt_with_images(call), "--mode", mode, "--output-format", "json"]
    if call.model:
        argv += ["--model", call.model]
    return argv


def build_argv(call: WorkerCall, out_file: Path) -> list[str]:
    if call.worker == "claude":
        return _claude(call)
    if call.worker == "codex":
        return _codex(call, out_file)
    if call.worker == "gemini":
        return _gemini(call)
    raise ValueError(f"unknown worker: {call.worker}")


def _json_field(stdout: str, key: str) -> str | None:
    try:
        v = json.loads(stdout).get(key)
    except (ValueError, AttributeError):
        return None
    return v if isinstance(v, str) else None


def parse_output(worker: str, stdout: str, out_file: Path) -> str:
    if worker == "codex":
        try:
            return Path(out_file).read_text(encoding="utf-8").strip()
        except OSError:
            return stdout.strip()
    key = "result" if worker == "claude" else "response"
    text = _json_field(stdout, key)
    if text is None:
        return stdout.strip()
    if not text.strip() and worker == "gemini":
        try:
            denied = json.loads(stdout).get("denied_actions") or []
        except (ValueError, AttributeError):
            denied = []
        if denied:
            names = "、".join(sorted({str(d.get("display_name") or d.get("action")) for d in denied}))
            return f"（agy 沒有給出答覆；它想執行的動作被拒絕了：{names}。非互動模式不允許指令，需要的話請改用其他方式）"
    return text.strip()


_SHIM_JS = re.compile(r'"%dp0%[\\/]+(?P<js>[^"]+?\.js)"', re.IGNORECASE)


def resolve_command(name: str) -> list[str] | None:
    """Resolve an executable. npm .cmd shims are unwrapped to `node script.js`, because cmd.exe
    mangles non-ASCII arguments (e.g. a Chinese workdir) on the way through the shim."""
    exe = shutil.which(name)
    if exe is None:
        return None
    if exe.lower().endswith((".cmd", ".bat")):
        try:
            text = Path(exe).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return [exe]
        m = _SHIM_JS.search(text)
        node = shutil.which("node")
        if m and node:
            return [node, str(Path(exe).parent / m.group("js").replace("\\", "/"))]
    return [exe]
