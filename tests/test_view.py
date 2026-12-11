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
    assert got["gemini"] is None and "ollama" not in got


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


def _project(tmp_path):
    import yaml
    from all_ai import view_routing as vr
    (tmp_path / "config").mkdir(parents=True)
    routing = {"code_impl": {
        "primary": {"worker": "claude", "model": None, "tier": "standard", "reason": "r", "paid": False},
        "backup": {"worker": "codex", "model": None, "tier": "standard", "reason": "b", "paid": False}}}
    (tmp_path / "config" / "routing.yaml").write_text(vr.HEADER + yaml.safe_dump(routing, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (tmp_path / "config" / "models.yaml").write_text("claude: {light: haiku}\nollama: {light: qwen}\n", encoding="utf-8")
    import subprocess
    for a in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"], ["add", "-A"], ["commit", "-qm", "i"]):
        subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True)
    return tmp_path


def test_dashboard_routing_tab_saves_an_edit(tmp_path):
    import yaml
    tk = pytest.importorskip("tkinter")
    proj = _project(tmp_path / "proj")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    d = view.Dashboard(root, tmp_path / "live", topmost=False, state_file=tmp_path / "v.json", project_dir=proj, log_dir=tmp_path / "logs")
    tab = d.routing_tab
    assert not tab.dirty()
    tab.vars[("code_impl", "primary", "worker")].set("codex")
    assert tab.dirty()
    tab.save()
    data = yaml.safe_load((proj / "config" / "routing.yaml").read_text(encoding="utf-8"))
    assert data["code_impl"]["primary"]["worker"] == "codex" and data["code_impl"]["primary"]["paid"] is False
    assert not tab.dirty()
    root.destroy()


def test_dashboard_debates_tab_lists_a_debate(tmp_path):
    import json
    tk = pytest.importorskip("tkinter")
    logs = tmp_path / "logs"
    logs.mkdir()
    from datetime import datetime
    rec = {"ts": datetime.now().isoformat(timespec="seconds"), "brain": "debate", "worker": "claude+codex", "model": None, "tier": None,
           "task_type": "debate", "workdir": "", "task": "要用 A 還是 B", "status": "done",
           "result_full": json.dumps([{"round": 1, "participant": "claude", "text": "選 A"}], ensure_ascii=False),
           "result_summary": "1 輪", "changes": {}, "seconds": 1.0, "extra": {}}
    (logs / "calls.jsonl").write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
    proj = _project(tmp_path / "proj")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    d = view.Dashboard(root, tmp_path / "live", topmost=False, state_file=tmp_path / "v.json", project_dir=proj, log_dir=logs)
    t = d.debates_tab
    assert t.debate_list.size() == 1
    t.debate_list.selection_set(0)
    t._show(t.debate_list, t.debates, view_debates_format)
    assert "選 A" in t.text.get("1.0", "end")
    root.destroy()


from all_ai.view_debates import format_debate as view_debates_format  # noqa: E402


# ---------------------------------------------------------------- restyle (status tab first, optional topmost)
def test_fit_geometry_keeps_onscreen_and_resets_offscreen():
    assert view.fit_geometry("800x600+100+100", 1920, 1080) == "800x600+100+100"
    assert view.fit_geometry("800x600+3000+100", 1920, 1080) == view.DEFAULT_GEOMETRY
    assert view.fit_geometry("800x600+-900+100", 1920, 1080) == view.DEFAULT_GEOMETRY
    assert view.fit_geometry("garbage", 1920, 1080) == view.DEFAULT_GEOMETRY
    assert view.fit_geometry("800x600", 1920, 1080) == "800x600"


def _dash(tk_root, tmp_path, **kw):
    proj = _project(tmp_path / "proj")
    return view.Dashboard(tk_root, tmp_path / "live", state_file=tmp_path / "v.json", project_dir=proj,
                          log_dir=tmp_path / "logs", **kw)


def test_dashboard_defaults_to_status_tab_and_not_topmost(tk_root, tmp_path):
    d = _dash(tk_root, tmp_path)
    assert d.notebook.index(d.notebook.select()) == 0
    assert d.notebook.tab(0, "text").strip() == "狀態"
    assert not tk_root.attributes("-topmost") and not d.pin.get()


def test_top_flag_sets_topmost_and_pin_toggles_it(tk_root, tmp_path):
    d = _dash(tk_root, tmp_path, topmost=True)
    assert tk_root.attributes("-topmost") and d.pin.get()
    d.pin.set(False)
    d.toggle_pin()
    assert not tk_root.attributes("-topmost")


def test_start_tab_option(tk_root, tmp_path):
    d = _dash(tk_root, tmp_path, start_tab="routing")
    assert d.notebook.tab(d.notebook.select(), "text").strip() == "分派表"


def test_routing_tab_shows_unsaved_marker_after_edit(tk_root, tmp_path):
    d = _dash(tk_root, tmp_path)
    tab = d.routing_tab
    assert not tab.unsaved_visible
    tab.vars[("code_impl", "primary", "worker")].set("codex")
    tk_root.update()
    assert tab.unsaved_visible
    tab.reload()
    assert not tab.unsaved_visible


def test_debate_and_call_lists_do_not_both_stay_selected(tk_root, tmp_path):
    d = _dash(tk_root, tmp_path)
    t = d.debates_tab
    t.debate_list.insert("end", "a")
    t.call_list.insert("end", "b")
    t.debate_list.selection_set(0)
    t._select(t.debate_list)
    t.call_list.selection_set(0)
    t._select(t.call_list)
    assert t.debate_list.curselection() == () and t.call_list.curselection() == (0,)


def test_main_parses_new_flags():
    a = view.parse_args(["--top", "--tab", "live"])
    assert a.top and a.tab == "live"
    assert view.parse_args([]).tab == "status" and not view.parse_args([]).top
    assert not view.parse_args(["--no-top"]).top
