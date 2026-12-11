"""Pick (worker, model) from task type / tier / explicit model."""
from __future__ import annotations

from dataclasses import dataclass

from .config import load_models, load_phases, load_routing


_TIERS = frozenset({"light", "standard", "heavy"})


class RoutingError(Exception):
    pass


@dataclass
class RouteEntry:
    worker: str
    model: str | None
    tier: str
    reason: str
    paid: bool


@dataclass
class TaskRoute:
    primary: RouteEntry
    backup: RouteEntry

    @property
    def backup_pair(self) -> tuple[str, str | None]:
        return (self.backup.worker, self.backup.model)


def _model_for(worker: str, tier: str, models: dict) -> str | None:
    tiers = models.get(worker, {})
    return tiers.get(tier) or tiers.get("standard") or tiers.get("light")


def tier_for_phase(phase: str | None, tier: str | None) -> str | None:
    """An explicit tier wins; otherwise the phase's tier from routing.yaml's phases table; None if neither."""
    if tier or not phase:
        return tier
    phases = load_phases()
    if phase not in phases:
        raise RoutingError(f"未知的階段 {phase}，可用：{', '.join(sorted(phases))}")
    entry = phases[phase]
    t = entry.get("tier") if isinstance(entry, dict) else None
    if t not in _TIERS:
        raise RoutingError(f"routing.yaml 的 phases.{phase} 設定有誤：tier 必須是 {', '.join(sorted(_TIERS))} 其中之一，收到 {t!r}")
    return t


def resolve(worker, task_type, tier, model):
    models = load_models()
    tier_arg = tier
    tier = tier or "standard"
    if model and worker:
        return worker, model
    if task_type:
        route = load_routing().get(task_type)
        if route is not None:
            if worker is None or model is None:
                for entry in (route.primary, route.backup):
                    if entry.paid or (worker and entry.worker != worker):
                        continue
                    return entry.worker, model or entry.model or _model_for(entry.worker, tier_arg or entry.tier, models)
                if worker is None:
                    raise RoutingError(f"任務類型 {task_type} 沒有可用（非付費）的選項")
    if worker is None:
        raise RoutingError("需要指定 worker 或有效的 task_type")
    return worker, model or _model_for(worker, tier, models)
