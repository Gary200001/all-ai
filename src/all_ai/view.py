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
PANE_STATE = {"running": "warn", "done": "ok", "failed": "error", "idle": "checking"}  # -> theme state colours
DEFAULT_GEOMETRY = "1500x760+60+60"
TABS = {"status": "狀態", "live": "即時", "routing": "分派表", "debates": "討論過程"}
EMPTY_TEXT = "尚無執行紀錄。AI 透過 all-ai 派工時，這裡會即時顯示它的輸出。"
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


def fit_geometry(geom: str, screen_w: int, screen_h: int) -> str:
    """Keep a remembered window position only if the window would still be on screen (monitors change)."""
    m = re.fullmatch(r"(\d+)x(\d+)(?:\+(-?\d+)\+(-?\d+))?", geom or "")
    if not m:
        return DEFAULT_GEOMETRY
    w, h = int(m.group(1)), int(m.group(2))
    if m.group(3) is None:
        return geom
    x, y = int(m.group(3)), int(m.group(4))
    if x < 0 or y < 0 or x + 100 > screen_w or y + 50 > screen_h or w < 400 or h < 300:
        return DEFAULT_GEOMETRY
    return geom


class Pane:
    def __init__(self, tk, parent, worker: str, colors: dict | None = None) -> None:
        from .theme import PALETTE, fonts

        c = self.colors = colors or PALETTE["light"]
        f = fonts()
        self.worker = worker
        self.frame = tk.Frame(parent, bg=c["surface"], highlightbackground=c["border"], highlightthickness=1)
        head = tk.Frame(self.frame, bg=c["surface"])
        head.pack(fill="x", padx=10, pady=(8, 6))
        self.dot = tk.Label(head, text="●", font=f["ui"], bg=c["surface"], fg=c["idle"])
        self.dot.pack(side="left")
        self.title = tk.Label(head, text=f"{LABEL[worker]} · 空閒", anchor="w", font=f["title"], bg=c["surface"], fg=c["fg"])
        self.title.pack(side="left", padx=(4, 0))
        self.pill = tk.Label(head, text="空閒", font=f["ui_small"], padx=8, pady=1, bg=c["idle_bg"], fg=c["idle"])
        self.pill.pack(side="right")
        body = tk.Frame(self.frame, bg=c["log_bg"])
        body.pack(fill="both", expand=True)
        self.text = tk.Text(body, wrap="word", state="disabled", bg=c["log_bg"], fg=c["fg"], insertbackground=c["fg"],
                            font=f["log"], borderwidth=0, padx=10, pady=8, spacing1=2, spacing3=2)
        self.text.tag_configure("empty", foreground=c["fg_muted"])
        from tkinter import ttk
        bar = ttk.Scrollbar(body, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self._show_empty()
        self.tailer = Tailer()
        self.status = "idle"
        self.job = ""

    def _show_empty(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", EMPTY_TEXT, "empty")
        self.text.configure(state="disabled")
        self.empty = True

    def set_title(self, status: str, job: str, seconds: float, stale: bool) -> None:
        name = STATUS_TEXT.get(status, "失敗" if status == "failed" else status)
        if stale:
            name = "久未更新"
        extra = f" · 工作 {job}" if job else ""
        sec = f" {seconds:.1f}s" if status in ("done", "failed") and seconds else ""
        self.title.configure(text=f"{LABEL[self.worker]} · {name}{extra}")
        k = "warn" if stale else PANE_STATE.get(status, "error" if status == "failed" else "checking")
        k = "idle" if k == "checking" else k
        self.dot.configure(fg=self.colors[k])
        self.pill.configure(text=f"{name}{sec}", fg=self.colors[k], bg=self.colors[k + "_bg"])


class Dashboard:
    def __init__(self, root, directory=LIVE_DIR, topmost: bool = False, state_file=STATE_FILE,
                 project_dir=None, log_dir=None, start_tab: str = "status") -> None:
        import tkinter as tk
        from tkinter import ttk
        from . import theme
        from .config import PROJECT_DIR
        from .view_status import StatusTab
        from .view_tabs import DebatesTab, RoutingTab
        self.root, self.directory, self.state_file = root, Path(directory), Path(state_file)
        self.colors = c = theme.apply(root)
        root.title("all-ai 儀表板")
        root.geometry(fit_geometry(self._load_geometry(), root.winfo_screenwidth(), root.winfo_screenheight()))
        top = ttk.Frame(root, padding=(16, 8, 16, 0))
        top.pack(fill="x")
        ttk.Label(top, text="all-ai", font=theme.fonts()["summary"]).pack(side="left")
        self.pin = tk.BooleanVar(value=bool(topmost))
        ttk.Checkbutton(top, text="釘選最上層", variable=self.pin, command=self.toggle_pin).pack(side="right")
        self.toggle_pin()
        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True, padx=16, pady=(8, 12))
        self.status_tab = StatusTab(self.notebook, root, c, on_goto_routing=lambda: self.notebook.select(self.routing_tab.frame))
        self.notebook.add(self.status_tab.frame, text=f"  {TABS['status']}  ")
        live = ttk.Frame(self.notebook, padding=(0, 8, 0, 0))
        live.grid_rowconfigure(0, weight=1)
        for i in range(len(WORKERS)):
            live.grid_columnconfigure(i, weight=1, uniform="pane")
        self.live = live
        self.notebook.add(live, text=f"  {TABS['live']}  ")
        self.routing_tab = RoutingTab(self.notebook, project_dir or PROJECT_DIR, colors=c)
        self.notebook.add(self.routing_tab.frame, text=f"  {TABS['routing']}  ")
        self.debates_tab = DebatesTab(self.notebook, log_dir, colors=c)
        self.notebook.add(self.debates_tab.frame, text=f"  {TABS['debates']}  ")
        self.panes: dict[str, Pane] = {}
        for i, w in enumerate(WORKERS):
            pane = Pane(tk, live, w, c)
            pane.frame.grid(row=0, column=i, sticky="nsew", padx=3, pady=3)
            self.panes[w] = pane
        order = list(TABS)
        self.notebook.select(order.index(start_tab) if start_tab in order else 0)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def toggle_pin(self) -> None:
        self.root.attributes("-topmost", bool(self.pin.get()))

    def _load_geometry(self) -> str:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8")).get("geometry") or DEFAULT_GEOMETRY
        except (OSError, ValueError):
            return DEFAULT_GEOMETRY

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
        self.status_tab.close()
        self.root.destroy()

    def refresh(self) -> None:
        latest = latest_logs(self.directory)
        for w, pane in self.panes.items():
            path = latest[w]
            try:
                reset, new = pane.tailer.poll(path)
                if reset or (new and pane.empty):
                    pane.text.configure(state="normal")
                    pane.text.delete("1.0", "end")
                    pane.text.configure(state="disabled")
                    pane.empty = False
                if reset:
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
        busy = any(p.status == "running" for p in self.panes.values())
        try:
            self.notebook.tab(self.live, text=f"  {TABS['live']}{' ●' if busy else ''}  ")
        except Exception:
            pass

    def tick(self) -> None:
        self.refresh()
        self._n = getattr(self, "_n", 0) + 1
        if self._n % 10 == 0:  # about every 5 seconds
            try:
                self.debates_tab.refresh()
            except Exception:
                pass
        self.root.after(POLL_MS, self.tick)


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="all-ai-view", description="all-ai 儀表板：狀態檢查、各家 AI 即時輸出、分派表、討論過程")
    ap.add_argument("--top", action="store_true", help="開啟時就釘選在最上層")
    ap.add_argument("--no-top", action="store_true", help=argparse.SUPPRESS)  # old flag: not pinning is now the default
    ap.add_argument("--tab", choices=list(TABS), default="status", help="開啟時停在哪個分頁（預設 status）")
    ap.add_argument("--dir", default=None, help="log 資料夾（預設 %%LOCALAPPDATA%%\\ai-relay\\live）")
    return ap.parse_args(argv)


def main(argv=None) -> None:
    args = parse_args(argv)
    from .theme import enable_dpi_awareness
    enable_dpi_awareness()
    import tkinter as tk
    root = tk.Tk()
    dash = Dashboard(root, args.dir or LIVE_DIR, topmost=args.top, start_tab=args.tab)
    dash.tick()
    root.mainloop()


if __name__ == "__main__":
    main()
