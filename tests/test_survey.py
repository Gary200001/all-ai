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
    def __init__(self, project, write=True):
        self.project, self.write, self.call = project, write, None

    async def submit(self, call, meta):
        from all_ai.jobs import JobResult

        self.call = call
        if self.write:
            (self.project / "reports" / "model-survey-2026-12.md").write_text("# 報告", "utf-8")
            (self.project / "config" / "routing.proposed.yaml").write_text(yaml.safe_dump(proposal(), allow_unicode=True), "utf-8")
        return JobResult("j", "done", "claude", answer="ok")

    async def get_result(self, job_id, wait_s=45):  # pragma: no cover
        raise AssertionError


def test_main_runs_claude_validates_and_commits(tmp_repo):
    (tmp_repo / "config" / "routing.proposed.yaml").unlink()
    jm = FakeJM(tmp_repo)
    rc = survey.main([], project_dir=tmp_repo, jm=jm, now=datetime(2026, 12, 1), push=False,
                     log_dir=tmp_repo / "nologs", probe=False)
    assert rc == 0
    assert jm.call.worker == "claude" and jm.call.allow_write and jm.call.workdir == tmp_repo
    assert set(jm.call.extra_allowed_tools) == {"WebSearch", "WebFetch"}
    log = subprocess.run(["git", "-C", str(tmp_repo), "log", "--format=%s", "-1"], capture_output=True, text=True).stdout
    assert "model survey" in log


def test_main_fails_when_proposal_missing(tmp_repo):
    (tmp_repo / "config" / "routing.proposed.yaml").unlink()
    rc = survey.main([], project_dir=tmp_repo, jm=FakeJM(tmp_repo, write=False), now=datetime(2026, 12, 1),
                     push=False, log_dir=tmp_repo / "nologs", probe=False)
    assert rc == 1
