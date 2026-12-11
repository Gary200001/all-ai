"""MCP server (stdio): the brain calls these tools to dispatch work to other AIs."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import debate as debate_mod
from . import liveview, logbook, ollama, survey
from .config import load_models, load_phases, load_routing
from .jobs import JobManager
from .routing import RoutingError, resolve, tier_for_phase
from .safety import SafetyError, is_callee, scrub_env, validate_workdir
from .workers import EXECUTABLE, WORKERS, WorkerCall

mcp = MCPServer("all-ai")

RULES = [
    "1. 先依「任務類型」查 routing 表挑人和模型（填 task_type）；查不到的類型才用下面的三級規則。",
    "2. 先想能不能交給 Ollama（不花 token）：純文字整理、摘要、翻譯、分類，且不需要讀寫檔案，就用 ask_ollama。",
    "3. 要動檔案或需要推理的，先用 light 或 standard，不要一開始就用 heavy。",
    "4. 只有任務明確屬於 heavy 類，或同一件事用較低等級失敗過，才升級到 heavy。升級由你決定，呼叫站不會自動重試升級。",
    "5. 要給被叫 AI 的長資料，先用 ask_ollama 摘要再傳，減少貴模型讀進去的量。",
    "6. 被叫 AI 只回最終結果，你不用讀它的中間過程；沒做完會回工作編號，用 get_result 查、cancel 取消。",
    "7. 依階段挑等級時填 phase（plan 規劃、execute 執行、chore 雜事），對照 list_workers 的 phases 表；計畫要使用者同意後才進入 execute。",
]

REFUSED = {"status": "refused", "error": "被叫的 AI 不能再呼叫其他 AI"}

_jm: JobManager | None = None


def set_job_manager(jm: JobManager | None) -> None:
    global _jm
    _jm = jm


def get_job_manager() -> JobManager:
    global _jm
    if _jm is None:
        _jm = JobManager()
    return _jm


def _fail(msg: str, status: str = "failed") -> dict:
    return {"status": status, "error": msg}


# ---------------------------------------------------------------- workers
def _images_in(wd: Path, images: list[str] | None) -> list[Path]:
    """Images are uploaded to the worker's cloud, so they must live inside the workdir (no ~/.ssh/id_rsa as a 'picture')."""
    out = []
    for raw in images or []:
        p = Path(raw)
        p = (wd / p).resolve() if not p.is_absolute() else p.resolve()
        if not p.is_relative_to(wd):
            raise SafetyError(f"圖片必須放在工作資料夾內：{raw}")
        if not p.is_file():
            raise SafetyError(f"圖片檔案不存在：{raw}")
        out.append(p)
    return out


async def _dispatch(worker: str, task: str, workdir: str, task_type, tier, model, allow_write, images,
                    phase: str | None = None) -> dict:
    if is_callee():
        return dict(REFUSED)
    try:
        wd = validate_workdir(workdir, allow_write)
        tier = tier_for_phase(phase, tier)
        w, m = resolve(worker, task_type, tier, model)
        imgs = _images_in(wd, images)
    except (SafetyError, RoutingError) as e:
        return _fail(str(e))
    call = WorkerCall(worker, task, wd, m, allow_write, imgs)
    meta = {"brain": os.environ.get("ALL_AI_BRAIN"), "task_type": task_type, "tier": tier or "standard", "phase": phase}
    return (await get_job_manager().submit(call, meta)).to_dict()


@mcp.tool()
async def ask_claude(task: str, workdir: str, task_type: str | None = None, tier: str | None = None,
                     phase: str | None = None,
                     model: str | None = None, allow_write: bool = True,
                     images: list[str] | None = None) -> dict:
    """交給 Claude 實作程式、改檔案、寫文件或做一般分析。成本：light(Haiku) 低、standard(Sonnet) 中、heavy(Opus) 高。
    適合：寫程式實作、除錯、學術寫作與潤色。先用 task_type 查 list_workers 的 routing 表；沒有對應類型再用 tier（預設 standard）。
    workdir 必須是已存在的資料夾（不可是磁碟根目錄、家目錄、系統資料夾），被叫的 Claude 只能在裡面讀寫，刪除與安裝指令一律被擋。
    allow_write=False 時只能讀（純諮詢）。最多等約 45 秒；沒做完回 job_id，之後用 get_result 查。
    只有明確屬於 heavy 的工作，或較低等級失敗過，才升級 heavy。
    phase 可填 plan（規劃，用強模型）、execute（執行，一般模型）、chore（雜事，最便宜）；有給 tier 時以 tier 為準。"""
    return await _dispatch("claude", task, workdir, task_type, tier, model, allow_write, images, phase)


@mcp.tool()
async def ask_codex(task: str, workdir: str, task_type: str | None = None, tier: str | None = None,
                     phase: str | None = None,
                    model: str | None = None, allow_write: bool = True,
                    images: list[str] | None = None) -> dict:
    """交給 Codex 出想法、設計方案、看圖提意見或實作。成本依 tier：light 低、standard 中、heavy 高。
    適合：出點子、設計方案、示意圖批評。先用 task_type 查 list_workers 的 routing 表；沒有對應類型再用 tier（預設 standard）。
    純諮詢請設 allow_write=False（唯讀沙箱）。images 可附圖片路徑。workdir 規則同 ask_claude。
    最多等約 45 秒；沒做完回 job_id，之後用 get_result 查。
    phase 可填 plan（規劃，用強模型）、execute（執行，一般模型）、chore（雜事，最便宜）；有給 tier 時以 tier 為準。"""
    return await _dispatch("codex", task, workdir, task_type, tier, model, allow_write, images, phase)


@mcp.tool()
async def ask_gemini(task: str, workdir: str, task_type: str | None = None, tier: str | None = None,
                     phase: str | None = None,
                     model: str | None = None, allow_write: bool = True,
                     images: list[str] | None = None) -> dict:
    """交給 Gemini 讀大量內容、長文件閱讀、查資料。走 Antigravity CLI（agy），用 Gemini 額度（與 Claude/Codex 額度分開）。成本依 tier：light(Hydrogen) 低、standard(Neon) 中、heavy(Carbon) 高。
    適合：大量文件閱讀與整理。先用 task_type 查 list_workers 的 routing 表；沒有對應類型再用 tier（預設 standard）。
    純諮詢請設 allow_write=False（plan 唯讀模式，可能先產生計畫而非直接答覆）。workdir 規則同 ask_claude。
    最多等約 45 秒；沒做完回 job_id，之後用 get_result 查。
    phase 可填 plan（規劃，用強模型）、execute（執行，一般模型）、chore（雜事，最便宜）；有給 tier 時以 tier 為準。"""
    return await _dispatch("gemini", task, workdir, task_type, tier, model, allow_write, images, phase)


@mcp.tool()
async def ask_ollama(task: str, text: str | None = None, files: list[str] | None = None,
                     workdir: str | None = None, images: list[str] | None = None,
                     model: str | None = None) -> dict:
    """用本地 Ollama 做摘要、整理、分類、翻譯等輕量文字工作。不花 token、不碰檔案系統（只讀）。
    這是最便宜的選擇：純文字工作請優先用它。files 是檔案路徑清單，必須搭配 workdir，只能讀 workdir 底下的檔案；
    單次總量上限 200 KB，超過會自動分段摘要。預設模型 qwen-tw:latest。"""
    if is_callee():
        return dict(REFUSED)
    if files and not workdir:
        return _fail("files 需要同時指定 workdir")
    t0 = time.perf_counter()
    m = model or ollama.DEFAULT_MODEL
    live = liveview.LiveLog(liveview.LIVE_DIR, uuid.uuid4().hex[:12], "ollama", task)
    try:
        imgs = [Path(p) for p in images or []]
        for p in imgs:
            if not p.is_file():
                live.finish("failed", time.perf_counter() - t0)
                return _fail(f"圖片檔案不存在：{p}")
        if files:
            wd = validate_workdir(workdir, allow_write=False)
            chunks = ollama.read_files([Path(f) for f in files], wd)
            if text:
                task = f"{task}\n\n{text}"
            answer = await ollama.summarize_chunks(task, chunks, m, images=imgs or None)
        else:
            answer = await ollama.ask(task, text=text, images=imgs, model=m)
    except SafetyError as e:
        live.finish("failed", time.perf_counter() - t0)
        return _fail(str(e))
    except ollama.OllamaDown as e:
        live.finish("unavailable", time.perf_counter() - t0)
        return _fail(str(e), "unavailable")
    except ollama.OllamaError as e:
        live.finish("failed", time.perf_counter() - t0)
        return _fail(str(e))
    secs = round(time.perf_counter() - t0, 2)
    live.write(answer.encode("utf-8"))
    live.finish("done", secs)
    try:
        logbook.write(logbook.CallRecord(
            ts=datetime.now().isoformat(timespec="seconds"), brain=os.environ.get("ALL_AI_BRAIN"),
            worker="ollama", model=m, tier="light", task_type=None, workdir=workdir or "",
            task=task, status="done", result_full=answer, result_summary=answer[:200],
            changes={}, seconds=secs))
    except OSError:
        pass
    return {"status": "done", "worker": "ollama", "model": m, "answer": answer, "seconds": secs}



@mcp.tool()
async def get_result(job_id: str) -> dict:
    """查詢背景工作的結果（最多等約 45 秒）。status 為 running 表示還沒做完，可以稍後再查。"""
    if is_callee():
        return dict(REFUSED)
    return (await get_job_manager().get_result(job_id)).to_dict()


@mcp.tool()
async def cancel(job_id: str) -> dict:
    """取消背景工作，並結束該工作的整個子程序樹。"""
    if is_callee():
        return dict(REFUSED)
    return (await get_job_manager().cancel(job_id)).to_dict()


@mcp.tool()
async def debate(topic: str, workdir: str, participants: list[str] | None = None, files: list[str] | None = None,
                 max_rounds: int = 2, tier: str | None = None, task_type: str | None = "figure_critique") -> dict:
    """讓 2～3 個 AI（預設 codex 和 claude）針對一個主題辯論，全程唯讀、由呼叫站輪流轉述，AI 之間不直接互叫。
    適合：示意圖或方案有不同意見時，要它們辯論出修改清單。files 可放圖片或檔案路徑（必須在 workdir 內）。
    max_rounds 預設 2，上限 4。回傳 agreed（共識修改清單，可直接照做）與 disputed（未決點）。
    你要把 disputed 的每一點用 A／B（／C）選項呈現給使用者（能跳出選單的大腦就用選單），標明是誰的主張；使用者選完，
    併入共識清單成為最終修改清單，再用 ask_* 派一個 AI（預設 Claude）去改。
    改完之後請停下來，除非使用者要求，不要自動再跑 debate。"""
    if is_callee():
        return dict(REFUSED)
    parts = participants or ["codex", "claude"]
    if not 2 <= len(parts) <= 3:
        return _fail("participants 必須是 2～3 個")
    if len(set(parts)) != len(parts) or any(p not in WORKERS for p in parts):
        return _fail(f"participants 只能是不重複的 {', '.join(WORKERS)}")
    try:
        wd = validate_workdir(workdir, allow_write=False)
        paths = []
        for f in files or []:
            p = Path(f)
            p = (wd / p).resolve() if not p.is_absolute() else p.resolve()
            if not p.is_relative_to(wd) or not p.is_file():
                return _fail(f"檔案必須存在於工作資料夾內：{f}")
            paths.append(p)
        res = await debate_mod.run_debate(topic=topic, participants=parts, workdir=wd, files=paths,
                                          max_rounds=max(1, min(int(max_rounds), 4)), tier=tier,
                                          task_type=task_type, jm=get_job_manager())
    except (SafetyError, RoutingError) as e:
        return _fail(str(e))
    return asdict(res)


# ------------------------------------------------------------ list_workers
async def _run_status(argv: list[str], timeout: float = 20) -> tuple[int, str]:
    def run():
        import subprocess

        try:
            p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 env=scrub_env(dict(os.environ)),
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # no console flash from the dashboard
        except OSError as e:
            return 1, str(e)
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # npm's codex.CMD runs node as a grandchild that keeps the pipe open: kill the whole tree, not just cmd.exe
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                p.kill()
            try:
                p.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            return 1, f"{argv[0]} 在 {timeout:g} 秒內沒有回應"
        return p.returncode, (out or b"").decode("utf-8", errors="replace")

    return await asyncio.to_thread(run)


def _agy_quota(out: str) -> dict:
    """Parse `agy usage` (tab-separated: group, kind, percent remaining, reset time) for the Gemini rows."""
    quota, used_up = {}, None
    for line in out.splitlines():
        f = [x for x in re.split(r"\t+|\s{2,}", line.strip()) if x]
        if len(f) < 4 or not f[0].lower().startswith("gemini") or not f[2].endswith("%"):
            continue
        kind = "weekly" if f[1].lower().startswith("weekly") else "five_hour" if f[1].lower().startswith("five") else None
        if kind is None or not f[2][:-1].isdigit():
            continue
        quota[f"{kind}_remaining"], quota[f"{kind}_resets"] = f[2], f[3]
        if int(f[2][:-1]) == 0 and used_up is None:
            used_up = ("每週" if kind == "weekly" else "五小時", f[3])
    if not quota:
        return {"available": True, "reason": "無法確認登入方式"}
    if used_up:
        return {"available": False, "reason": f"Gemini {used_up[0]}額度已用完，{used_up[1]} 重置", "quota": quota}
    return {"available": True, "reason": None, "quota": quota}


async def _auth_status(name: str) -> dict:
    unknown = {"available": True, "reason": "無法確認登入方式"}
    exe = shutil.which(EXECUTABLE.get(name, name)) or EXECUTABLE.get(name, name)
    if name == "claude":
        code, out = await _run_status([exe, "auth", "status"])
        try:
            d = json.loads(out)
        except ValueError:
            return unknown
        if not d.get("loggedIn"):
            return {"available": False, "reason": "尚未登入，請先登入訂閱帳號"}
        if "api" in str(d.get("authMethod", "")).lower():
            return {"available": False, "reason": "目前使用 API 金鑰登入（會計費），請改用訂閱帳號登入"}
        return {"available": True, "reason": None}
    if name == "codex":
        code, out = await _run_status([exe, "login", "status"])
        low = out.lower()
        if "api key" in low:
            return {"available": False, "reason": "目前使用 API 金鑰登入（會計費），請改用 ChatGPT 帳號登入"}
        if "logged in" in low:
            return {"available": True, "reason": None}
        if "not logged" in low:
            return {"available": False, "reason": "尚未登入"}
        return unknown
    if name == "gemini":
        code, out = await _run_status([exe, "usage"])
        return _agy_quota(out)
    return unknown


async def _check_worker(name: str) -> dict:
    exe = EXECUTABLE.get(name, name)
    if shutil.which(exe) is None:
        return {"available": False, "reason": f"找不到 {exe} 指令，請確認已安裝並登入"}
    return await _auth_status(name)


def _pending_survey() -> str | None:
    p = survey.pending_survey(survey.PROJECT_DIR)
    return str(p) if p else None


@mcp.tool()
async def list_workers() -> dict:
    """列出可用的 AI、各自擅長什麼、可選模型、目前是否可用，以及任務分派表（routing）和挑選規則（rules）。
    派工前先看這個：依任務類型查 routing 表挑人和模型。pending_survey 不是 null 表示有每月模型調查結果等使用者決定。"""
    models = load_models()
    names = list(WORKERS)
    checks = await asyncio.gather(*[_check_worker(n) for n in names])
    workers = {}
    for n, c in zip(names, checks):
        workers[n] = {**c, "models": models.get(n, {})}
    try:
        installed = await ollama.list_models()
        workers["ollama"] = {"available": True, "reason": None, "models": models.get("ollama", {}),
                             "installed": installed}
    except ollama.OllamaError as e:  # OllamaDown included: whatever is wrong with Ollama must not break the whole listing
        workers["ollama"] = {"available": False, "reason": str(e), "models": models.get("ollama", {})}
    routing = {k: {"primary": asdict(v.primary), "backup": asdict(v.backup)} for k, v in load_routing().items()}
    return {"workers": workers, "routing": routing, "phases": load_phases(), "rules": RULES,
            "pending_survey": _pending_survey()}


@mcp.tool()
async def survey_decisions() -> dict:
    """列出每月模型調查產生的、等使用者決定的分派表變動（pending_survey 不是 null 時用）。
    把每一項 choices 用「採用／維持原樣」選項呈現給使用者（能跳出選單的大腦就用選單），再用 apply_survey 套用使用者採用的項目。
    suggestions 是不能自動套用的建議（例如新增階段、新模型），逐項念給使用者聽並問要不要另外處理；它們不經過 apply_survey。"""
    if is_callee():
        return dict(REFUSED)
    try:
        return survey.decisions(survey.PROJECT_DIR)
    except survey.SurveyError as e:
        return _fail(str(e))


@mcp.tool()
async def apply_survey(accepted_ids: list[str]) -> dict:
    """只把使用者採用的變動（accepted_ids）寫入正式分派表 routing.yaml，刪除提案，提交並推上 GitHub，回傳摘要。
    其餘項目維持原樣。必須是使用者明確選過才能呼叫。"""
    if is_callee():
        return dict(REFUSED)
    try:
        return await asyncio.to_thread(survey.apply_decisions, accepted_ids, survey.PROJECT_DIR)
    except survey.SurveyError as e:
        return _fail(str(e))


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
