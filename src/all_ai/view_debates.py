"""Reading the call log for the dashboard's discussion tab: debates (every round, every participant) and ordinary calls."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from .config import LOG_DIR

TAIL_BYTES = 8_000_000  # only the end of a long log is read


def load_records(log_dir=LOG_DIR, days: int = 14, limit: int = 200) -> list[dict]:
    path = Path(log_dir) / "calls.jsonl"
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > TAIL_BYTES:
                f.seek(size - TAIL_BYTES)
                f.readline()  # the first line is probably cut in half
            raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    cutoff = datetime.now() - timedelta(days=days)
    out = []
    for line in raw.splitlines():
        try:
            r = json.loads(line)
            ts = datetime.fromisoformat(r["ts"])
        except (ValueError, KeyError, TypeError):
            continue
        if ts >= cutoff:
            out.append(r)
    out.sort(key=lambda r: r["ts"], reverse=True)
    return out[:limit]


def split(records: list[dict]) -> tuple[list[dict], list[dict]]:
    return ([r for r in records if r.get("task_type") == "debate"],
            [r for r in records if r.get("task_type") != "debate"])


def _clip(s: str, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n] + "…"


def debate_title(r: dict) -> str:
    return f"{r['ts'].replace('T', ' ')} · {_clip(r.get('task', ''), 50)} · {r.get('result_summary', '')}"


def call_title(r: dict) -> str:
    return (f"{r['ts'].replace('T', ' ')} · {r.get('brain') or '?'} → {r.get('worker')} · {r.get('status')} · "
            f"{_clip(r.get('task', ''), 40)}")


def format_debate(r: dict) -> str:
    head = f"題目：{r.get('task', '')}\n時間：{r['ts'].replace('T', ' ')}　參與：{r.get('worker')}　狀態：{r.get('status')}\n"
    try:
        transcript = json.loads(r.get("result_full") or "[]")
        if not isinstance(transcript, list):
            raise ValueError
    except ValueError:
        return head + "\n（原文不是可解析的格式，以下是原始內容）\n" + str(r.get("result_full", ""))
    parts, current = [head], None
    for item in transcript:
        if not isinstance(item, dict):
            continue
        rnd = item.get("round")
        if rnd != current:
            current = rnd
            parts.append(f"\n━━━ 第 {rnd} 輪 ━━━\n")
        if "participant" in item:
            parts.append(f"【{item['participant']}】\n{item.get('text', '')}\n")
        elif "summary" in item:
            s = item["summary"] if isinstance(item["summary"], dict) else {}
            parts.append("— 本輪整理 —")
            for a in s.get("agreed") or []:
                parts.append(f"  ✔ 共識：{a}")
            for d in s.get("disputed") or []:
                if isinstance(d, dict):
                    parts.append(f"  ✘ 爭議：{d.get('point', '')}")
                    pos = d.get("positions") if isinstance(d.get("positions"), dict) else {}
                    for who, v in pos.items():
                        if isinstance(v, dict):
                            reason = f"（{v.get('reason')}）" if v.get("reason") else ""
                            parts.append(f"      {who}：{v.get('position', '')}{reason}")
            parts.append("")
    return "\n".join(parts)
