import json

import pytest

from all_ai import debate as debate_mod
from all_ai import server
from all_ai.debate import run_debate
from all_ai.jobs import JobResult
from all_ai.ollama import OllamaDown


class StubJM:
    """Answers per worker; counts rounds per worker. fail: {worker: status}."""

    def __init__(self, fail=None):
        self.calls = []
        self.round = {}
        self.fail = fail or {}

    async def submit(self, call, meta):
        self.calls.append(call)
        n = self.round[call.worker] = self.round.get(call.worker, 0) + 1
        if call.worker in self.fail:
            return JobResult("j", self.fail[call.worker], call.worker, call.model, error="額度用完")
        return JobResult("j", "done", call.worker, call.model, answer=f"{call.worker}-R{n}-意見", seconds=1.0)

    async def get_result(self, job_id, wait_s=45):  # pragma: no cover
        raise AssertionError("not expected")


def ollama_script(monkeypatch, outputs):
    """outputs: list of dicts returned in order (as JSON text) after each round."""
    it = iter(outputs)
    prompts = []

    async def fake_ask(task, text=None, **kw):
        prompts.append((task, text))
        assert kw.get("json_mode") is True
        return json.dumps(next(it), ensure_ascii=False)

    monkeypatch.setattr(debate_mod.ollama, "ask", fake_ask)
    return prompts


DISPUTE = {"agreed": ["共識A"], "disputed": [{"point": "配色", "positions": {
    "codex": {"position": "用藍色", "reason": "對比高"}, "claude": {"position": "用綠色", "reason": "色盲友善"}}}]}
AGREED = {"agreed": ["共識A", "共識B"], "disputed": []}


@pytest.fixture
def wd(tmp_path):
    d = tmp_path / "w"
    d.mkdir()
    return d


def run(jm, wd, **kw):
    args = dict(topic="這張圖怎麼改", participants=["codex", "claude"], workdir=wd, files=[], max_rounds=2,
                tier="light", task_type="figure_critique", jm=jm, log_dir=wd.parent / "logs")
    args.update(kw)
    return run_debate(**args)


async def test_stops_when_all_agreed(wd, monkeypatch):
    ollama_script(monkeypatch, [AGREED])
    r = await run(StubJM(), wd)
    assert r.rounds == 1 and r.agreed == ["共識A", "共識B"] and r.disputed == []


async def test_respects_max_rounds(wd, monkeypatch):
    ollama_script(monkeypatch, [DISPUTE] * 6)
    assert (await run(StubJM(), wd)).rounds == 2
    jm = StubJM()
    assert (await run(jm, wd, max_rounds=9)).rounds == 4


async def test_round2_prompt_has_only_latest_and_agreed(wd, monkeypatch):
    ollama_script(monkeypatch, [DISPUTE, AGREED])
    jm = StubJM()
    await run(jm, wd)
    claude_r2 = [c for c in jm.calls if c.worker == "claude"][1].task
    assert "claude-R1-意見" not in claude_r2
    assert "codex-R1-意見" in claude_r2
    assert "共識A" in claude_r2
    for tag in ("同意:", "不同意:", "新提議:"):
        assert tag in claude_r2


async def test_round1_prompts_are_independent(wd, monkeypatch):
    ollama_script(monkeypatch, [AGREED])
    jm = StubJM()
    await run(jm, wd)
    assert all("-R1-意見" not in c.task for c in jm.calls)


async def test_disputed_become_labeled_options(wd, monkeypatch):
    ollama_script(monkeypatch, [DISPUTE, DISPUTE])
    r = await run(StubJM(), wd)
    d = r.disputed[0]
    assert d.point == "配色"
    assert [o.label for o in d.options] == ["A", "B"]
    assert d.options[0].participant == "codex" and d.options[0].position == "用藍色"
    assert d.options[1].reason == "色盲友善"


async def test_participants_readonly_and_models_resolved(wd, monkeypatch):
    ollama_script(monkeypatch, [AGREED])
    jm = StubJM()
    r = await run(jm, wd)
    assert all(c.allow_write is False for c in jm.calls)
    assert r.per_participant["codex"]["model"] == jm.calls[0].model
    assert r.per_participant["claude"]["seconds"] == 1.0


async def test_images_and_files_split(wd, monkeypatch):
    ollama_script(monkeypatch, [AGREED])
    (wd / "a.png").write_bytes(b"x")
    (wd / "n.md").write_text("n")
    jm = StubJM()
    await run(jm, wd, files=[wd / "a.png", wd / "n.md"])
    assert jm.calls[0].images == [wd / "a.png"]
    assert str(wd / "n.md") in jm.calls[0].task


async def test_participant_failure_ends_debate(wd, monkeypatch):
    ollama_script(monkeypatch, [])
    jm = StubJM(fail={"codex": "quota_exhausted"})
    r = await run(jm, wd)
    assert "codex" in r.error and r.status == "quota_exhausted"
    assert {c.worker for c in jm.calls} == {"codex", "claude"}


async def test_ollama_down_returns_raw_positions(wd, monkeypatch):
    async def down(*a, **k):
        raise OllamaDown()

    monkeypatch.setattr(debate_mod.ollama, "ask", down)
    r = await run(StubJM(), wd)
    assert r.agreed == [] and "Ollama" in r.error
    assert "codex-R1-意見" in json.dumps([o.position for d in r.disputed for o in d.options], ensure_ascii=False)


async def test_transcript_logged(wd, monkeypatch):
    ollama_script(monkeypatch, [AGREED])
    r = await run(StubJM(), wd)
    text = (wd.parent / "logs" / "calls.jsonl").read_text("utf-8")
    assert r.transcript_log_id in text and "codex-R1-意見" in text


async def test_tool_rejects_one_participant(wd, monkeypatch):
    monkeypatch.delenv("ALL_AI_CALLEE", raising=False)
    r = await server.debate("t", str(wd), participants=["claude"])
    assert r["status"] == "failed"


async def test_tool_rejects_unknown_participant_and_four(wd, monkeypatch):
    monkeypatch.delenv("ALL_AI_CALLEE", raising=False)
    assert (await server.debate("t", str(wd), participants=["claude", "grok"]))["status"] == "failed"
    assert (await server.debate("t", str(wd), participants=["claude", "codex", "gemini", "claude"]))["status"] == "failed"


async def test_tool_callee_refused(wd, monkeypatch):
    monkeypatch.setenv("ALL_AI_CALLEE", "1")
    assert (await server.debate("t", str(wd)))["status"] == "refused"


async def test_tool_clamps_rounds_and_returns_dict(wd, monkeypatch):
    monkeypatch.delenv("ALL_AI_CALLEE", raising=False)
    seen = {}

    async def fake(**kw):
        seen.update(kw)
        return debate_mod.DebateResult(status="done", agreed=["x"], disputed=[], rounds=1,
                                       per_participant={}, transcript_log_id="id")

    monkeypatch.setattr(server.debate_mod, "run_debate", fake)
    server.set_job_manager(StubJM())
    r = await server.debate("t", str(wd), max_rounds=99)
    server.set_job_manager(None)
    assert seen["max_rounds"] == 4 and r["agreed"] == ["x"] and r["status"] == "done"


@pytest.mark.parametrize("bad", ["[1, 2]", "not json", '"str"'])
async def test_non_object_ollama_json_falls_back(wd, monkeypatch, bad):
    async def ask(*a, **k):
        return bad

    monkeypatch.setattr(debate_mod.ollama, "ask", ask)
    r = await run(StubJM(), wd)
    assert r.agreed == [] and "Ollama" in r.error and r.disputed


# ---- audit fixes (2026-12-06)
@pytest.mark.parametrize("bad", [
    {},                                                   # no keys: must not read as "everyone agrees"
    {"agreed": [], "disputed": [1]},                      # non-object dispute
    {"agreed": "x", "disputed": []},                      # agreed is not a list
    {"agreed": [], "disputed": "x"},                      # disputed is not a list
    {"agreed": [], "disputed": [{"point": "p", "positions": {"codex": "just text"}}]},   # position is not an object
    {"agreed": [], "disputed": [{"point": "p", "positions": []}]},                       # positions is not an object
])
async def test_wrong_shaped_ollama_json_keeps_raw_opinions(wd, monkeypatch, bad):
    ollama_script(monkeypatch, [bad])
    r = await run(StubJM(), wd)
    assert r.agreed == [] and "格式" in r.error and r.rounds == 1
    assert [o.participant for o in r.disputed[0].options] == ["codex", "claude"]
    assert "codex-R1-意見" in r.disputed[0].options[0].position


async def test_ollama_http_error_keeps_raw_opinions(wd, monkeypatch):
    from all_ai.ollama import OllamaError

    async def boom(*a, **k):
        raise OllamaError("Ollama 回應錯誤 500：boom")

    monkeypatch.setattr(debate_mod.ollama, "ask", boom)
    r = await run(StubJM(), wd)
    assert "500" in r.error and r.disputed and r.agreed == []


async def test_valid_empty_disputed_still_means_agreement(wd, monkeypatch):
    ollama_script(monkeypatch, [{"agreed": ["只有共識"], "disputed": []}])
    r = await run(StubJM(), wd)
    assert r.agreed == ["只有共識"] and r.disputed == [] and r.error is None


def test_later_round_prompt_stays_under_the_windows_command_line_limit():
    long = {"codex": "字" * 18000, "gemini": "x" * 18000}
    p = debate_mod._later_prompt("主題", "", ["共識"], long)
    assert len(p) < 20000 and "已截斷" in p


async def test_three_way_debate_with_long_answers_does_not_overflow(wd, monkeypatch):
    ollama_script(monkeypatch, [DISPUTE, AGREED])

    class Long(StubJM):
        async def submit(self, call, meta):
            r = await super().submit(call, meta)
            r.answer = "長" * 18000
            return r

    jm = Long()
    await run(jm, wd, participants=["codex", "claude", "gemini"])
    assert max(len(c.task) for c in jm.calls) < 28000
