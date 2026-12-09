"""Live view of a worker run: everything the CLI prints is copied to a log file as it arrives, and (when the
ALL_AI_SHOW switch is on) a visible PowerShell window follows that file. Nothing here may ever break a job."""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path

LIVE_DIR = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "ai-relay" / "live"
KEEP_S = 24 * 3600  # live logs older than this are deleted
_TRUE = {"1", "true", "yes", "on"}


def show_enabled(env=None) -> bool:
    env = os.environ if env is None else env
    return str(env.get("ALL_AI_SHOW", "")).strip().lower() in _TRUE


def open_window(path: Path, title: str) -> None:
    """Pop up a console window that follows the log file. Detached: it is not part of the worker's process job."""
    title = "".join(c for c in title if c.isalnum() or c in " _-:·")
    ps = (f"$Host.UI.RawUI.WindowTitle='{title}'; "
          f"Get-Content -LiteralPath '{str(path).replace(chr(39), chr(39) * 2)}' -Wait -Encoding UTF8")
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    subprocess.Popen(["powershell", "-NoProfile", "-NoExit", "-Command", ps], creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class LiveLog:
    def __init__(self, directory, job_id: str, worker: str, task: str, show: bool = False, opener=open_window):
        self.path = Path(directory) / f"{worker}_{job_id}.log"
        self._ok = False
        try:
            Path(directory).mkdir(parents=True, exist_ok=True)
            head = (f"=== {worker} · 工作 {job_id} · {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n"
                    f"任務：{task[:300]}{'…' if len(task) > 300 else ''}\n"
                    "（以下是它邊跑邊輸出的內容；有些 CLI 會等到跑完才一次輸出）\n\n")
            self.path.write_text(head, encoding="utf-8")
            self._ok = True
            if show:
                opener(self.path, f"all-ai {worker} {job_id}")
        except Exception:
            self._ok = False

    def _append(self, text: str) -> None:
        if not self._ok:
            return
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(text)
        except OSError:
            self._ok = False

    def write(self, chunk: bytes) -> None:
        self._append(chunk.decode("utf-8", errors="replace"))

    def finish(self, status: str, seconds: float) -> None:
        self._append(f"\n=== 結束：{status}，用時 {seconds:.1f} 秒 ===\n")


def prune(directory, now: float | None = None) -> None:
    now = time.time() if now is None else now
    try:
        for p in Path(directory).glob("*.log"):
            try:
                if now - p.stat().st_mtime > KEEP_S:
                    p.unlink()
            except OSError:
                pass
    except OSError:
        pass
