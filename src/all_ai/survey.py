"""Monthly model survey: collect facts, ask Claude to research, validate the proposal, apply approved items."""
from __future__ import annotations

import asyncio
import copy
import json
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from . import ollama
from .config import DEFAULT_PHASES, LOG_DIR, PROJECT_DIR, RESERVED_KEYS, load_models, load_phases

NAME = "routing.proposed.yaml"
REQUIRED_ENTRY = {"worker", "tier", "paid"}
REQUIRED_CHANGE = {"id", "task_type", "field", "old", "new", "reason"}
VALID_WORKERS = {"claude", "codex", "gemini", "ollama"}
VALID_TIERS = {"light", "standard", "heavy"}
# A survey may retune who does what, never the "paid" flag: that stays a hand edit, so a paid model can't be smuggled in.
CHANGEABLE_ATTRS = {"worker", "model", "tier", "reason"}
PHASE_ATTRS = {"tier", "reason"}


class SurveyError(Exception):
    pass


def _proposed(project_dir: Path) -> Path:
    return Path(project_dir) / "config" / NAME


def pending_survey(project_dir: Path = PROJECT_DIR) -> Path | None:
    p = _proposed(project_dir)
    return p if p.exists() else None


def _load(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def validate_phases(phases: dict) -> None:
    if not isinstance(phases, dict):
        raise SurveyError("phases 必須是 階段 -> {tier, reason} 的對照表")
    for name, v in phases.items():
        if not isinstance(v, dict) or v.get("tier") not in VALID_TIERS:
            got = v.get("tier") if isinstance(v, dict) else v
            raise SurveyError(f"phases.{name}: tier 必須是 {sorted(VALID_TIERS)} 其中之一，收到 {got!r}")


def validate_routing(data: dict) -> None:
    if "phases" in data:
        validate_phases(data["phases"])
    for name, v in data.items():
        if name in RESERVED_KEYS:
            continue
        if not isinstance(v, dict) or not {"primary", "backup"} <= set(v):
            raise SurveyError(f"{name}: 需要 primary 和 backup")
        for side in ("primary", "backup"):
            e = v[side]
            if not isinstance(e, dict) or not REQUIRED_ENTRY <= set(e):
                raise SurveyError(f"{name}.{side}: 需要 {sorted(REQUIRED_ENTRY)}")
            if e["worker"] not in VALID_WORKERS:
                raise SurveyError(f"{name}.{side}: worker 必須是 {sorted(VALID_WORKERS)} 其中之一，收到 {e['worker']!r}")
            if e["tier"] not in VALID_TIERS:
                raise SurveyError(f"{name}.{side}: tier 必須是 {sorted(VALID_TIERS)} 其中之一，收到 {e['tier']!r}")
        if v["primary"].get("paid"):
            raise SurveyError(f"{name}: primary 不可以是 paid: true")


def validate_proposal(path: Path) -> dict:
    data = _load(Path(path))
    validate_routing(data)
    changes = data.get("changes")
    if not isinstance(changes, list):
        raise SurveyError("缺少 changes 清單")
    sugg = data.get("suggestions", [])
    if not isinstance(sugg, list) or not all(isinstance(x, str) for x in sugg):
        raise SurveyError("suggestions 必須是文字清單")
    for c in changes:
        if not isinstance(c, dict) or not REQUIRED_CHANGE <= set(c):
            raise SurveyError(f"change 缺欄位，需要 {sorted(REQUIRED_CHANGE)}：{c}")
        if c["task_type"] == "phases":
            phase, _, attr = str(c["field"]).partition(".")
            known = data.get("phases") or DEFAULT_PHASES
            if phase not in known or attr not in PHASE_ATTRS:
                raise SurveyError(f"{c['id']}: phases 的 field 必須是 {sorted(known)} 之一加上 {sorted(PHASE_ATTRS)} 之一，收到 {c['field']!r}")
            continue
        side, _, attr = str(c["field"]).partition(".")
        if side not in ("primary", "backup") or attr not in CHANGEABLE_ATTRS:
            hint = "paid 欄位不能由調查變更，只能手動修改；" if attr == "paid" else ""
            raise SurveyError(f"{c['id']}: {hint}field 必須是 primary/backup 加上 {sorted(CHANGEABLE_ATTRS)} 之一，收到 {c['field']!r}")
    return data


# ------------------------------------------------------------------ facts
def usage_stats(log_dir: Path, now: datetime | None = None, days: int = 30) -> dict:
    f = Path(log_dir) / "calls.jsonl"
    if not f.exists():
        return {}
    cutoff = (now or datetime.now()) - timedelta(days=days)
    rows: dict[str, list[dict]] = {}
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            ts = datetime.fromisoformat(r["ts"])
        except (ValueError, KeyError):
            continue
        if ts < cutoff or not r.get("task_type"):
            continue
        rows.setdefault(r["task_type"], []).append(r)
    out = {}
    for t, rs in rows.items():
        n = len(rs)
        # A planning call is heavy on purpose (phase=plan), not an escalation after a failure: keep it out of heavy_rate.
        unplanned = [r for r in rs if (r.get("extra") or {}).get("phase") != "plan"]
        out[t] = {
            "count": n,
            "fail_rate": round(sum(r["status"] != "done" for r in rs) / n, 3),
            "heavy_rate": round(sum(r.get("tier") == "heavy" for r in unplanned) / len(unplanned), 3) if unplanned else 0.0,
            "mean_seconds": round(sum(r.get("seconds", 0) for r in rs) / n, 2),
        }
        if len(unplanned) < n:
            out[t]["plan_count"] = n - len(unplanned)
    return out


def _versions() -> dict:
    out = {}
    for name in ("claude", "codex", "gemini"):
        try:
            from .workers import resolve_command

            cmd = resolve_command(name)
            p = subprocess.run(cmd + ["--version"], capture_output=True, timeout=30) if cmd else None
            out[name] = p.stdout.decode("utf-8", "replace").strip() if p else "not installed"
        except (OSError, subprocess.TimeoutExpired):
            out[name] = "unknown"
    return out


def collect_local_facts(log_dir: Path = LOG_DIR, probe: bool = True) -> dict:
    facts: dict = {"usage": usage_stats(log_dir)}
    if probe:
        facts["cli_versions"] = _versions()
        try:
            facts["ollama_models"] = asyncio.run(ollama.list_models())
        except ollama.OllamaError as e:  # OllamaDown included
            facts["ollama_models"] = str(e)
    return facts


def build_survey_prompt(facts: dict, routing: dict, models: dict, month: str = "", phases: dict | None = None) -> str:
    month = month or datetime.now().strftime("%Y-%m")
    return f"""你是本機 AI 呼叫站的每月模型調查員。今天要做 {month} 的調查。

【要做的事】
1. 用 WebSearch/WebFetch 查 Anthropic、OpenAI、Google、Ollama 模型庫目前的模型。每個模型回答三件事：擅長什麼、
   是否包含在使用者的訂閱或免費額度內（paid: true/false）、與現行設定相比是否更適合哪種任務類型。
   只能建議，絕對不要下載模型或安裝任何東西。可建議使用者下載的 Ollama 新模型，只寫在報告裡。
1b. 查 Anthropic、OpenAI、Google 官網對「規劃／確認目標」與「執行」各推薦什麼模型或設定
   （例如 Claude Code 的 opusplan、Codex 的 plan_mode_reasoning_effort、Antigravity 的 Orchestrator），報告裡要附官網連結。
   若建議改變階段表 phases（plan 規劃、execute 執行、chore 雜事各對應哪個 tier），在 changes 用
   task_type: phases、field: "plan.tier" 或 "plan.reason" 這種寫法提出；proposed 檔裡的 phases 也要寫成建議後的樣子。
2. 參考下面的本機事實（CLI 版本、Ollama 模型、過去 30 天各任務類型的使用統計：次數、失敗率、升級 heavy 比例（不含 phase=plan 的規劃呼叫，那些另計在 plan_count）、平均秒數）。
3. 寫兩個檔案（都在目前資料夾底下）：
   - reports/model-survey-{month}.md：調查報告（中文），含每家模型整理、本機測試結果、建議理由。
   - config/routing.proposed.yaml：建議的新分派表，格式與下面【現行分派表】完全相同
     （每個任務類型有 primary 和 backup，欄位 worker, model, tier, reason, paid），再加一個 changes 清單，
     每項 {{id, task_type, field, old, new, reason}}；id 用 c1、c2...，field 用 "primary.model"、"backup.worker" 這種路徑。
     只列真的有差異的項目。任何 paid: true 的選項不得放在 primary，也不要建議需要付費方案的選項。
3b. 發現不能用 changes 表達、需要使用者另外決定的事（例如值得新增一個階段、出現新模型但還不確定放哪個任務），
   寫在 routing.proposed.yaml 的 suggestions 清單（一行一項，白話中文，附理由與官網來源）。
4. 你在一個空的暫存資料夾裡工作，專案本身不在這裡；只寫上面兩個檔案，不要寫其他檔案。分派表裡的 paid 欄位不要改。

【現行分派表】
{yaml.safe_dump({k: v for k, v in routing.items() if k not in RESERVED_KEYS}, allow_unicode=True, sort_keys=False)}
【現行階段表 phases】
{yaml.safe_dump(phases or DEFAULT_PHASES, allow_unicode=True, sort_keys=False)}
【現行各家模型（tier 對照）】
{yaml.safe_dump(models, allow_unicode=True, sort_keys=False)}
【本機事實】
{json.dumps(facts, ensure_ascii=False, indent=1)}
"""


# ------------------------------------------------------------------ git
def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")


def commit_and_push(repo: Path, paths: list[str], message: str, push: bool = True) -> str | None:
    """Returns an error string for a failed push, else None."""
    for path in paths:  # one by one: git refuses the whole `add` when any single path is unknown to it
        _git(repo, "add", "-A", "--", path)
    staged = [n for n in _git(repo, "diff", "--cached", "--name-only", "-z", "--", *paths).stdout.split("\0") if n]
    if staged:
        # `-- <paths>`: commit only these files; whatever else the user has staged stays staged and is never pushed by us
        r = _git(repo, "commit", "-m", message + "\n\nCo-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>", "--", *staged)
        if r.returncode != 0:
            raise SurveyError(f"git commit 失敗：{r.stderr or r.stdout}")
    if push:
        p = _git(repo, "push")
        if p.returncode != 0:
            return f"git push 失敗：{(p.stderr or p.stdout).strip()}"
    return None


# --------------------------------------------------------------- decisions
PENDING_DIR = "待決定"


def write_pending_note(project_dir: Path, month: str, data: dict) -> Path | None:
    """A plain-language note in <project>/待決定/ listing what the user has to decide; None if nothing is waiting."""
    changes, sugg = data.get("changes") or [], data.get("suggestions") or []
    if not changes and not sugg:
        return None
    lines = [f"# {month} 模型調查：等你決定", "",
             "在任何接了 all-ai 的 AI 對話裡說「處理模型調查」，它會用 survey_decisions 逐項問你，再用 apply_survey 套用。",
             f"詳細理由見 reports/model-survey-{month}.md。全部決定完，這個檔案會自動刪掉。", ""]
    if changes:
        lines += ["## 分派表變動（每項選「採用」或「維持原樣」）", ""]
        lines += [f"- {c['id']}：{c['task_type']} 的 {c['field']} 從 {c['old']} 改成 {c['new']}（{c['reason']}）" for c in changes]
        lines.append("")
    if sugg:
        lines += ["## 需要你決定、不能自動套用的建議（例如新增階段、新模型）", ""]
        lines += [f"- {x}" for x in sugg]
        lines.append("")
    path = Path(project_dir) / PENDING_DIR / f"{month}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def decisions(project_dir: Path = PROJECT_DIR) -> dict:
    p = pending_survey(project_dir)
    if p is None:
        return {"pending": False, "choices": [], "suggestions": []}
    data = validate_proposal(p)
    return {"pending": True, "suggestions": data.get("suggestions", []), "choices": [
        {"id": c["id"], "description": f"{c['task_type']}：{c['field']} 從 {c['old']} 改成 {c['new']}（{c['reason']}）",
         "options": ["採用", "維持原樣"]} for c in data["changes"]]}


def _set_path(entry_root: dict, field: str, value) -> None:
    keys = field.split(".")
    node = entry_root
    for k in keys[:-1]:
        node = node[k]
    if not isinstance(node, dict):
        raise TypeError(f"{field} 指到的不是設定項目")
    node[keys[-1]] = value


def apply_decisions(accepted_ids: list[str], project_dir: Path = PROJECT_DIR, push: bool = True) -> dict:
    project_dir = Path(project_dir)
    proposal = pending_survey(project_dir)
    if proposal is None:
        raise SurveyError("目前沒有待決定的調查結果")
    data = validate_proposal(proposal)
    routing_path = project_dir / "config" / "routing.yaml"
    routing = _load(routing_path)
    applied, skipped = [], []
    for c in data["changes"]:
        if c["id"] in accepted_ids:
            try:
                if c["task_type"] == "phases" and not routing.get("phases"):
                    routing["phases"] = copy.deepcopy(DEFAULT_PHASES)
                _set_path(routing[c["task_type"]], c["field"], c["new"])
            except (KeyError, TypeError) as e:
                raise SurveyError(f"{c['id']}: 無法套用 {c['task_type']} 的 {c['field']}（{type(e).__name__}: {e}）") from e
            applied.append(c["id"])
        else:
            skipped.append(c["id"])
    validate_routing(routing)
    month = datetime.now().strftime("%Y-%m")
    header = "# task_type -> primary/backup (user-approved; changed only via apply_survey)\n"
    routing_path.write_text(header + yaml.safe_dump(routing, allow_unicode=True, sort_keys=False), encoding="utf-8")
    proposal.unlink()
    for note in (project_dir / PENDING_DIR).glob("*.md"):  # decided: nothing is waiting any more
        note.unlink()
    err = commit_and_push(project_dir, ["config/routing.yaml", f"config/{NAME}"], f"chore: apply model survey {month}", push)
    return {"applied": applied, "skipped": skipped, "push_error": err,
            "summary": f"已採用 {len(applied)} 項，維持原樣 {len(skipped)} 項"}


# -------------------------------------------------------------------- main
async def _run_claude(jm, workdir: Path, prompt: str) -> None:
    from .workers import WorkerCall

    model = load_models().get("claude", {}).get("standard")
    call = WorkerCall("claude", prompt, workdir, model, True, [], extra_allowed_tools=["WebSearch", "WebFetch"])
    res = await jm.submit(call, {"task_type": "survey", "tier": "standard", "brain": "survey"})
    while res.status == "running":
        res = await jm.get_result(res.job_id, 45)
    if res.status != "done":
        raise SurveyError(f"Claude 調查失敗（{res.status}）：{res.error}")


def main(argv: list[str] | None = None, *, project_dir: Path = PROJECT_DIR, jm=None, now: datetime | None = None,
         push: bool = True, log_dir: Path = LOG_DIR, probe: bool = True) -> int:
    from .jobs import JobManager

    project_dir = Path(project_dir)
    now = now or datetime.now()
    month = now.strftime("%Y-%m")
    report = project_dir / "reports" / f"model-survey-{month}.md"
    if report.exists():
        print(f"{month} 的調查已完成，略過。")
        return 0
    try:
        routing = _load(project_dir / "config" / "routing.yaml")
        prompt = build_survey_prompt(collect_local_facts(log_dir, probe), routing, load_models(), month,
                                     phases=load_phases(project_dir / "config" / "routing.yaml"))
        jm = jm or JobManager(hard_timeout_s=1800)
        # Claude reads the open web (WebSearch/WebFetch) and writes files, so it never works inside the project: a web page
        # that talks it into editing routing.yaml would take effect at once. It gets an empty scratch folder; only the two
        # files we expect are copied back, after the proposal has been validated.
        scratch = Path(tempfile.gettempdir()) / f"all-ai-survey-{uuid.uuid4().hex[:8]}"
        (scratch / "reports").mkdir(parents=True)
        (scratch / "config").mkdir()
        try:
            asyncio.run(_run_claude(jm, scratch, prompt))
            made_report, made_prop = scratch / "reports" / report.name, scratch / "config" / NAME
            if not made_report.exists():
                raise SurveyError(f"Claude 沒有產出 {report.name}")
            if not made_prop.exists():
                raise SurveyError(f"Claude 沒有產出 {NAME}")
            validate_proposal(made_prop)
            report.parent.mkdir(parents=True, exist_ok=True)
            _proposed(project_dir).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(made_report, report)
            shutil.copy2(made_prop, _proposed(project_dir))
            write_pending_note(project_dir, month, validate_proposal(_proposed(project_dir)))
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        err = commit_and_push(project_dir, [f"reports/{report.name}", f"config/{NAME}"],
                              f"docs: model survey {month}", push)
        if err:
            print(err, file=sys.stderr)
    except SurveyError as e:
        print(f"調查失敗：{e}", file=sys.stderr)
        return 1
    print(f"完成：{report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
