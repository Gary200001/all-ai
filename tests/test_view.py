import os
import time
from pathlib import Path

import pytest

from all_ai import liveview, view


def make_log(d: Path, name: str, text: str, age: float = 0) -> Path:
    p = d / name
    p.write_text(text, encoding="utf-8")
    t = time.time() - age
    os.utime(p, (t, t))
    return p


def test_latest_logs_picks_newest_per_worker(tmp_path):
    make_log(tmp_path, "claude_aaa.log", "old", age=100)
    new = make_log(tmp_path, "claude_bbb.log", "new", age=1)
    make_log(tmp_path, "codex_ccc.log", "x", age=5)
    got = view.latest_logs(tmp_path)
    assert got["claude"] == new
    assert got["codex"].name == "codex_ccc.log"
    assert got["gemini"] is None and got["ollama"] is None


def test_latest_logs_ignores_other_files_and_missing_dir(tmp_path):
    make_log(tmp_path, "notes.txt", "x")
    make_log(tmp_path, "weird.log", "x")
    assert all(v is None for v in view.latest_logs(tmp_path).values())
    assert all(v is None for v in view.latest_logs(tmp_path / "nope").values())


def test_tailer_returns_only_new_text(tmp_path):
    p = make_log(tmp_path, "claude_a.log", "hello\n")
    t = view.Tailer()
    assert t.poll(p) == (True, "hello\n")  # first sight of a file: reset=True and everything
    assert t.poll(p) == (False, "")
    with open(p, "a", encoding="utf-8") as f:
        f.write("世界\n")
    assert t.poll(p) == (False, "世界\n")


def test_tailer_resets_when_file_changes_or_shrinks(tmp_path):
    a = make_log(tmp_path, "claude_a.log", "AAAA\n")
    b = make_log(tmp_path, "claude_b.log", "B\n")
    t = view.Tailer()
    t.poll(a)
    assert t.poll(b) == (True, "B\n")
    b.write_text("x", encoding="utf-8")  # shorter than what was read
    assert t.poll(b) == (True, "x")


def test_tailer_handles_missing_file_and_split_utf8(tmp_path):
    t = view.Tailer()
    assert t.poll(None) == (False, "")
    assert t.poll(tmp_path / "gone.log") == (False, "")
    p = tmp_path / "claude_a.log"
    raw = "好".encode("utf-8")  # 3 bytes
    p.write_bytes(raw[:2])
    t.poll(p)
    with open(p, "ab") as f:
        f.write(raw[2:])
    reset, text = t.poll(p)
    assert "好" in text and "\ufffd" not in text


def test_state_from_text():
    assert view.state_from_text("=== claude · 工作 a ===\n任務：x\n")[0] == "running"
    ok = "...\n=== 結束：done，用時 3.2 秒 ===\n"
    assert view.state_from_text(ok) == ("done", 3.2)
    bad = "...\n=== 結束：failed，用時 0.5 秒 ===\n"
    assert view.state_from_text(bad)[0] == "failed"


def test_header_info_reads_job_id_and_start():
    text = "=== gemini · 工作 d62e33598c11 · 2026-12-09 10:00:00 ===\n任務：x\n"
    assert view.header_info(text) == ("d62e33598c11", "2026-12-09 10:00:00")
    assert view.header_info("garbage") == ("", "")


def test_stale_running_is_flagged(tmp_path):
    p = make_log(tmp_path, "claude_a.log", "=== claude · 工作 a · 2026-12-09 10:00:00 ===\n", age=400)
    assert view.is_stale(p, "running", now=time.time())
    assert not view.is_stale(p, "done", now=time.time())
    fresh = make_log(tmp_path, "claude_b.log", "x", age=2)
    assert not view.is_stale(fresh, "running", now=time.time())


def test_trim_keeps_last_lines():
    text = "\n".join(str(i) for i in range(10)) + "\n"
    assert view.trim_lines(text, 3).splitlines() == ["7", "8", "9"]
    assert view.trim_lines("a\nb\n", 5) == "a\nb\n"


def test_livelog_footer_roundtrip(tmp_path):
    lv = liveview.LiveLog(tmp_path, "j9", "codex", "t")
    lv.write(b"out\n")
    lv.finish("done", 2.0)
    text = lv.path.read_text(encoding="utf-8")
    assert view.state_from_text(text) == ("done", 2.0)
    assert view.header_info(text)[0] == "j9"


def test_dashboard_builds_and_refreshes(tmp_path):
    tk = pytest.importorskip("tkinter")
    make_log(tmp_path, "claude_a.log", "=== claude · 工作 a · 2026-12-09 10:00:00 ===\nhi\n=== 結束：done，用時 1.0 秒 ===\n")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    d = view.Dashboard(root, tmp_path, topmost=False, state_file=tmp_path / "view.json")
    d.refresh()
    assert "hi" in d.panes["claude"].text.get("1.0", "end")
    assert "完成" in d.panes["claude"].title.cget("text")
    root.destroy()
