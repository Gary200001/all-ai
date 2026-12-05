"""Real-CLI smoke tests. Run with: uv run pytest -m smoke -v (uses your subscription logins)."""
import os
import shutil
import uuid
from pathlib import Path

import pytest

from all_ai import server
from all_ai.jobs import JobManager
from all_ai.workers import EXECUTABLE

pytestmark = pytest.mark.smoke
ASK = {"claude": server.ask_claude, "codex": server.ask_codex, "gemini": server.ask_gemini}


@pytest.fixture
def wd():
    # NOT tmp_path: Python's mkdtemp strips inherited ACLs, and the Codex Windows sandbox then cannot use the dir.
    d = Path(os.environ["TEMP"]) / f"relay-smoke-{uuid.uuid4().hex[:6]}" / "中文 資料夾"
    d.mkdir(parents=True)
    yield d
    shutil.rmtree(d.parent, ignore_errors=True)


@pytest.fixture(autouse=True)
def _jm(tmp_path, monkeypatch):
    monkeypatch.delenv("ALL_AI_CALLEE", raising=False)
    server.set_job_manager(JobManager(log_dir=tmp_path / "logs"))
    yield
    server.set_job_manager(None)


async def _finish(r: dict) -> dict:
    jm = server.get_job_manager()
    for _ in range(12):
        if r["status"] != "running":
            break
        r = (await jm.get_result(r["job_id"], wait_s=45)).to_dict()
    return r


@pytest.mark.parametrize("worker", list(ASK))
async def test_says_ok(worker, wd):
    if shutil.which(EXECUTABLE[worker]) is None:
        pytest.skip(f"{EXECUTABLE[worker]} not installed")
    r = await _finish(await ASK[worker]("回覆 OK 兩個字", str(wd), tier="light", allow_write=False))
    if r["status"] in ("unavailable", "quota_exhausted") or "no longer supported" in str(r.get("error")):
        pytest.skip(f"{worker}: {r['status']} {r.get('error')}")
    assert r["status"] == "done", r
    assert "OK" in r["answer"].upper()


@pytest.mark.parametrize("worker", list(ASK))
async def test_creates_file_in_chinese_dir(worker, wd):
    if shutil.which(EXECUTABLE[worker]) is None:
        pytest.skip(f"{EXECUTABLE[worker]} not installed")
    r = await _finish(await ASK[worker]("在目前資料夾建立 hello.txt，內容寫 hi，不要做別的事。", str(wd), tier="light"))
    if r["status"] in ("unavailable", "quota_exhausted") or "no longer supported" in str(r.get("error")):
        pytest.skip(f"{worker}: {r['status']} {r.get('error')}")
    assert r["status"] == "done", r
    assert r["changes"]["added"] == ["hello.txt"], r["changes"]
