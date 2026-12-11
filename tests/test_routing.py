import pytest

from all_ai import routing
from all_ai.routing import RouteEntry, RoutingError, TaskRoute, resolve

MODELS = {
    "claude": {"light": "haiku", "standard": "sonnet", "heavy": "opus"},
    "ollama": {"light": "qwen-tw:latest"},
}


def _e(worker, model, tier="standard", paid=False):
    return RouteEntry(worker, model, tier, "r", paid)


@pytest.fixture(autouse=True)
def _models(monkeypatch):
    monkeypatch.setattr(routing, "load_models", lambda: MODELS)


@pytest.fixture
def routing_fixture(monkeypatch):
    table = {
        "summarize_translate": TaskRoute(_e("ollama", "qwen-tw:latest", "light"), _e("claude", None, "light")),
        "code_impl": TaskRoute(_e("claude", "sonnet"), _e("codex", None)),
    }
    monkeypatch.setattr(routing, "load_routing", lambda path=None: table)
    return table


@pytest.fixture
def routing_with_paid_primary(monkeypatch):
    table = {"ideation": TaskRoute(_e("codex", "x", paid=True), _e("gemini", "g"))}
    monkeypatch.setattr(routing, "load_routing", lambda path=None: table)
    return table


@pytest.fixture
def routing_all_paid(monkeypatch):
    table = {"ideation": TaskRoute(_e("codex", "x", paid=True), _e("gemini", "g", paid=True))}
    monkeypatch.setattr(routing, "load_routing", lambda path=None: table)
    return table


def test_explicit_model_wins(routing_fixture):
    assert resolve("claude", "code_impl", "light", "opus") == ("claude", "opus")


def test_task_type_uses_primary(routing_fixture):
    assert resolve(None, "summarize_translate", None, None) == ("ollama", "qwen-tw:latest")


def test_paid_primary_falls_to_backup(routing_with_paid_primary):
    w, m = resolve(None, "ideation", None, None)
    assert (w, m) == routing_with_paid_primary["ideation"].backup_pair


def test_unknown_task_type_uses_tier(routing_fixture):
    assert resolve("claude", "nope", "heavy", None) == ("claude", "opus")


def test_default_tier_is_standard(routing_fixture):
    assert resolve("claude", None, None, None) == ("claude", "sonnet")


def test_all_paid_raises(routing_all_paid):
    with pytest.raises(RoutingError):
        resolve(None, "ideation", None, None)


def test_real_routing_yaml_loads_and_has_no_paid_primary():
    from all_ai.config import load_routing

    table = load_routing()
    assert {"figure_critique", "code_impl", "debugging", "ideation", "long_reading",
            "academic_writing", "summarize_translate", "data_tidy"} <= set(table)
    assert all(not t.primary.paid for t in table.values())


def test_task_type_without_entry_for_requested_worker_uses_tier(routing_fixture, monkeypatch):
    monkeypatch.setattr(routing, "load_models", lambda: {**MODELS, "gemini": {"standard": "g-std"}})
    # code_impl routes claude/codex only; asking for gemini must fall back to gemini's tier model
    assert resolve("gemini", "code_impl", None, None) == ("gemini", "g-std")


def test_explicit_tier_beats_route_tier_when_route_has_no_model(monkeypatch):
    table = {"code_impl": TaskRoute(_e("claude", None, "standard"), _e("codex", None))}
    monkeypatch.setattr(routing, "load_routing", lambda path=None: table)
    assert resolve("claude", "code_impl", "heavy", None) == ("claude", "opus")
    assert resolve("claude", "code_impl", None, None) == ("claude", "sonnet")


# ---------------------------------------------------------------- phases
from all_ai.config import DEFAULT_PHASES, load_phases, load_routing as real_load_routing

_CODE_IMPL = ("code_impl:\n  primary: {worker: claude, tier: standard, paid: false}\n"
              "  backup: {worker: codex, tier: standard, paid: false}\n")


def test_load_phases_reads_routing_yaml(tmp_path):
    p = tmp_path / "routing.yaml"
    p.write_text("phases:\n  plan: {tier: heavy, reason: x}\n", encoding="utf-8")
    assert load_phases(p)["plan"]["tier"] == "heavy"


def test_load_phases_defaults_when_missing(tmp_path):
    p = tmp_path / "routing.yaml"
    p.write_text(_CODE_IMPL, encoding="utf-8")
    assert load_phases(p) == DEFAULT_PHASES


def test_load_routing_skips_phases(tmp_path):
    p = tmp_path / "routing.yaml"
    p.write_text(_CODE_IMPL + "phases:\n  plan: {tier: heavy}\n", encoding="utf-8")
    assert set(real_load_routing(p)) == {"code_impl"}


@pytest.fixture
def _phases(monkeypatch):
    monkeypatch.setattr(routing, "load_phases", lambda: DEFAULT_PHASES)


def test_phase_plan_maps_to_heavy(_phases):
    assert routing.tier_for_phase("plan", None) == "heavy"


def test_no_phase_keeps_tier(_phases):
    assert routing.tier_for_phase(None, None) is None
    assert routing.tier_for_phase(None, "light") == "light"


def test_explicit_tier_beats_phase(_phases):
    assert routing.tier_for_phase("plan", "light") == "light"


def test_unknown_phase_is_an_error(_phases):
    with pytest.raises(RoutingError, match="planning.*chore, execute, plan"):
        routing.tier_for_phase("planning", None)


def test_empty_phase_string_means_no_phase(_phases):
    assert routing.tier_for_phase("", None) is None


def test_partial_phases_table_keeps_defaults_for_missing_phases(tmp_path):
    p = tmp_path / "routing.yaml"
    p.write_text("phases:\n  plan: {tier: standard, reason: x}\n", encoding="utf-8")
    ph = load_phases(p)
    assert ph["plan"]["tier"] == "standard" and ph["execute"] == DEFAULT_PHASES["execute"]


@pytest.mark.parametrize("bad", ["plan: {reason: x}", "plan: {tier: heavvy}", "plan: heavy"])
def test_hand_broken_phase_is_a_routing_error(tmp_path, monkeypatch, bad):
    p = tmp_path / "routing.yaml"
    p.write_text("phases:\n  " + bad + "\n", encoding="utf-8")
    monkeypatch.setattr(routing, "load_phases", lambda: load_phases(p))
    with pytest.raises(RoutingError, match="plan"):
        routing.tier_for_phase("plan", None)
