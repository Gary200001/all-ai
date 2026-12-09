import asyncio
import os
import sys
import time
from pathlib import Path

import pytest

from all_ai import liveview
from all_ai.jobs import JobManager
from all_ai.workers import WorkerCall

FAKE = str(Path(__file__).parent / "fake_cli.py")


def builder(call, out_file):
    return [sys.executable, FAKE, call.task]


def wcall(task, worker="claude", wd=Path(".")):
    return WorkerCall(worker, task, wd, None, True, [])


def test_livelog_writes_header_stream_and_footer(tmp_path):
    lv = liveview.LiveLog(tmp_path, "abc123", "gemini", "畫一張圖")
    lv.write("hello ".encode("utf-8"))
    lv.write("世界".encode("utf-8"))
    lv.finish("done", 1.5)
    text = lv.path.read_text(encoding="utf-8")
    assert "gemini" in text and "abc123" in text and "畫一張圖" in text
    assert "hello 世界" in text
    assert "done" in text and "1.5" in text


def test_livelog_never_raises_on_bad_directory(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    lv = liveview.LiveLog(blocker / "sub", "j", "claude", "t")
    lv.write(b"x")
    lv.finish("done", 0.1)  # must not raise


def test_prune_removes_only_old_logs(tmp_path):
    old, new = tmp_path / "old.log", tmp_path / "new.log"
    old.write_text("a"), new.write_text("b")
    past = time.time() - 48 * 3600
    os.utime(old, (past, past))
    liveview.prune(tmp_path)
    assert not old.exists() and new.exists()


def test_job_streams_output_to_live_log(tmp_path):
    m = JobManager(argv_builder=builder, log_dir=tmp_path / "logs", live_dir=tmp_path / "live")
    r = asyncio.run(m.submit(wcall("echo:你好直播"), {}))
    assert r.status == "done"
    logs = list((tmp_path / "live").glob("*.log"))
    assert len(logs) == 1
    text = logs[0].read_text(encoding="utf-8")
    assert "你好直播" in text and "done" in text


def test_broken_live_dir_does_not_break_the_job(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    m = JobManager(argv_builder=builder, log_dir=tmp_path / "logs", live_dir=blocker / "sub")
    r = asyncio.run(m.submit(wcall("echo:ok"), {}))
    assert r.status == "done" and "ok" in r.answer
