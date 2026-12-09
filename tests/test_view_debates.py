import json
import time
from datetime import datetime, timedelta

from all_ai import view_debates as vd


def rec(task_type="debate", ts=None, task="題目", worker="claude+codex", full=None, summary="2 輪，共識 1 項，未決 1 點", status="done"):
    return {"ts": ts or datetime.now().isoformat(timespec="seconds"), "brain": "debate", "worker": worker, "model": None,
            "tier": None, "task_type": task_type, "workdir": "", "task": task, "status": status,
            "result_full": full if full is not None else "[]", "result_summary": summary, "changes": {}, "seconds": 3.0, "extra": {}}


TRANSCRIPT = [
    {"round": 1, "participant": "claude", "text": "我認為 A"},
    {"round": 1, "participant": "codex", "text": "我認為 B"},
    {"round": 1, "summary": {"agreed": ["都同意要驗證"], "disputed": [{"point": "用 A 或 B", "positions": {"claude": {"position": "選 A", "reason": "比較快"}, "codex": {"position": "選 B", "reason": "比較穩"}}}]}},
    {"round": 2, "participant": "claude", "text": "第二輪 A"},
]


def write(tmp_path, recs, junk=False):
    p = tmp_path / "calls.jsonl"
    lines = [json.dumps(r, ensure_ascii=False) for r in recs]
    if junk:
        lines.insert(1, "{壞掉的一行")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path


def test_load_records_newest_first_skips_bad_lines(tmp_path):
    old = (datetime.now() - timedelta(minutes=5)).isoformat(timespec="seconds")
    new = datetime.now().isoformat(timespec="seconds")
    write(tmp_path, [rec(ts=old, task="舊"), rec(ts=new, task="新")], junk=True)
    got = vd.load_records(tmp_path)
    assert [r["task"] for r in got] == ["新", "舊"]


def test_load_records_drops_old_and_limits(tmp_path):
    ancient = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
    recs = [rec(ts=ancient, task="太舊")] + [rec(task=f"t{i}") for i in range(5)]
    write(tmp_path, recs)
    got = vd.load_records(tmp_path, days=14, limit=3)
    assert len(got) == 3 and all(r["task"] != "太舊" for r in got)


def test_load_records_missing_file(tmp_path):
    assert vd.load_records(tmp_path / "none") == []


def test_split_separates_debates_from_calls():
    debates, calls = vd.split([rec(), rec(task_type="code_impl", worker="claude", brain="x") if False else rec(task_type="code_impl", worker="claude")])
    assert len(debates) == 1 and len(calls) == 1


def test_debate_title_and_call_title():
    d = rec(task="一個很長的題目" * 20)
    assert vd.debate_title(d).startswith("20") and "2 輪" in vd.debate_title(d)
    assert len(vd.debate_title(d)) < 140
    c = rec(task_type="code_impl", worker="claude", task="寫程式", status="done")
    assert "claude" in vd.call_title(c) and "done" in vd.call_title(c)


def test_format_debate_shows_rounds_participants_and_summary():
    text = vd.format_debate(rec(full=json.dumps(TRANSCRIPT, ensure_ascii=False)))
    assert "第 1 輪" in text and "第 2 輪" in text
    assert "claude" in text and "我認為 A" in text and "我認為 B" in text
    assert "都同意要驗證" in text and "用 A 或 B" in text
    assert "選 A" in text and "比較穩" in text
    assert text.index("第 1 輪") < text.index("我認為 B") < text.index("第 2 輪")


def test_format_debate_survives_unparsable_result():
    text = vd.format_debate(rec(full="不是 json"))
    assert "不是 json" in text
