"""Paths and yaml loading."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

PROJECT_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_DIR / "config"
RESERVED_KEYS = frozenset({"changes", "phases"})  # routing.yaml keys that are not task types
DEFAULT_PHASES: dict[str, dict] = {
    "plan": {"tier": "heavy", "reason": "確認目標與計畫"},
    "execute": {"tier": "standard", "reason": "照已同意的計畫執行"},
    "chore": {"tier": "light", "reason": "摘要、整理等雜事"},
}
LOG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "ai-relay" / "logs"


def _load_yaml(path: Path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_models(path: Path | None = None) -> dict[str, dict[str, str]]:
    return _load_yaml(path or CONFIG_DIR / "models.yaml")


def _entry(d: dict):
    from .routing import RouteEntry

    return RouteEntry(
        worker=d["worker"],
        model=d.get("model"),
        tier=d.get("tier", "standard"),
        reason=d.get("reason", ""),
        paid=bool(d.get("paid", False)),
    )


def load_routing(path: Path | None = None):
    from .routing import TaskRoute

    raw = _load_yaml(path or CONFIG_DIR / "routing.yaml")
    return {
        name: TaskRoute(primary=_entry(v["primary"]), backup=_entry(v["backup"]))
        for name, v in raw.items()
        if name not in RESERVED_KEYS
    }


def load_phases(path: Path | None = None) -> dict[str, dict]:
    """Phase -> tier table (the `phases` key of routing.yaml); the defaults when the key is missing."""
    import copy

    raw = _load_yaml(path or CONFIG_DIR / "routing.yaml")
    phases = raw.get("phases")
    return phases if isinstance(phases, dict) and phases else copy.deepcopy(DEFAULT_PHASES)
