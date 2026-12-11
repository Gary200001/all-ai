import asyncio
import subprocess
import sys
import time
from pathlib import Path

import pytest

from all_ai.jobs import JobManager
from all_ai.workers import WorkerCall

FAKE = str(Path(__file__).parent / "fake_cli.py")


def builder(call, out_file):
    return [sys.executable, FAKE, call.task]


def call(task, worker="claude", wd=None):
    return WorkerCall(worker, task, wd, None, True, [])


@pytest.fixture
def wd(tmp_path):
    d = tmp_path / "我的 工作"
    d.mkdir()
    return d


@pytest.fixture
def logs(tmp_path):
    return tmp_path / "logs"


def make(logs, **kw):
    return JobManager(argv_builder=builder, log_dir=logs, **kw)


def alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out


async def test_fast_job_returns_done(logs, wd):
    r = await make(logs).submit(call("echo:完成", wd=wd), {})
    assert r.status == "done" and r.answer == "完成" and r.worker == "claude"


async def test_slow_job_returns_running_then_done(logs, wd):
    m = make(logs, wait_s=0.2)
    r = await m.submit(call("sleep:1", wd=wd), {})
    assert r.status == "running" and r.job_id
    assert (await m.get_result(r.job_id, wait_s=5)).status == "done"


async def test_unknown_job_id(logs):
    r = await make(logs).get_result("nope", wait_s=0)
    assert r.status == "failed" and "nope" in r.error


async def test_hard_timeout_kills_tree(logs, wd, tmp_path, monkeypatch):
    pidf = tmp_path / "pid"
    monkeypatch.setenv("FAKE_PID_FILE", str(pidf))
    m = make(logs, wait_s=10, hard_timeout_s=1)
    r = await m.submit(call("grandchild_sleep:30", wd=wd), {})
    assert r.status == "timeout"
    await asyncio.sleep(0.5)
    assert not alive(int(pidf.read_text()))


async def test_cancel_kills_tree(logs, wd, tmp_path, monkeypatch):
    pidf = tmp_path / "pid"
    monkeypatch.setenv("FAKE_PID_FILE", str(pidf))
    m = make(logs, wait_s=0.5)
    r = await m.submit(call("grandchild_sleep:30", wd=wd), {})
    assert r.status == "running"
    c = await m.cancel(r.job_id)
    assert c.status == "cancelled"
    await asyncio.sleep(0.5)
    assert not alive(int(pidf.read_text()))


async def test_same_worker_serialised_different_parallel(logs, wd):
    m = make(logs)
    t = time.perf_counter()
    await asyncio.gather(m.submit(call("sleep:0.6", "claude", wd), {}), m.submit(call("sleep:0.6", "claude", wd), {}))
    assert time.perf_counter() - t >= 1.2
    t = time.perf_counter()
    await asyncio.gather(m.submit(call("sleep:0.6", "claude", wd), {}), m.submit(call("sleep:0.6", "codex", wd), {}))
    assert time.perf_counter() - t < 1.1


async def test_quota_error_no_retry(logs, wd):
    runs = []

    def b(c, o):
        runs.append(1)
        return builder(c, o)

    m = JobManager(argv_builder=b, log_dir=logs)
    r = await m.submit(call("fail:You've hit your usage limit", wd=wd), {})
    assert r.status == "quota_exhausted" and len(runs) == 1


async def test_plain_failure(logs, wd):
    r = await make(logs).submit(call("fail:boom", wd=wd), {})
    assert r.status == "failed" and "boom" in r.error


async def test_missing_cli_unavailable(logs, wd):
    m = JobManager(argv_builder=lambda c, o: ["no_such_exe_xyz"], log_dir=logs)
    r = await m.submit(call("x", wd=wd), {})
    assert r.status == "unavailable" and "找不到" in r.error and "claude" in r.error


async def test_long_output_truncated_and_full_logged(logs, wd):
    r = await make(logs).submit(call("echo_n:50000", wd=wd), {})
    assert len(r.answer) <= 20_100 and "已截斷" in r.answer
    assert "x" * 50_000 in (logs / "calls.jsonl").read_text("utf-8")


async def test_env_scrubbed(logs, wd, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    r = await make(logs).submit(call("env:", wd=wd), {})
    assert "OPENAI_API_KEY" not in r.answer and "ALL_AI_CALLEE=1" in r.answer


async def test_changes_detected_and_logged_once(logs, wd):
    target = wd / "out.txt"
    r = await make(logs).submit(call(f"write:{target}", wd=wd), {"brain": "t"})
    assert r.changes["added"] == ["out.txt"]
    assert len((logs / "calls.jsonl").read_text("utf-8").splitlines()) == 1


async def test_unicode_workdir_used_as_cwd(logs, wd):
    r = await make(logs).submit(call("echo:ok", wd=wd), {})
    assert r.status == "done"


# ---- audit fixes (2026-12-06)
async def test_second_cancel_of_a_queued_job_still_ends_in_cancelled(logs, wd, monkeypatch):
    from all_ai import jobs as jobs_mod

    real_take = jobs_mod.snapshot.take

    def slow_take(path):  # widen the finalising window so a second cancel can land inside it
        time.sleep(0.3)
        return real_take(path)

    m = make(logs, wait_s=0.2)
    first = await m.submit(call("sleep:3", wd=wd), {})           # holds the claude lock
    monkeypatch.setattr(jobs_mod.snapshot, "take", slow_take)
    queued = await m.submit(call("echo:never", wd=wd), {})       # waits behind it
    assert queued.status == "running"
    c1 = asyncio.create_task(m.cancel(queued.job_id))
    await asyncio.sleep(0.1)
    c2 = asyncio.create_task(m.cancel(queued.job_id))
    await asyncio.gather(c1, c2)
    assert (await m.get_result(queued.job_id, wait_s=3)).status == "cancelled"
    await m.cancel(first.job_id)


async def test_finished_jobs_are_evicted_but_running_ones_kept(logs, wd):
    m = make(logs, keep_finished=3, wait_s=0.2)
    slow = await m.submit(call("sleep:5", worker="codex", wd=wd), {})   # outlives the six quick jobs below
    ids = []
    for i in range(6):
        r = await m.submit(call(f"echo:{i}", wd=wd), {})
        r = await m.get_result(r.job_id, wait_s=20)      # really finished: a loaded machine must not make this test flaky
        assert r.status == "done"
        ids.append(r.job_id)
    assert len(m._jobs) <= 3 + 1
    assert (await m.get_result(ids[0], wait_s=0)).status == "failed"          # evicted: unknown id
    assert (await m.get_result(ids[-1], wait_s=0)).status == "done"           # recent one still there
    assert (await m.get_result(slow.job_id, wait_s=15)).status == "done"      # running job survived the clean-up


async def test_codex_output_file_is_removed_even_when_the_job_fails(logs, wd):
    import tempfile

    def leaving_builder(call, out_file):
        out_file.write_text("leftover answer", "utf-8")      # Codex writes -o before it fails or is cancelled
        return [sys.executable, FAKE, "fail:boom"]

    m = JobManager(argv_builder=leaving_builder, log_dir=logs)
    r = await m.submit(call("x", wd=wd), {})
    assert r.status == "failed"
    assert not (Path(tempfile.gettempdir()) / f"all_ai_out_{r.job_id}.txt").exists()


async def test_command_line_over_the_windows_limit_fails_clearly_before_launch(logs, wd):
    def long_builder(call, out_file):
        return [sys.executable, FAKE, "echo:" + "字" * 33000]

    r = await JobManager(argv_builder=long_builder, log_dir=logs).submit(call("x", wd=wd), {})
    assert r.status == "failed" and "太長" in r.error and "檔案" in r.error


async def test_gemini_answer_blocked_by_headless_permission_is_a_failure_not_a_done(logs, wd):
    out = '{"status":"SUCCESS","response":"","denied_actions":[{"action":"read_file","display_name":"ReadFile"}]}'
    r = await make(logs).submit(call("echo:" + out, worker="gemini", wd=wd), {})
    assert r.status == "failed" and "ReadFile" in r.error and "重試" in r.error and r.answer == ""


async def test_helpers_left_running_after_the_cli_exits_are_cleaned_up(logs, wd, tmp_path, monkeypatch):
    pidf = tmp_path / "pid"
    monkeypatch.setenv("FAKE_PID_FILE", str(pidf))
    m = make(logs, wait_s=20, hard_timeout_s=8)
    t0 = time.perf_counter()
    r = await m.submit(call("orphan:60", wd=wd), {})
    assert r.status == "done" and r.answer == "parent-done"
    assert time.perf_counter() - t0 < 7            # not stuck waiting for the helper to close our pipe
    await asyncio.sleep(0.5)
    assert not alive(int(pidf.read_text()))


async def test_runaway_output_is_capped_in_memory(logs, wd, monkeypatch):
    from all_ai import jobs as jobs_mod

    monkeypatch.setattr(jobs_mod, "MAX_STREAM", 10_000)
    r = await make(logs).submit(call("fail:" + "e" * 500, wd=wd), {})
    assert r.status == "failed" and len(r.error) <= 500
    r = await make(logs).submit(call("echo_n:200000", wd=wd), {})
    assert r.status == "done" and 9_000 < len(r.answer) <= 10_100


async def test_gemini_plan_pointer_instead_of_an_answer_is_a_failure_not_a_done(logs, wd):
    out = ('{"status":"SUCCESS","response":"已建立執行計畫：[implementation_plan.md]'
           '(file:///C:/Users/someone/.gemini/antigravity-cli/brain/6c0d68ed/implementation_plan.md)。請確認是否同意？"}')
    r = await make(logs).submit(call("echo:" + out, worker="gemini", wd=wd), {})
    assert r.status == "failed" and "計畫" in r.error and "重試" in r.error and r.answer == ""


async def test_phase_is_written_to_the_call_log(logs, wd):
    import json

    await make(logs).submit(call("echo_n:3", wd=wd), {"phase": "plan", "tier": "heavy"})
    rec = json.loads((logs / "calls.jsonl").read_text("utf-8").splitlines()[-1])
    assert rec["extra"]["phase"] == "plan"
