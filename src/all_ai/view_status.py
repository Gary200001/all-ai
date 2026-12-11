"""The dashboard's 狀態 tab: one row per health check with a light, a plain-language fix and (when safe) a button.

Checks run in background threads (they start programs and wait on the network); results come back through a queue
that the Tk main loop drains with after(), so no thread ever touches a widget."""
from __future__ import annotations

import os
import queue
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import ttk
from typing import Callable

from . import status_checks
from .status_checks import CHECKS, CheckResult, summarize
from .theme import STATE_COLOR_KEY, STATE_STYLE, fonts

ACTION_LABEL = {"start_ollama": "啟動 Ollama", "goto_routing": "前往分派表", "open_pending": "打開資料夾"}


def _work(runner: Callable[[str], CheckResult], key: str, out: queue.Queue) -> None:
    """Runs on a worker thread. Holds only the runner, the key and the queue - never the tab - so no Tk object is
    ever released on this thread (Tcl aborts the process if that happens)."""
    try:
        r = runner(key)
    except Exception as e:  # noqa: BLE001 - run_check never raises, but a substitute runner might
        r = CheckResult(key, dict(CHECKS)[key], "error", f"檢查時出錯：{e}")
    out.put(r)


class Row:
    def __init__(self, parent, key: str, title: str, colors: dict, f: dict, on_action) -> None:
        self.key, self.title, self.colors, self.on_action = key, title, colors, on_action
        self.state, self.fix_text, self.fix_visible, self.action_button = "checking", "", False, None
        self.frame = tk.Frame(parent, bg=colors["surface"], highlightbackground=colors["border"], highlightthickness=1)
        self.frame.grid_columnconfigure(1, weight=1)
        self.pill = tk.Label(self.frame, font=f["ui"], width=8, padx=6, pady=2)
        self.pill.grid(row=0, column=0, rowspan=2, sticky="nw", padx=(12, 8), pady=10)
        self.head = tk.Label(self.frame, font=f["title"], anchor="w", justify="left", bg=colors["surface"], fg=colors["fg"])
        self.head.grid(row=0, column=1, sticky="we", pady=(10, 2))
        self.fix = tk.Label(self.frame, font=f["ui"], anchor="w", justify="left", bg=colors["surface"], fg=colors["fg_muted"])
        self.btn_holder = tk.Frame(self.frame, bg=colors["surface"], width=130)
        self.btn_holder.grid(row=0, column=2, rowspan=2, sticky="ne", padx=12, pady=8)
        self.frame.bind("<Configure>", lambda e: self._wrap(e.width))
        self.show(CheckResult(key, title, "checking", "檢查中…"))

    def _wrap(self, width: int) -> None:
        w = max(200, width - 300)
        self.head.configure(wraplength=w)
        self.fix.configure(wraplength=w)

    def show(self, r: CheckResult) -> None:
        c = self.colors
        self.state = r.state
        sym, word = STATE_STYLE[r.state]
        k = STATE_COLOR_KEY[r.state]
        self.pill.configure(text=f"{sym} {word}", fg=c[k], bg=c[k + "_bg"])
        self.head.configure(text=f"{self.title} - {r.summary}")
        self.set_fix(r.fix if r.state in ("warn", "error") else "")
        if self.action_button is not None:
            self.action_button.destroy()
            self.action_button = None
        if r.action and r.state != "checking":
            label = "複製登入指令" if r.action.startswith("copy:") else ACTION_LABEL.get(r.action, "處理")
            self.action_button = ttk.Button(self.btn_holder, text=label, command=lambda a=r.action: self.on_action(self.key, a))
            self.action_button.pack(anchor="e")

    def set_fix(self, text: str) -> None:
        self.fix_text = text
        self.fix_visible = bool(text)
        if text:
            self.fix.configure(text=f"怎麼修：{text}")
            self.fix.grid(row=1, column=1, sticky="we", pady=(0, 10))
        else:
            self.fix.grid_remove()


class StatusTab:
    def __init__(self, parent, root, colors: dict, on_goto_routing: Callable[[], None],
                 runner: Callable[[str], CheckResult] | None = None) -> None:
        self.root, self.colors, self.on_goto_routing = root, colors, on_goto_routing
        self.runner = runner or (lambda key: status_checks.run_check(key))
        self.running = False
        self.results: dict[str, CheckResult] = {}
        self.queue: queue.Queue = queue.Queue()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="status")
        f = fonts()
        self.frame = ttk.Frame(parent, padding=(16, 12))
        self.frame.grid_columnconfigure(0, weight=1)

        card = tk.Frame(self.frame, bg=colors["surface"], highlightbackground=colors["border"], highlightthickness=1)
        card.grid(row=0, column=0, sticky="we", pady=(0, 8))
        card.grid_columnconfigure(1, weight=1)
        self.edge = tk.Frame(card, width=4, bg=colors["idle"])
        self.edge.grid(row=0, column=0, rowspan=2, sticky="ns")
        self.summary = tk.Label(card, font=f["summary"], anchor="w", bg=colors["surface"], fg=colors["fg"])
        self.summary.grid(row=0, column=1, sticky="we", padx=12, pady=(10, 2))
        self.when = tk.Label(card, font=f["ui_small"], anchor="w", bg=colors["surface"], fg=colors["fg_muted"])
        self.when.grid(row=1, column=1, sticky="we", padx=12, pady=(0, 10))
        self.button = ttk.Button(card, text="重新檢查", style="Accent.TButton", command=self.recheck)
        self.button.grid(row=0, column=2, rowspan=2, sticky="e", padx=12)
        self.progress = ttk.Progressbar(card, maximum=len(CHECKS), mode="determinate")

        body = ttk.Frame(self.frame)
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        self.frame.grid_rowconfigure(1, weight=1)
        self.rows: dict[str, Row] = {}
        for i, (key, title) in enumerate(CHECKS):
            row = Row(body, key, title, colors, f, self.run_action)
            row.frame.grid(row=i, column=0, sticky="we", pady=(0, 6))
            self.rows[key] = row
        self.recheck()

    # ------------------------------------------------------------------ running checks
    @property
    def summary_text(self) -> str:
        return self.summary.cget("text")

    def recheck(self) -> None:
        if self.running:
            return
        self.running = True
        self.results.clear()
        for row in self.rows.values():
            row.show(CheckResult(row.key, row.title, "checking", "檢查中…"))
        self.button.configure(state="disabled", text="檢查中…")
        self.progress.configure(value=0)
        self.progress.grid(row=2, column=0, columnspan=3, sticky="we")
        self.edge.configure(bg=self.colors["idle"])
        self._set_summary("checking")
        status_checks.preload()
        for key, _ in CHECKS:
            self.pool.submit(_work, self.runner, key, self.queue)
        self.root.after(50, self._drain)

    def _recheck_one(self, key: str) -> None:
        self.rows[key].show(CheckResult(key, dict(CHECKS)[key], "checking", "檢查中…"))
        self.pool.submit(_work, self.runner, key, self.queue)
        self.root.after(50, self._drain)

    def _drain(self) -> None:
        try:
            while True:
                r = self.queue.get_nowait()
                self.results[r.key] = r
                self.rows[r.key].show(r)
        except queue.Empty:
            pass
        if self.running:
            self.progress.configure(value=len(self.results))
            if len(self.results) >= len(CHECKS):
                self.running = False
                self.progress.grid_remove()
                self.button.configure(state="normal", text="重新檢查")
            else:
                self._set_summary("checking")
        if not self.running and len(self.results) >= len(CHECKS):
            self._set_summary("done")
        if self.running or not self.queue.empty() or any(r.state == "checking" for r in self.rows.values()):
            self.root.after(100, self._drain)

    def _set_summary(self, phase: str) -> None:
        c = self.colors
        if phase == "checking":
            self.summary.configure(text=f"正在檢查…（已完成 {len(self.results)}/{len(CHECKS)}）", fg=c["fg"])
            self.when.configure(text="每一項會陸續亮燈")
            return
        state, text = summarize([self.results[k] for k, _ in CHECKS if k in self.results])
        self.edge.configure(bg=c[STATE_COLOR_KEY[state]])
        self.summary.configure(text=text, fg=c["fg"])
        self.when.configure(text=time.strftime("%H:%M 檢查"))

    # ------------------------------------------------------------------ actions
    def run_action(self, key: str, action: str) -> None:
        row = self.rows[key]
        if action.startswith("copy:"):
            cmd = action.removeprefix("copy:")
            self.root.clipboard_clear()
            self.root.clipboard_append(cmd)
            row.set_fix(f"已複製「{cmd}」，打開終端機（PowerShell）貼上後按 Enter，照畫面登入。")
        elif action == "goto_routing":
            self.on_goto_routing()
        elif action == "open_pending":
            path = status_checks.PROJECT_DIR / "待決定"
            if path.exists():
                os.startfile(path)  # noqa: S606 - opens a folder in Explorer, nothing else
        elif action == "start_ollama":
            try:
                status_checks.start_ollama()
            except OSError as e:
                row.set_fix(f"啟動失敗：{e}。請從開始功能表打開 Ollama。")
                return
            row.set_fix("已送出啟動指令，3 秒後自動重新檢查這一項…")
            self.root.after(3000, lambda: self._recheck_one(key))

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)
