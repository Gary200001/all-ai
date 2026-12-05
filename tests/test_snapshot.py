import os
from unittest.mock import ANY

from all_ai.snapshot import diff, take


def test_diff_detects_add_modify_delete(tmp_path):
    (tmp_path / "a.txt").write_text("1")
    (tmp_path / "b.txt").write_text("1")
    before = take(tmp_path)
    (tmp_path / "a.txt").write_text("changed!")
    os.utime(tmp_path / "a.txt", ns=(1, 1))
    (tmp_path / "b.txt").unlink()
    (tmp_path / "c.txt").write_text("new")
    d = diff(before, take(tmp_path))
    assert d["added"] == ["c.txt"] and d["modified"] == ["a.txt"] and d["deleted"] == ["b.txt"]
    assert "雲端同步" in d["note"]


def test_skips_ignored_dirs(tmp_path):
    for name in (".git", "node_modules", "__pycache__", ".venv"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "x.txt").write_text("x")
    (tmp_path / "keep.txt").write_text("k")
    assert set(take(tmp_path)) == {"keep.txt"}


def test_nested_paths_are_posix_relative(tmp_path):
    (tmp_path / "雲端 資料").mkdir()
    (tmp_path / "雲端 資料" / "f.txt").write_text("x")
    assert set(take(tmp_path)) == {"雲端 資料/f.txt"}


def test_over_limit_returns_too_many(tmp_path):
    for i in range(5):
        (tmp_path / f"{i}.txt").write_text("x")
    assert take(tmp_path, limit=3) is None
    assert diff(take(tmp_path, limit=3), take(tmp_path, limit=3)) == {"too_many": True, "note": ANY}
