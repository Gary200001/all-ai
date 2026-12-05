"""Before/after file listing of a workdir (mtime + size, no hashing)."""
from __future__ import annotations

import os
from pathlib import Path

IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".venv"}
NOTE = "雲端同步可能造成誤報，僅供參考"

Snapshot = dict[str, tuple[int, int]]


def take(root: Path, limit: int = 5000) -> Snapshot | None:
    snap: Snapshot = {}
    root = Path(root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS]
        for name in filenames:
            full = Path(dirpath) / name
            try:
                st = full.stat()
            except OSError:
                continue
            snap[full.relative_to(root).as_posix()] = (st.st_mtime_ns, st.st_size)
            if len(snap) > limit:
                return None
    return snap


def diff(before: Snapshot | None, after: Snapshot | None) -> dict:
    if before is None or after is None:
        return {"too_many": True, "note": NOTE}
    return {
        "added": sorted(set(after) - set(before)),
        "modified": sorted(p for p in after if p in before and after[p] != before[p]),
        "deleted": sorted(set(before) - set(after)),
        "note": NOTE,
    }
