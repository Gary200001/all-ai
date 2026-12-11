import subprocess
from pathlib import Path

import pytest
import yaml

from all_ai import view_routing as vr
from all_ai.survey import SurveyError

ROUTING = {
    "code_impl": {
        "primary": {"worker": "claude", "model": None, "tier": "standard", "reason": "實作", "paid": False},
        "backup": {"worker": "codex", "model": None, "tier": "standard", "reason": "備選", "paid": False},
    },
    "summarize_translate": {
        "primary": {"worker": "ollama", "model": "qwen-tw:latest", "tier": "light", "reason": "本地", "paid": False},
        "backup": {"worker": "gemini", "model": None, "tier": "light", "reason": "備選", "paid": False},
    },
}
MODELS = {"ollama": {"light": "qwen-tw:latest"}}


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, encoding="utf-8")


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "routing.yaml").write_text(vr.HEADER + yaml.safe_dump(ROUTING, allow_unicode=True, sort_keys=False), encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@t")
    git(tmp_path, "config", "user.name", "t")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "init")
    return tmp_path


def test_with_edit_changes_worker_and_resets_model():
    new = vr.with_edit(ROUTING, "summarize_translate", "primary", MODELS, worker="claude")
    assert new["summarize_translate"]["primary"]["worker"] == "claude"
    assert new["summarize_translate"]["primary"]["model"] is None  # a Claude entry must not keep Ollama's model name
    assert ROUTING["summarize_translate"]["primary"]["worker"] == "ollama"  # the input is untouched


def test_with_edit_to_ollama_uses_models_yaml_light_model():
    new = vr.with_edit(ROUTING, "code_impl", "backup", MODELS, worker="ollama", tier="light")
    e = new["code_impl"]["backup"]
    assert e["worker"] == "ollama" and e["model"] == "qwen-tw:latest"


def test_with_edit_never_touches_paid():
    new = vr.with_edit(ROUTING, "code_impl", "primary", MODELS, worker="codex", tier="heavy", reason="x")
    assert new["code_impl"]["primary"]["paid"] is False
    with pytest.raises(ValueError):
        vr.with_edit(ROUTING, "code_impl", "primary", MODELS, paid=True)


def test_describe_changes_lists_only_differences():
    new = vr.with_edit(ROUTING, "code_impl", "primary", MODELS, worker="codex")
    lines = vr.describe_changes(ROUTING, new)
    assert len(lines) == 1 and "code_impl" in lines[0] and "claude" in lines[0] and "codex" in lines[0]
    assert vr.describe_changes(ROUTING, ROUTING) == []


def test_save_writes_backs_up_and_commits_locally(proj):
    new = vr.with_edit(ROUTING, "code_impl", "primary", MODELS, worker="codex")
    res = vr.save(proj, new)
    assert res["changed"] and res["error"] is None
    text = (proj / "config" / "routing.yaml").read_text(encoding="utf-8")
    assert text.startswith("# task_type")
    assert yaml.safe_load(text)["code_impl"]["primary"]["worker"] == "codex"
    assert (proj / "config" / "routing.yaml.bak").exists()
    assert "claude" in (proj / "config" / "routing.yaml.bak").read_text(encoding="utf-8")
    log = git(proj, "log", "--format=%s", "-1").stdout
    assert "routing" in log
    assert git(proj, "show", "--name-only", "--format=", "HEAD").stdout.split() == ["config/routing.yaml"]
    assert git(proj, "status", "--porcelain", "--", "config/routing.yaml").stdout.strip() == ""


def test_save_with_no_change_does_nothing(proj):
    before = git(proj, "rev-parse", "HEAD").stdout
    assert vr.save(proj, ROUTING)["changed"] == []
    assert git(proj, "rev-parse", "HEAD").stdout == before
    assert not (proj / "config" / "routing.yaml.bak").exists()


def test_save_rejects_invalid_and_writes_nothing(proj):
    bad = vr.with_edit(ROUTING, "code_impl", "primary", MODELS, worker="codex")
    bad["code_impl"]["primary"]["worker"] = "grok"
    original = (proj / "config" / "routing.yaml").read_text(encoding="utf-8")
    with pytest.raises(SurveyError):
        vr.save(proj, bad)
    assert (proj / "config" / "routing.yaml").read_text(encoding="utf-8") == original


def test_save_rejects_paid_primary(proj):
    bad = vr.with_edit(ROUTING, "code_impl", "primary", MODELS, worker="codex")
    bad["code_impl"]["primary"]["paid"] = True
    with pytest.raises(SurveyError):
        vr.save(proj, bad)


def test_save_never_pushes(proj):
    new = vr.with_edit(ROUTING, "code_impl", "primary", MODELS, worker="codex")
    res = vr.save(proj, new)  # the temp repo has no remote: a push attempt would surface as an error
    assert res["error"] is None


PHASES = {"plan": {"tier": "heavy", "reason": "規劃"}, "execute": {"tier": "standard", "reason": "執行"}}


def test_save_preserves_phases(proj):
    path = proj / "config" / "routing.yaml"
    data = {**ROUTING, "phases": PHASES}
    path.write_text(vr.HEADER + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    new = vr.with_edit(vr.load(path), "code_impl", "primary", MODELS, worker="codex")
    vr.save(proj, new)
    assert vr.load(path)["phases"] == PHASES


def test_describe_changes_ignores_phases():
    assert vr.describe_changes({"phases": PHASES}, {"phases": PHASES}) == []


def test_task_rows_skip_reserved_keys():
    assert [k for k, _ in vr.task_items({"a": {}, "phases": {}, "changes": []})] == ["a"]
