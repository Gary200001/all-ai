"""Call log: JSON Lines for machines, Markdown for people."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import LOG_DIR


@dataclass
class CallRecord:
    ts: str
    brain: str | None
    worker: str
    model: str | None
    tier: str | None
    task_type: str | None
    workdir: str
    task: str
    status: str
    result_full: str
    result_summary: str
    changes: dict
    seconds: float
    extra: dict = field(default_factory=dict)


def write(rec: CallRecord, log_dir: Path = LOG_DIR) -> None:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / "calls.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(rec), ensure_ascii=False) + "\n")
    md = (
        f"## {rec.ts} · {rec.brain or '?'} → {rec.worker} ({rec.model or '-'}, {rec.tier or '-'}) · {rec.status} · {rec.seconds:.1f}s\n"
        f"- 任務類型：{rec.task_type or '-'}\n"
        f"- 工作資料夾：{rec.workdir}\n"
        f"- 任務：{rec.task}\n"
        f"- 結果摘要：{rec.result_summary}\n"
        f"- 改動：{json.dumps(rec.changes, ensure_ascii=False)}\n\n"
    )
    with open(log_dir / "calls.md", "a", encoding="utf-8") as f:
        f.write(md)
