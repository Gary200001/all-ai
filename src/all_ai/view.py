"""all-ai-view: one fixed window with a pane per worker that shows the newest run's live log. Read-only: it never
starts or touches a worker. Text is only ever appended, so nothing repaints or flickers."""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path

from .liveview import LIVE_DIR

WORKERS = ("claude", "codex", "gemini")
LABEL = {"claude": "Claude", "codex": "Codex", "gemini": "Gemini"}
POLL_MS = 500
MAX_LINES = 2000
STALE_S = 300
STATE_FILE = LIVE_DIR.parent / "view.json"
_FOOTER = re.compile(r"=== 結束：(\w+)，用時 ([\d.]+) 秒 ===")
_HEADER = re.compile(r"=== \w+ · 工作 (\w+) · ([\d\-: ]+?) ===")
COLOR = {"running": "#b8860b", "done": "#2e7d32", "failed": "#c62828", "idle": "#6b6b6b"}
STATUS_TEXT = {"done": "完成", "running": "跑中", "idle": "空閒"}


def latest_logs(directory) -> dict[str, Path | None]:
    found: dict[str, Path | None] = {w: None for w in WORKERS}
    newest: dict[str, float] = {}
    try:
        for p in Path(directory).glob("*.log"):
            worker = p.name.split("_", 1)[0]
            if worker not in found:
                continue
            try:
                m = p.stat().st_mtime
            except OSError:
                continue
            if m >= newest.get(worker, -1):
                newest[worker], found[worker] = m, p
    except OSError:
        pass
    return found


class Tailer:
    """Follows one file at a time and hands back only what is new. `poll` returns (reset, text): reset means the
    pane must be cleared first because this is a different file or the file shrank."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.pos = 0
        self._pending = b""

    def poll(self, path) -> tuple[bool, str]:
        if path is None:
            return False, ""
        path = Path(path)
        try:
            size = path.stat().st_size
        except OSError:
            return False, ""
        reset = path != self.path or size < self.pos
        if reset:
            self.path, self.pos, self._pending = path, 0, b""
        if size == self.pos:
            return reset, ""
        try:
            with open(path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return reset, ""
        self.pos += len(data)
        data = self._pending + data
        text = _decode_keep_tail(data, self).replace(chr(13) + chr(10), chr(10))
        return reset, text


def _decode_keep_tail(data: bytes, tailer: Tailer) -> str:
    """Decode as much as is complete; a multi-byte character cut in half waits for the next poll."""
    for cut in range(0, 4):
        try:
            text = data[:len(data) - cut].decode("utf-8")
            tailer._pending = data[len(data) - cut:]
            return text
        except UnicodeDecodeError:
            continue
    tailer._pending = b""
    return data.decode("utf-8", errors="replace")


def state_from_text(text: str) -> tuple[str, float]:
    m = None
    for m in _FOOTER.finditer(text):
        pass
    if m is None:
        return "running", 0.0
    return m.group(1), float(m.group(2))


def header_info(text: str) -> tuple[str, str]:
    m = _HEADER.search(text)
    return (m.group(1), m.group(2)) if m else ("", "")


def is_stale(path, status: str, now: float | None = None) -> bool:
    if status != "running" or path is None:
        return False
    try:
        return (time.time() if now is None else now) - Path(path).stat().st_mtime > STALE_S
    except OSError:
        return False


def trim_lines(text: str, keep: int) -> str:
    lines = text.splitlines(keepends=True)
    return text if len(lines) <= keep else "".join(lines[-keep:])


class Pane:
    def __init__(self, tk, parent, worker: str) -> None:
        self.worker = worker
        self.frame = tk.Frame(parent, bd=1, relief="solid")
        self.title = tk.Label(self.frame, text=f"{LABEL[worker]} · 空閒", anchor="w", fg="white", bg=COLOR["idle"],
                              font=("Microsoft JhengHei UI", 10, "bold"), padx=6, pady=2)
        self.title.pack(fill="x")
        body = tk.Frame(self.frame)
        body.pack(fill="both", expand=True)
        self.text = tk.Text(body, wrap="word", state="disabled", bg="#1e1e1e", fg="#d4d4d4", insertbackground="#d4d4d4",
                            font=("Consolas", 10), borderwidth=0)
        bar = tk.Scrollbar(body, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.tailer = Tailer()
        self.status = "idle"
        self.job = ""

    def set_title(self, status: str, job: str, seconds: float, stale: bool) -> None:
        name = STATUS_TEXT.get(status, "失敗" if status == "failed" else status)
        if stale:
            name = "久未更新"
        extra = f" · 工作 {job}" if job else ""
        sec = f" · {seconds:.1f} 秒" if status in ("done", "failed") and seconds else ""
        self.title.configure(text=f"{LABEL[self.worker]} · {name}{extra}{sec}",
                             bg=COLOR["failed"] if status == "failed" else COLOR.get(status, COLOR["idle"]))


class Dashboard:
    def __init__(self, root, directory=LIVE_DIR, topmost: bool = True, state_file=STATE_FILE,
                 project_dir=None, log_dir=None) -> None:
        import tkinter as tk
        from tkinter import ttk
        from .config import PROJECT_DIR
        from .view_tabs import DebatesTab, RoutingTab
        self.root, self.directory, self.state_file = root, Path(directory), Path(state_file)
        root.title("all-ai 儀表板")
        root.attributes("-topmost", bool(topmost))
        root.geometry(self._load_geometry())
        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True)
        live = tk.Frame(self.notebook)
        live.grid_rowconfigure(0, weight=1)
        for i in range(len(WORKERS)):
            live.grid_columnconfigure(i, weight=1)
        self.notebook.add(live, text="  即時  ")
        self.routing_tab = RoutingTab(self.notebook, project_dir or PROJECT_DIR)
        self.notebook.add(self.routing_tab.frame, text="  分派表  ")
        self.debates_tab = DebatesTab(self.notebook, log_dir)
        self.notebook.add(self.debates_tab.frame, text="  討論過程  ")
        self.panes: dict[str, Pane] = {}
        for i, w in enumerate(WORKERS):
            pane = Pane(tk, live, w)
            pane.frame.grid(row=0, column=i, sticky="nsew", padx=2, pady=2)
            self.panes[w] = pane
        root.protocol("WM_DELETE_WINDOW", self.close)

    def _load_geometry(self) -> str:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8")).get("geometry") or "1500x600"
        except (OSError, ValueError):
            return "1500x600"

    def close(self) -> None:
        if self.routing_tab.dirty():
            from tkinter import messagebox
            if not messagebox.askyesno("分派表還沒儲存", "分派表有尚未儲存的修改，確定要關閉並放棄嗎？"):
                return
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps({"geometry": self.root.geometry()}), encoding="utf-8")
        except OSError:
            pass
        self.root.destroy()

    def refresh(self) -> None:
        latest = latest_logs(self.directory)
        for w, pane in self.panes.items():
            path = latest[w]
            try:
                reset, new = pane.tailer.poll(path)
                if reset:
                    pane.text.configure(state="normal")
                    pane.text.delete("1.0", "end")
                    pane.text.configure(state="disabled")
                    pane.status, pane.job, pane.seen = "running", "", ""
                if new:
                    pane.seen = trim_lines(getattr(pane, "seen", "") + new, MAX_LINES)
                    at_bottom = pane.text.yview()[1] >= 0.999
                    pane.text.configure(state="normal")
                    pane.text.insert("end", new)
                    over = int(pane.text.index("end-1c").split(".")[0]) - MAX_LINES
                    if over > 0:
                        pane.text.delete("1.0", f"{over + 1}.0")
                    pane.text.configure(state="disabled")
                    if at_bottom:
                        pane.text.see("end")
                if path is not None and (reset or new):
                    seen = getattr(pane, "seen", "")
                    pane.job = header_info(seen)[0] or pane.job
                    pane.status, secs = state_from_text(seen)
                    pane.secs = secs
                if path is not None:
                    pane.set_title(pane.status, pane.job, getattr(pane, "secs", 0.0), is_stale(path, pane.status))
            except Exception:  # one bad pane must never stop the others
                continue

    def tick(self) -> None:
        self.refresh()
        self._n = getattr(self, "_n", 0) + 1
        if self._n % 10 == 0:  # about every 5 seconds
            try:
                self.debates_tab.refresh()
            except Exception:
                pass
        self.root.after(POLL_MS, self.tick)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="all-ai-view", description="all-ai 即時儀表板：只看各家 AI 正在做什麼")
    ap.add_argument("--no-top", action="store_true", help="不要置頂")
    ap.add_argument("--dir", default=None, help="log 資料夾（預設 %%LOCALAPPDATA%%\\ai-relay\\live）")
    args = ap.parse_args(argv)
    import tkinter as tk
    root = tk.Tk()
    dash = Dashboard(root, args.dir or LIVE_DIR, topmost=not args.no_top)
    dash.tick()
    root.mainloop()


if __name__ == "__main__":
    main()
