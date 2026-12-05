"""Debate engine: relay-hosted, read-only, Ollama condenses consensus after each round."""
from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import logbook, ollama
from .config import LOG_DIR
from .routing import resolve
from .workers import WorkerCall

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
LABELS = "ABC"


@dataclass
class Option:
    label: str
    participant: str
    position: str
    reason: str


@dataclass
class Disputed:
    point: str
    options: list[Option]


@dataclass
class DebateResult:
    status: str = "done"
    agreed: list[str] = field(default_factory=list)
    disputed: list[Disputed] = field(default_factory=list)
    rounds: int = 0
    per_participant: dict[str, dict] = field(default_factory=dict)
    transcript_log_id: str = ""
    error: str | None = None


def _round1_prompt(topic: str, file_refs: str) -> str:
    return (f"主題：{topic}\n{file_refs}\n你是辯論參與者之一。請獨立提出具體、可執行的修改意見，條列，每點一兩句理由。"
            "你只能讀取，不要修改任何檔案。")


def _later_prompt(topic: str, file_refs: str, agreed: list[str], others: dict[str, str]) -> str:
    agreed_txt = "\n".join(f"- {a}" for a in agreed) or "（尚無）"
    others_txt = "\n\n".join(f"【{p} 最新意見】\n{t}" for p, t in others.items())
    return (f"主題：{topic}\n{file_refs}\n目前共識清單：\n{agreed_txt}\n\n{others_txt}\n\n"
            "請逐點回應對方，每行用下列標記開頭：\n同意: ...\n不同意: ...（說明理由）\n新提議: ...\n"
            "你只能讀取，不要修改任何檔案。")


def _summary_prompt(topic: str, agreed: list[str], latest: dict[str, str]) -> str:
    body = "\n\n".join(f"【{p}】\n{t}" for p, t in latest.items())
    return (f"以下是各參與者在「{topic}」的最新意見。目前已確認的共識：{json.dumps(agreed, ensure_ascii=False)}。\n"
            "請整理，只回 JSON：{\"agreed\": [共識條目...], \"disputed\": [{\"point\": \"爭點\", "
            "\"positions\": {\"參與者名\": {\"position\": \"立場\", \"reason\": \"一兩句理由\"}}}]}。"
            "agreed 要包含先前共識加上這輪新達成的；雙方都同意的放 agreed，仍有分歧的放 disputed。\n\n" + body)


def _to_disputed(raw: list[dict], participants: list[str]) -> list[Disputed]:
    out = []
    for d in raw:
        opts = []
        for p in participants:
            pos = d.get("positions", {}).get(p)
            if pos:
                opts.append(Option(LABELS[len(opts)], p, pos.get("position", ""), pos.get("reason", "")))
        out.append(Disputed(d.get("point", ""), opts))
    return out


async def _finish(jm, res, wait_s: float = 45):
    while res.status == "running":
        res = await jm.get_result(res.job_id, wait_s)
    return res


async def run_debate(topic: str, participants: list[str], workdir: Path, files: list[Path], max_rounds: int,
                     tier: str | None, task_type: str | None, jm, log_dir: Path = LOG_DIR) -> DebateResult:
    max_rounds = max(1, min(int(max_rounds), 4))
    workdir = Path(workdir)
    images = [Path(f) for f in files if Path(f).suffix.lower() in IMAGE_EXT]
    others_files = [Path(f) for f in files if Path(f).suffix.lower() not in IMAGE_EXT]
    file_refs = ("請閱讀這些檔案：" + "、".join(str(f) for f in others_files)) if others_files else ""
    models = {p: resolve(p, task_type, tier, None)[1] for p in participants}
    result = DebateResult(transcript_log_id=uuid.uuid4().hex[:12],
                          per_participant={p: {"model": models[p], "seconds": 0.0} for p in participants})
    transcript: list[dict] = []
    agreed: list[str] = []
    latest: dict[str, str] = {}
    start = datetime.now().isoformat(timespec="seconds")

    for rnd in range(1, max_rounds + 1):
        prompts = {}
        for p in participants:
            if rnd == 1:
                prompts[p] = _round1_prompt(topic, file_refs)
            else:
                prompts[p] = _later_prompt(topic, file_refs, agreed, {q: t for q, t in latest.items() if q != p})

        async def one(p):
            call = WorkerCall(p, prompts[p], workdir, models[p], False, images)
            meta = {"task_type": task_type, "tier": tier or "standard", "brain": "debate"}
            return p, await _finish(jm, await jm.submit(call, meta))

        outcomes = await asyncio.gather(*[one(p) for p in participants])
        new_latest = {}
        for p, r in outcomes:
            result.per_participant[p]["seconds"] = round(result.per_participant[p]["seconds"] + r.seconds, 2)
            if r.status != "done":
                result.status = r.status
                result.error = f"{p} 失敗（{r.status}）：{r.error or ''}".strip()
                result.rounds = rnd
                _log(result, topic, transcript, start, log_dir)
                return result
            new_latest[p] = r.answer
            transcript.append({"round": rnd, "participant": p, "text": r.answer})
        latest = new_latest
        result.rounds = rnd

        try:
            data = json.loads(await ollama.ask(_summary_prompt(topic, agreed, latest), json_mode=True))
            if not isinstance(data, dict):
                raise ValueError("not an object")
            agreed = [str(a) for a in data.get("agreed", [])]
            result.agreed = agreed
            result.disputed = _to_disputed(data.get("disputed", []), participants)
        except (ollama.OllamaDown, ValueError) as e:
            result.agreed = []
            result.error = ("Ollama 服務沒有回應，未整理共識" if isinstance(e, ollama.OllamaDown)
                            else "Ollama 回傳格式錯誤，未整理共識")
            result.disputed = [Disputed("（未整理）各方最新原始意見",
                                        [Option(LABELS[i], p, t, "") for i, (p, t) in enumerate(latest.items())])]
            break
        transcript.append({"round": rnd, "summary": data})
        if not result.disputed:
            break

    _log(result, topic, transcript, start, log_dir)
    return result


def _log(result: DebateResult, topic: str, transcript: list[dict], start: str, log_dir: Path) -> None:
    try:
        logbook.write(logbook.CallRecord(
            ts=start, brain="debate", worker="+".join(result.per_participant), model=None, tier=None,
            task_type="debate", workdir="", task=topic, status=result.status,
            result_full=json.dumps(transcript, ensure_ascii=False),
            result_summary=f"{result.rounds} 輪，共識 {len(result.agreed)} 項，未決 {len(result.disputed)} 點",
            changes={}, seconds=sum(v["seconds"] for v in result.per_participant.values()),
            extra={"transcript_log_id": result.transcript_log_id}), log_dir)
    except OSError:
        pass
