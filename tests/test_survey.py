import json
import subprocess
from datetime import datetime, timedelta

import pytest
import yaml

from all_ai import survey
from all_ai.survey import SurveyError


def entry(worker="claude", model=None, tier="standard", paid=False):
    return {"worker": worker, "model": model, "tier": tier, "reason": "r", "paid": paid}


ROUTING = {"code_impl": {"primary": entry("claude", "sonnet"), "backup": entry("codex")},
           "ideation": {"primary": entry("codex"), "backup": entry("gemini")}}


def proposal(**over):
    d = yaml.safe_load(yaml.safe_dump(ROUTING))
    d["code_impl"]["primary"]["model"] = "opus"
    d["ideation"]["backup"]["worker"] = "claude"
    d["changes"] = [
        {"id": "c1", "task_type": "code_impl", "field": "primary.model", "old": "sonnet", "new": "opus", "reason": "更強"},
        {"id": "c2", "task_type": "ideation", "field": "backup.worker", "old": "gemini", "new": "claude", "reason": "備選"},
    ]
    d.update(over)
    return d


@pytest.fixture
def tmp_repo(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "reports").mkdir()
    (tmp_path / "config" / "routing.yaml").write_text(yaml.safe_dump(ROUTING, allow_unicode=True), "utf-8")
    (tmp_path / "config" / "routing.proposed.yaml").write_text(yaml.safe_dump(proposal(), allow_unicode=True), "utf-8")
    for cmd in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"], ["config", "commit.gpgsign", "false"],
                ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(tmp_path), *cmd], check=True, capture_output=True)
    return tmp_path


def write_log(d, rows):
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "calls.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def test_facts_counts_failures(tmp_path):
    now = datetime.now()
    write_log(tmp_path, [
        {"ts": now.isoformat(), "task_type": "code_impl", "status": "done", "tier": "standard", "seconds": 10},
        {"ts": now.isoformat(), "task_type": "code_impl", "status": "failed", "tier": "heavy", "seconds": 30},
        {"ts": (now - timedelta(days=60)).isoformat(), "task_type": "code_impl", "status": "failed", "tier": "standard", "seconds": 1},
        {"ts": now.isoformat(), "task_type": None, "status": "done", "tier": "light", "seconds": 1},
    ])
    u = survey.collect_local_facts(log_dir=tmp_path, probe=False)["usage"]
    assert u["code_impl"] == {"count": 2, "fail_rate": 0.5, "heavy_rate": 0.5, "mean_seconds": 20.0}
    assert None not in u


def test_facts_without_log(tmp_path):
    assert survey.collect_local_facts(log_dir=tmp_path, probe=False)["usage"] == {}


def test_proposal_valid(tmp_repo):
    survey.validate_proposal(tmp_repo / "config" / "routing.proposed.yaml")


def test_proposal_with_paid_primary_rejected(tmp_path):
    d = proposal()
    d["code_impl"]["primary"]["paid"] = True
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(d, allow_unicode=True), "utf-8")
    with pytest.raises(SurveyError, match="paid"):
        survey.validate_proposal(p)


def test_proposal_missing_keys_rejected(tmp_path):
    d = proposal()
    del d["code_impl"]["backup"]
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(d), "utf-8")
    with pytest.raises(SurveyError):
        survey.validate_proposal(p)


def test_proposal_change_missing_field_rejected(tmp_path):
    d = proposal()
    d["changes"][0].pop("new")
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(d), "utf-8")
    with pytest.raises(SurveyError):
        survey.validate_proposal(p)


def test_decisions_listing(tmp_repo):
    r = survey.decisions(tmp_repo)
    assert [c["id"] for c in r["choices"]] == ["c1", "c2"]
    assert r["choices"][0]["options"] == ["採用", "維持原樣"] and "opus" in r["choices"][0]["description"]


def test_decisions_none_pending(tmp_path):
    assert survey.decisions(tmp_path)["choices"] == []


def test_apply_only_accepted(tmp_repo):
    out = survey.apply_decisions(["c1"], tmp_repo, push=False)
    routing = yaml.safe_load((tmp_repo / "config" / "routing.yaml").read_text("utf-8"))
    assert routing["code_impl"]["primary"]["model"] == "opus"
    assert routing["ideation"]["backup"]["worker"] == "gemini"
    assert not (tmp_repo / "config" / "routing.proposed.yaml").exists()
    assert out["applied"] == ["c1"] and out["skipped"] == ["c2"]
    log = subprocess.run(["git", "-C", str(tmp_repo), "log", "--format=%s", "-1"], capture_output=True, text=True).stdout
    assert log.startswith("chore: apply model survey ")


def test_apply_unknown_id_ignored(tmp_repo):
    out = survey.apply_decisions(["zzz"], tmp_repo, push=False)
    assert out["applied"] == []


def test_apply_refuses_paid_primary(tmp_repo):
    d = proposal()
    d["changes"][0].update(field="primary.paid", new=True, old=False)
    (tmp_repo / "config" / "routing.proposed.yaml").write_text(yaml.safe_dump(d), "utf-8")
    with pytest.raises(SurveyError, match="paid"):
        survey.apply_decisions(["c1"], tmp_repo, push=False)


def test_pending_survey_none_when_no_proposal(tmp_path):
    assert survey.pending_survey(tmp_path) is None


def test_pending_survey_found(tmp_repo):
    assert survey.pending_survey(tmp_repo) == tmp_repo / "config" / "routing.proposed.yaml"


def test_main_skips_if_month_done(tmp_repo):
    now = datetime(2026, 12, 1)
    (tmp_repo / "reports" / "model-survey-2026-12.md").write_text("done", "utf-8")

    class Boom:
        def __getattr__(self, n):
            raise AssertionError("JobManager must not be used")

    assert survey.main([], project_dir=tmp_repo, jm=Boom(), now=now) == 0


def test_build_prompt_mentions_files_and_rules():
    p = survey.build_survey_prompt({"usage": {}}, {"code_impl": {}}, {"claude": {}}, month="2026-12")
    assert "model-survey-2026-12.md" in p and "routing.proposed.yaml" in p and "paid" in p


class FakeJM:
    def __init__(self, project, write=True, tamper=False, prop=None):
        self.project, self.write, self.tamper, self.prop, self.call = project, write, tamper, prop, None

    async def submit(self, call, meta):
        from all_ai.jobs import JobResult

        self.call = call
        if self.write:
            wd = call.workdir
            (wd / "reports").mkdir(exist_ok=True)
            (wd / "config").mkdir(exist_ok=True)
            (wd / "reports" / "model-survey-2026-12.md").write_text("# 報告", "utf-8")
            (wd / "config" / "routing.proposed.yaml").write_text(
                yaml.safe_dump(self.prop or proposal(), allow_unicode=True), "utf-8")
            if self.tamper:  # what a prompt-injected Claude might try
                (wd / "config" / "routing.yaml").write_text("hacked: true", "utf-8")
        return JobResult("j", "done", "claude", answer="ok")

    async def get_result(self, job_id, wait_s=45):  # pragma: no cover
        raise AssertionError


def test_main_runs_claude_validates_and_commits(tmp_repo):
    (tmp_repo / "config" / "routing.proposed.yaml").unlink()
    jm = FakeJM(tmp_repo)
    rc = survey.main([], project_dir=tmp_repo, jm=jm, now=datetime(2026, 12, 1), push=False,
                     log_dir=tmp_repo / "nologs", probe=False)
    assert rc == 0
    assert jm.call.worker == "claude" and jm.call.allow_write and jm.call.workdir != tmp_repo
    assert set(jm.call.extra_allowed_tools) == {"WebSearch", "WebFetch"}
    log = subprocess.run(["git", "-C", str(tmp_repo), "log", "--format=%s", "-1"], capture_output=True, text=True).stdout
    assert "model survey" in log


def test_main_fails_when_proposal_missing(tmp_repo):
    (tmp_repo / "config" / "routing.proposed.yaml").unlink()
    rc = survey.main([], project_dir=tmp_repo, jm=FakeJM(tmp_repo, write=False), now=datetime(2026, 12, 1),
                     push=False, log_dir=tmp_repo / "nologs", probe=False)
    assert rc == 1


# ---- audit fixes (2026-12-06)
def _git_out(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout


def test_commit_takes_only_the_named_paths(tmp_repo):
    (tmp_repo / "other.txt").write_text("the user's own staged work", "utf-8")
    subprocess.run(["git", "-C", str(tmp_repo), "add", "other.txt"], check=True, capture_output=True)
    (tmp_repo / "reports" / "r.md").write_text("report", "utf-8")
    survey.commit_and_push(tmp_repo, ["reports/r.md"], "docs: survey", push=False)
    assert _git_out(tmp_repo, "show", "--name-only", "--format=", "HEAD").split() == ["reports/r.md"]
    assert _git_out(tmp_repo, "diff", "--cached", "--name-only").split() == ["other.txt"]  # still waiting, untouched


def test_commit_survives_a_path_git_has_never_seen(tmp_repo):
    (tmp_repo / "reports" / "r.md").write_text("report", "utf-8")
    survey.commit_and_push(tmp_repo, ["reports/r.md", "config/never-existed.yaml"], "docs: survey", push=False)
    assert _git_out(tmp_repo, "show", "--name-only", "--format=", "HEAD").split() == ["reports/r.md"]


def test_survey_claude_works_in_a_scratch_folder_and_cannot_touch_the_live_config(tmp_repo):
    (tmp_repo / "config" / "routing.proposed.yaml").unlink()
    for cmd in (["add", "-A"], ["commit", "-qm", "no pending proposal"]):  # a clean start: the survey adds the proposal itself
        subprocess.run(["git", "-C", str(tmp_repo), *cmd], check=True, capture_output=True)
    before = (tmp_repo / "config" / "routing.yaml").read_text("utf-8")
    jm = FakeJM(tmp_repo, tamper=True)
    rc = survey.main([], project_dir=tmp_repo, jm=jm, now=datetime(2026, 12, 1), push=False,
                     log_dir=tmp_repo / "nologs", probe=False)
    assert rc == 0
    assert (tmp_repo / "config" / "routing.yaml").read_text("utf-8") == before
    assert not jm.call.workdir.resolve().is_relative_to(tmp_repo.resolve()) and not jm.call.workdir.exists()
    assert (tmp_repo / "reports" / "model-survey-2026-12.md").exists()
    assert survey.pending_survey(tmp_repo) is not None
    assert _git_out(tmp_repo, "show", "--name-only", "--format=", "HEAD").split() == [
        "config/routing.proposed.yaml", "reports/model-survey-2026-12.md"]


def test_survey_rejects_an_invalid_proposal_before_it_enters_the_project(tmp_repo):
    (tmp_repo / "config" / "routing.proposed.yaml").unlink()
    bad = proposal()
    bad["code_impl"]["primary"]["paid"] = True
    rc = survey.main([], project_dir=tmp_repo, jm=FakeJM(tmp_repo, prop=bad), now=datetime(2026, 12, 1), push=False,
                     log_dir=tmp_repo / "nologs", probe=False)
    assert rc == 1 and survey.pending_survey(tmp_repo) is None


@pytest.mark.parametrize("change", [
    {"task_type": "no_such_task", "field": "primary.model"},
    {"task_type": "code_impl", "field": "nope.model"},
    {"task_type": "code_impl", "field": "primary.model.deeper"},
    {"task_type": "code_impl", "field": "model"},
])
def test_malformed_change_is_a_survey_error_not_a_raw_exception(tmp_repo, change):
    d = proposal()
    d["changes"][0].update(change)
    (tmp_repo / "config" / "routing.proposed.yaml").write_text(yaml.safe_dump(d, allow_unicode=True), "utf-8")
    with pytest.raises(SurveyError):
        survey.apply_decisions(["c1"], tmp_repo, push=False)


@pytest.mark.parametrize("field,new,match", [
    ("primary.paid", False, "paid"), ("backup.paid", False, "paid"),     # the paid flag is never changed by a survey
    ("primary.worker", "chatgpt", "worker"), ("primary.tier", "ultra", "tier"),
])
def test_survey_cannot_change_paid_flag_or_introduce_unknown_worker_or_tier(tmp_repo, field, new, match):
    d = proposal()
    d["changes"][0].update(field=field, new=new, old="x")
    (tmp_repo / "config" / "routing.proposed.yaml").write_text(yaml.safe_dump(d, allow_unicode=True), "utf-8")
    with pytest.raises(SurveyError, match=match):
        survey.apply_decisions(["c1"], tmp_repo, push=False)


def test_routing_with_unknown_worker_or_tier_is_rejected(tmp_path):
    for key, bad in (("worker", "chatgpt"), ("tier", "ultra")):
        d = proposal()
        d["ideation"]["backup"][key] = bad
        p = tmp_path / f"{key}.yaml"
        p.write_text(yaml.safe_dump(d, allow_unicode=True), "utf-8")
        with pytest.raises(SurveyError, match=key):
            survey.validate_proposal(p)


def test_local_facts_survive_any_ollama_error(tmp_path, monkeypatch):
    async def boom():
        raise survey.ollama.OllamaError("Ollama 回應格式不符，沒有模型清單")

    monkeypatch.setattr(survey.ollama, "list_models", boom)
    monkeypatch.setattr(survey, "_versions", lambda: {})
    facts = survey.collect_local_facts(log_dir=tmp_path, probe=True)
    assert "模型清單" in facts["ollama_models"]


def test_routing_with_phases_is_valid():
    data = proposal()
    data["phases"] = {"plan": {"tier": "heavy"}}
    survey.validate_routing(data)


def test_routing_with_bad_phase_tier_rejected():
    data = proposal()
    data["phases"] = {"plan": {"tier": "ultra"}}
    with pytest.raises(SurveyError, match="plan"):
        survey.validate_routing(data)


# ---------------------------------------------------------------- phases in the survey
from all_ai.config import DEFAULT_PHASES, load_phases


def _phase_proposal(field="plan.tier", new="standard"):
    d = proposal()
    d["changes"] = [{"id": "p1", "task_type": "phases", "field": field, "old": "heavy", "new": new, "reason": "官網建議"}]
    return d


def test_build_prompt_mentions_phases_and_official_sites():
    p = survey.build_survey_prompt({}, {}, {}, "2026-12", phases=DEFAULT_PHASES)
    assert "phases" in p and "官網" in p and "plan.tier" in p and "execute" in p


def test_phase_change_accepted_and_applied(tmp_repo):
    (tmp_repo / "config" / "routing.proposed.yaml").write_text(yaml.safe_dump(_phase_proposal(), allow_unicode=True), "utf-8")
    survey.apply_decisions(["p1"], tmp_repo, push=False)
    phases = load_phases(tmp_repo / "config" / "routing.yaml")
    assert phases["plan"]["tier"] == "standard" and phases["execute"] == DEFAULT_PHASES["execute"]


def test_phase_change_with_bad_tier_rejected(tmp_repo):
    path = tmp_repo / "config" / "routing.yaml"
    before = path.read_text("utf-8")
    (tmp_repo / "config" / "routing.proposed.yaml").write_text(yaml.safe_dump(_phase_proposal(new="ultra"), allow_unicode=True), "utf-8")
    with pytest.raises(SurveyError, match="tier"):
        survey.apply_decisions(["p1"], tmp_repo, push=False)
    assert path.read_text("utf-8") == before


@pytest.mark.parametrize("field", ["plan.worker", "plan", "plan.tier.deeper", "nosuch.tier"])
def test_phase_change_on_unknown_field_rejected(tmp_repo, field):
    (tmp_repo / "config" / "routing.proposed.yaml").write_text(yaml.safe_dump(_phase_proposal(field=field), allow_unicode=True), "utf-8")
    with pytest.raises(SurveyError):
        survey.apply_decisions(["p1"], tmp_repo, push=False)


def test_planned_heavy_calls_are_not_counted_as_escalations(tmp_path):
    now = datetime.now().isoformat()
    write_log(tmp_path, [
        {"ts": now, "task_type": "code_impl", "status": "done", "tier": "heavy", "seconds": 1, "extra": {"phase": "plan"}},
        {"ts": now, "task_type": "code_impl", "status": "done", "tier": "heavy", "seconds": 1, "extra": {}},
        {"ts": now, "task_type": "code_impl", "status": "done", "tier": "standard", "seconds": 1},
        {"ts": now, "task_type": "code_impl", "status": "done", "tier": "standard", "seconds": 1, "extra": {"phase": "execute"}},
    ])
    u = survey.collect_local_facts(log_dir=tmp_path, probe=False)["usage"]["code_impl"]
    assert u["count"] == 4 and u["heavy_rate"] == round(1 / 3, 3) and u["plan_count"] == 1


def test_survey_prompt_does_not_repeat_phases_inside_the_routing_dump():
    p = survey.build_survey_prompt({}, {"code_impl": {}, "phases": DEFAULT_PHASES}, {}, "2026-12", phases=DEFAULT_PHASES)
    assert p.count("execute:") == 1


# ---------------------------------------------------------------- 待決定 folder
def _run_main(tmp_repo, prop=None):
    (tmp_repo / "config" / "routing.proposed.yaml").unlink()
    return survey.main([], project_dir=tmp_repo, jm=FakeJM(tmp_repo, prop=prop), now=datetime(2026, 12, 1),
                       push=False, log_dir=tmp_repo / "nologs", probe=False)


def test_survey_writes_a_pending_note_for_the_user(tmp_repo):
    assert _run_main(tmp_repo) == 0
    note = (tmp_repo / "待決定" / "2026-12.md").read_text("utf-8")
    assert "c1" in note and "code_impl" in note and "採用" in note


def test_suggestions_appear_in_the_note_and_in_decisions(tmp_repo):
    prop = proposal(suggestions=["新增階段 review：審查用 heavy（Anthropic 官網建議）"])
    assert _run_main(tmp_repo, prop) == 0
    assert "新增階段 review" in (tmp_repo / "待決定" / "2026-12.md").read_text("utf-8")
    assert survey.decisions(tmp_repo)["suggestions"] == prop["suggestions"]


def test_no_note_when_nothing_to_decide(tmp_repo):
    assert _run_main(tmp_repo, proposal(changes=[])) == 0
    assert not (tmp_repo / "待決定" / "2026-12.md").exists()


def test_applying_the_survey_removes_the_pending_note(tmp_repo):
    note = tmp_repo / "待決定" / "2026-12.md"
    note.parent.mkdir()
    note.write_text("x", "utf-8")
    survey.apply_decisions(["c1"], tmp_repo, push=False)
    assert not note.exists()


def test_suggestions_must_be_a_list_of_text(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(proposal(suggestions="not a list"), allow_unicode=True), "utf-8")
    with pytest.raises(SurveyError, match="suggestions"):
        survey.validate_proposal(p)
