"""Editing the routing table from the dashboard. Only ever called by a person pressing Save: it is not an MCP tool,
so nothing a worker reads or says can reach it. Reuses the survey's validation and its local-commit helper."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

from .config import RESERVED_KEYS
from .survey import SurveyError, commit_and_push, validate_routing

HEADER = "# task_type -> primary/backup (user-approved; changed only via apply_survey)\n"
WORKER_CHOICES = ("claude", "codex", "gemini", "ollama")
TIER_CHOICES = ("light", "standard", "heavy")
_EDITABLE = {"worker", "tier", "reason"}


def load(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def with_edit(routing: dict, task: str, side: str, models: dict, **fields) -> dict:
    """Return a copy of `routing` with one entry changed. `paid` and unknown fields can never be set here."""
    bad = set(fields) - _EDITABLE
    if bad:
        raise ValueError(f"不能修改的欄位：{sorted(bad)}")
    new = copy.deepcopy(routing)
    entry = new[task][side]
    old_worker = entry.get("worker")
    for k, v in fields.items():
        if v is not None:
            entry[k] = v
    if entry.get("worker") != old_worker:  # the model name belongs to the old worker, so it must not carry over
        entry["model"] = (models.get("ollama") or {}).get("light") if entry["worker"] == "ollama" else None
    return new


def task_items(routing: dict) -> list[tuple[str, dict]]:
    """The task-type rows of a routing table: reserved keys (changes, phases) are not tasks."""
    return [(k, v) for k, v in routing.items() if k not in RESERVED_KEYS]


def describe_changes(old: dict, new: dict) -> list[str]:
    lines = []
    for task, v in task_items(new):
        for side in ("primary", "backup"):
            a, b = (old.get(task) or {}).get(side) or {}, v.get(side) or {}
            diffs = [f"{k} {a.get(k)} → {b.get(k)}" for k in ("worker", "tier", "reason") if a.get(k) != b.get(k)]
            if diffs:
                lines.append(f"{task}.{side}：" + "，".join(diffs))
    return lines


def save(project_dir: Path, new_routing: dict) -> dict:
    """Validate, keep one backup, write, and commit locally (never pushes). Raises SurveyError on invalid data."""
    project_dir = Path(project_dir)
    path = project_dir / "config" / "routing.yaml"
    validate_routing(new_routing)
    old = load(path)
    changes = describe_changes(old, new_routing)
    if not changes:
        return {"changed": [], "error": None}
    original = path.read_text(encoding="utf-8")
    (project_dir / "config" / "routing.yaml.bak").write_text(original, encoding="utf-8")
    path.write_text(HEADER + yaml.safe_dump(new_routing, allow_unicode=True, sort_keys=False), encoding="utf-8")
    msg = "routing: " + "；".join(changes)[:200]
    err = commit_and_push(project_dir, ["config/routing.yaml"], msg, push=False)
    return {"changed": changes, "error": err}
