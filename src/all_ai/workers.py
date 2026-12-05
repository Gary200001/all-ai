"""Argv builders and output parsers for the claude / codex / gemini CLIs.

Flags are checked against the installed CLIs (claude 2.1.336, codex 0.170, agy 1.5.25 for gemini).
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .config import CONFIG_DIR
from .safety import BLOCKED_COMMAND_PATTERNS

WORKERS = ("claude", "codex", "gemini")
EXECUTABLE = {"claude": "claude", "codex": "codex", "gemini": "agy"}
EMPTY_MCP = CONFIG_DIR / "empty_mcp.json"
# Session-only agy settings: pins "use AI credits after the plan quota runs out" off, so the Gemini worker can never
# spill over onto paid credits (the rule: subscriptions only).
AGY_SETTINGS = CONFIG_DIR / "agy_settings.json"
_GEMINI_MODES = {"accept-edits", "auto", "plan"}
# agy's plan mode (our read-only mode) treats a plain question as a task to plan: it writes implementation_plan.md and waits for
# an approval that unattended mode never gets. Measured with `ask_gemini(allow_write=False)`: 0 of 4 plain questions answered
# without this prefix, 4 of 4 with it.
CONSULT_PREFIX = ("【純諮詢，不是要你動手】請直接用文字把答案寫在回覆裡。不要建立計畫、不要建立或修改任何檔案、"
                  "不要等我核准，也不要只回一個檔案連結。\n\n")
_PLAN_FILE = re.compile(r"implementation_plan\.md", re.I)
_PLAN_DIR = re.compile(r"antigravity-cli[/\\]+brain", re.I)
# A worker must not inherit the user's own setup: `--ignore-user-config` skips ~/.codex/config.toml (its MCP servers such as
# Obsidian, 3ds Max, Firebase), and these features would otherwise bring in the ChatGPT account's connectors (Gmail, GitHub,
# Notion, Canva ...), plugins, a browser and the computer. Measured with `-c mcp_servers={}`: it removed nothing.
_CODEX_DISABLED_FEATURES = ("apps", "plugins", "browser_use", "browser_use_external", "computer_use",
                            "image_generation", "tool_suggest")
_CODEX_ISOLATION = ["--ignore-user-config", *[x for f in _CODEX_DISABLED_FEATURES for x in ("--disable", f)]]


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
    # without the user config the Windows sandbox mode must be given explicitly, or workspace-write cannot start
    argv = ["codex", "exec", "-C", str(call.workdir), "-s", sandbox, "--skip-git-repo-check", *_CODEX_ISOLATION,
            "-c", 'windows.sandbox="unelevated"', "-o", str(out_file)]
    if call.model:
        argv += ["-m", call.model]
    for img in call.images:
        argv += ["-i", str(img)]
    return argv + ["--", call.task]


def _gemini(call: WorkerCall) -> list[str]:
    """Gemini runs through Google's Antigravity CLI (`agy`); the old gemini CLI is no longer supported."""
    mode = "accept-edits" if call.allow_write else "plan"
    override = os.environ.get("ALL_AI_GEMINI_MODE", "")
    if override in _GEMINI_MODES:  # escape hatch, see docs/connect.md (agy limits when running unattended)
        mode = override
    prompt = _prompt_with_images(call)
    if not call.allow_write:
        prompt = CONSULT_PREFIX + prompt
    argv = ["agy", "-p", prompt, "--mode", mode, "--settings", str(AGY_SETTINGS), "--output-format", "json"]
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


def denied_without_answer(worker: str, stdout: str) -> str | None:
    """agy exits 0 with an empty answer when a tool needed an approval that unattended mode cannot give. Returns the
    explanation to report as a failure, or None when there is nothing wrong."""
    if worker != "gemini":
        return None
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(data, dict) or (data.get("response") or "").strip():
        return None
    denied = [d for d in (data.get("denied_actions") or []) if isinstance(d, dict)]
    if not denied:
        return None
    names = "、".join(sorted({str(d.get("display_name") or d.get("action")) for d in denied}))
    return (f"agy 沒有給出答覆：它想執行的動作（{names}）在無人值守模式被拒絕了。最常見的原因是它想讀取你的技能資料夾 "
            "~/.gemini/skills。這是隨機發生的，請直接重試；常發生的話，見 docs/connect.md 的「Gemini（agy）無人值守的限制」。")


def plan_without_answer(worker: str, stdout: str) -> str | None:
    """agy in plan mode sometimes replies with just a link to the implementation_plan.md it wrote, which is a plan awaiting
    an approval nobody can give, not an answer. Returns the explanation to report as a failure, or None."""
    if worker != "gemini":
        return None
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    reply = data.get("response") if isinstance(data, dict) else None
    if not isinstance(reply, str) or len(reply) > 600 or not _PLAN_FILE.search(reply) or not _PLAN_DIR.search(reply):
        return None
    return ("agy 只交出了計畫檔（implementation_plan.md），沒有回答問題：它的 plan 模式把問題當成要先規劃的工作，"
            "而無人值守時沒有人能核准計畫。請直接重試；若同樣的問題一再這樣，改用 allow_write=True 並在任務裡寫明「只回答、不要改檔」。")


def parse_output(worker: str, stdout: str, out_file: Path) -> str:
    if worker == "codex":
        try:
            return Path(out_file).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return stdout.strip()
    key = "result" if worker == "claude" else "response"
    text = _json_field(stdout, key)
    if text is None:
        return stdout.strip()
    if not text.strip() and worker == "gemini":
        return denied_without_answer(worker, stdout) or ""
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
