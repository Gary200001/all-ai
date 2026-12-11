"""Health checks behind the dashboard's 狀態 tab. No UI here: every check returns a CheckResult and never raises.

The fixes offered are deliberately safe: start Ollama, copy a login command, jump to the routing tab, open the
待決定 folder. Nothing here restarts an AI, logs anyone in, or edits a config file."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .config import PROJECT_DIR

State = Literal["ok", "warn", "error", "checking"]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOW_QUOTA_PCT = 15
DEFAULT_OLLAMA_MODEL = "qwen-tw:latest"
CONNECT_DOC = "docs/connect.md"


@dataclass
class CheckResult:
    key: str
    title: str
    state: State
    summary: str
    fix: str = ""
    action: str | None = None


CHECKS: list[tuple[str, str]] = [
    ("env", "all-ai 執行環境"),
    ("handshake", "all-ai 能不能啟動"),
    ("cfg_claude", "Claude Code 設定"),
    ("cfg_codex", "Codex 設定"),
    ("cfg_agy", "Antigravity 設定"),
    ("login_claude", "Claude 登入"),
    ("login_codex", "Codex 登入"),
    ("login_gemini", "Gemini 登入與額度"),
    ("ollama", "Ollama"),
    ("survey", "每月模型調查"),
]
TITLES = dict(CHECKS)
LOGIN_CMD = {"claude": "claude auth login", "codex": "codex login", "gemini": "agy"}


def exe_path(home: Path) -> Path:
    return Path(home) / ".venvs" / "all-ai" / "Scripts" / "all-ai.exe"


def ollama_app(home: Path) -> Path:
    return Path(home) / "AppData" / "Local" / "Programs" / "Ollama" / "ollama app.exe"


def preload() -> None:
    """Import, on the calling (main) thread, the modules several checks share. Checks run in parallel threads, and
    two threads importing the mcp package at the same moment deadlock on Python's module locks."""
    for name in ("all_ai.ollama", "all_ai.server", "mcp", "mcp.client.stdio", "anyio._backends._asyncio",
                 "httpx", "httpcore"):
        try:
            __import__(name)
        except BaseException:  # noqa: BLE001 - a broken environment is reported by the checks themselves
            pass


# ------------------------------------------------------------------ outside world (monkeypatched in tests)
def _handshake(exe: Path) -> list[str]:
    """Start all-ai the way an AI does (stdio), initialize, and list its tools."""
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def go() -> list[str]:
        params = StdioServerParameters(command=str(exe), args=[], env={**os.environ, "ALL_AI_BRAIN": "dashboard"})
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                return [t.name for t in (await s.list_tools()).tools]

    return asyncio.run(asyncio.wait_for(go(), 20))


def _auth(name: str) -> dict:
    from . import server

    return asyncio.run(asyncio.wait_for(server._check_worker(name), 10))


def _ollama_models() -> list[str]:
    from . import ollama

    return asyncio.run(ollama.list_models())


def start_ollama(home: Path | None = None) -> None:
    app = ollama_app(home or Path.home())
    subprocess.Popen([str(app)], creationflags=NO_WINDOW, close_fds=True)


# ------------------------------------------------------------------ checks
def _r(key: str, state: State, summary: str, fix: str = "", action: str | None = None) -> CheckResult:
    return CheckResult(key, TITLES.get(key, key), state, summary, fix, action)


def _env(home: Path) -> CheckResult:
    if exe_path(home).is_file():
        return _r("env", "ok", "執行環境完好")
    return _r("env", "error", f"找不到 {exe_path(home)}",
              "執行環境壞了或還沒建立：在專案資料夾設定 UV_PROJECT_ENVIRONMENT 後執行 uv sync（步驟見 docs/connect.md 開頭）。")


def _handshake_check(home: Path) -> CheckResult:
    exe = exe_path(home)
    if not exe.is_file():
        return _r("handshake", "error", "沒有 all-ai.exe 可以啟動", "先修好上一項「all-ai 執行環境」。")
    try:
        tools = _handshake(exe)
    except BaseException as e:  # noqa: BLE001 - a broken environment can fail in any way, including SystemExit
        first = "20 秒內沒有啟動完成" if isinstance(e, TimeoutError) else (str(e).strip().splitlines() or [type(e).__name__])[0]
        return _r("handshake", "error", f"啟動失敗：{first}",
                  "三家 AI 都會連不到。先關掉所有 AI 再按「重新檢查」；仍失敗就照 docs/connect.md 重建執行環境。")
    if "list_workers" not in tools:
        return _r("handshake", "error", "啟動了，但沒有提供 all-ai 的工具", "請照 docs/connect.md 重建執行環境。")
    return _r("handshake", "ok", f"可以正常啟動（{len(tools)} 個工具）。剛開的 AI 要等幾秒才連得上")


def _read_command(key: str, home: Path) -> tuple[Path, dict | None]:
    home = Path(home)
    if key == "cfg_claude":
        path = home / ".claude.json"
        data = json.loads(path.read_text("utf-8")) if path.exists() else None
        return path, ((data or {}).get("mcpServers") or {}).get("all-ai") if data is not None else None
    if key == "cfg_codex":
        path = home / ".codex" / "config.toml"
        data = tomllib.loads(path.read_text("utf-8")) if path.exists() else None
        return path, ((data or {}).get("mcp_servers") or {}).get("all-ai") if data is not None else None
    path = home / ".gemini" / "config" / "mcp_config.json"
    data = json.loads(path.read_text("utf-8")) if path.exists() else None
    return path, ((data or {}).get("mcpServers") or {}).get("all-ai") if data is not None else None


def _config(key: str, home: Path) -> CheckResult:
    who = TITLES[key].replace(" 設定", "")
    section = {"cfg_claude": "Claude Code", "cfg_codex": "Codex", "cfg_agy": "Antigravity"}[key]
    path, entry = _read_command(key, home)
    want = exe_path(home)
    if not path.exists():
        return _r(key, "error", f"找不到設定檔 {path}", f"照 {CONNECT_DOC} 的「{section}」一節接上 all-ai。")
    if not entry:
        return _r(key, "error", f"{path} 裡沒有 all-ai", f"照 {CONNECT_DOC} 的「{section}」一節接上 all-ai（Claude Code 要用 --scope user），改完重開 {who}。"
                  if key == "cfg_claude" else f"照 {CONNECT_DOC} 的「{section}」一節接上 all-ai，改完重開 {who}。")
    cmd = str(entry.get("command", ""))
    if not Path(cmd).is_file():
        return _r(key, "error", f"{path} 的 all-ai 指到不存在的檔案：{cmd}",
                  f"把 command 改成 {want}，改完重開 {who}。")
    if entry.get("disabled"):
        return _r(key, "warn", f"{path} 裡的 all-ai 被停用了", f"在 {who} 的 MCP 設定把 all-ai 打開，或把 disabled 改成 false。")
    return _r(key, "ok", "已接上 all-ai，改過設定要重開這個 AI")


def _login(key: str) -> CheckResult:
    name = key.removeprefix("login_")
    try:
        st = _auth(name)
    except TimeoutError:
        return _r(key, "warn", "沒有回應", "那個程式可能正在更新或卡住，稍後按「重新檢查」。")
    if not st.get("available"):
        reason = st.get("reason") or "無法使用"
        if "用完" in reason:
            return _r(key, "error", reason, "等額度重置；這段時間 all-ai 會改派其他 AI，或到分派表調整。", "goto_routing")
        return _r(key, "error", reason, f"在終端機執行「{LOGIN_CMD[name]}」，用訂閱帳號登入。",
                  f"copy:{LOGIN_CMD[name]}")
    quota = st.get("quota") or {}
    low = [(k, v) for k, v in quota.items() if k.endswith("_remaining") and v.rstrip("%").isdigit()
           and int(v.rstrip("%")) < LOW_QUOTA_PCT]
    if low:
        label = "五小時" if low[0][0].startswith("five") else "每週"
        return _r(key, "warn", f"{label}額度只剩 {low[0][1]}", "可到分派表把重度任務改派其他 AI。", "goto_routing")
    extra = f"（五小時額度剩 {quota['five_hour_remaining']}）" if "five_hour_remaining" in quota else ""
    note = st.get("reason")
    if note:  # e.g. 「無法確認登入方式」: usable, but we could not see that it is the subscription
        return _r(key, "warn", f"可以使用，但{note}", f"在終端機執行「{LOGIN_CMD[name]}」確認是用訂閱帳號登入。",
                  f"copy:{LOGIN_CMD[name]}")
    return _r(key, "ok", f"已用訂閱登入{extra}")


def _ollama(home: Path) -> CheckResult:
    from .ollama import OllamaDown

    try:
        models = _ollama_models()
    except OllamaDown:
        if ollama_app(home).is_file():
            return _r("ollama", "error", "沒有在執行，雜事會改交給其他 AI（比較耗額度）",
                      "按右邊的按鈕啟動，或從開始功能表打開 Ollama。", "start_ollama")
        return _r("ollama", "error", "這台電腦找不到 Ollama", "請先安裝 Ollama（ollama.com），裝好後按「重新檢查」。")
    if DEFAULT_OLLAMA_MODEL not in models:
        return _r("ollama", "warn", f"在執行，但沒有預設模型 {DEFAULT_OLLAMA_MODEL}",
                  "在終端機執行「ollama pull qwen-tw」或建立 qwen-tw（不會自動下載）。")
    return _r("ollama", "ok", f"在執行，有 {len(models)} 個模型")


def _survey() -> CheckResult:
    notes = sorted((Path(PROJECT_DIR) / "待決定").glob("*.md"))
    if notes:
        return _r("survey", "warn", f"有 {len(notes)} 份調查結果等你決定",
                  "按右邊按鈕打開資料夾，或在任何接了 all-ai 的對話說「處理模型調查」。", "open_pending")
    return _r("survey", "ok", "沒有待決定的事")


def run_check(key: str, home: Path | None = None) -> CheckResult:
    home = Path(home or Path.home())
    try:
        if key == "env":
            return _env(home)
        if key == "handshake":
            return _handshake_check(home)
        if key.startswith("cfg_"):
            return _config(key, home)
        if key.startswith("login_"):
            return _login(key)
        if key == "ollama":
            return _ollama(home)
        if key == "survey":
            return _survey()
        return _r(key, "error", f"不認得的檢查項目：{key}")
    except Exception as e:  # noqa: BLE001 - a check must never take the dashboard down
        return _r(key, "error", f"檢查時出錯：{type(e).__name__}: {e}", "按「重新檢查」再試一次；一直出錯請把這行訊息給 Claude 看。")


def summarize(results: list[CheckResult]) -> tuple[State, str]:
    bad = [r for r in results if r.state in ("warn", "error")]
    if not bad:
        return "ok", "全部正常"
    state: State = "error" if any(r.state == "error" for r in bad) else "warn"
    return state, f"{len(bad)} 項需要處理，其餘 {len(results) - len(bad)} 項正常"
