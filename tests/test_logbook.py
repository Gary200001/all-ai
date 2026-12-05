import json

from all_ai.logbook import CallRecord, write


def _rec():
    return CallRecord(ts="2026-12-06T10:00:00", brain="claude-code", worker="codex", model="m", tier="standard",
                      task_type="ideation", workdir="G:/範例資料夾", task="想點子",
                      status="done", result_full="全文", result_summary="摘要",
                      changes={"added": []}, seconds=1.5, extra={"k": 1})


def test_log_appends_jsonl_and_md(tmp_path):
    write(_rec(), tmp_path)
    write(_rec(), tmp_path)
    lines = (tmp_path / "calls.jsonl").read_text("utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["workdir"] == "G:/範例資料夾"
    assert "範例資料夾" in (tmp_path / "calls.md").read_text("utf-8")


def test_log_creates_dir(tmp_path):
    write(_rec(), tmp_path / "a" / "b")
    assert (tmp_path / "a" / "b" / "calls.jsonl").exists()
