"""The dashboard's routing and discussion tabs (Tkinter). All logic lives in view_routing / view_debates."""
from __future__ import annotations

from pathlib import Path

from . import view_debates, view_routing
from .config import PROJECT_DIR, load_models
from .survey import SurveyError

_FONT = ("Microsoft JhengHei UI", 10)


def _palette(colors):
    from .theme import PALETTE

    return colors or PALETTE["light"]


class RoutingTab:
    def __init__(self, parent, project_dir=PROJECT_DIR, colors=None) -> None:
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.c = _palette(colors)
        self.project_dir = Path(project_dir)
        self.frame = ttk.Frame(parent, padding=(16, 12))
        self.unsaved_visible = False
        self._loading = False
        self.vars: dict[tuple[str, str, str], tk.StringVar] = {}
        self.model_labels: dict[tuple[str, str], tk.Label] = {}
        self.models: dict = {}
        self.routing: dict = {}
        top = ttk.Frame(self.frame)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="改完要按「儲存」才會生效；儲存只存在這台電腦（本機 git 紀錄），不會推上 GitHub。",
                  style="Muted.TLabel").pack(side="left")
        self.status = tk.Label(top, text="", font=_FONT, bg=self.c["bg"], fg=self.c["fg_muted"])
        self.status.pack(side="right")
        self.unsaved = tk.Label(top, text="● 尚未儲存", font=_FONT, bg=self.c["bg"], fg=self.c["warn"])
        self.grid_frame = ttk.Frame(self.frame)
        self.grid_frame.pack(fill="both", expand=True)
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x", pady=(12, 0))
        self.save_btn = ttk.Button(bar, text="儲存", command=self.save, style="Accent.TButton")
        self.save_btn.pack(side="left")
        self.revert_btn = ttk.Button(bar, text="還原（放棄未儲存的修改）", command=self.reload)
        self.revert_btn.pack(side="left", padx=8)
        self.reload()

    def _routing_path(self) -> Path:
        return self.project_dir / "config" / "routing.yaml"

    def reload(self) -> None:
        tk, ttk = self.tk, self.ttk
        for w in self.grid_frame.winfo_children():
            w.destroy()
        self.vars.clear()
        self.model_labels.clear()
        try:
            self.routing = view_routing.load(self._routing_path())
            self.models = load_models(self.project_dir / "config" / "models.yaml")
        except (OSError, ValueError) as e:
            self.status.configure(text=f"讀不到分派表：{e}", fg=self.c["error"])
            return
        heads = ["任務類型", "主要 AI", "等級", "備用 AI", "等級", "理由（主要）"]
        for c, h in enumerate(heads):
            ttk.Label(self.grid_frame, text=h, font=(_FONT[0], 10, "bold"), style="Muted.TLabel").grid(
                row=0, column=c, sticky="w", padx=(16 if c == 3 else 4, 4), pady=(0, 6))
        r = 1
        for task, v in view_routing.task_items(self.routing):
            ttk.Label(self.grid_frame, text=task).grid(row=r, column=0, sticky="w", padx=4, pady=5)
            for col, side, key, choices in ((1, "primary", "worker", view_routing.WORKER_CHOICES),
                                            (2, "primary", "tier", view_routing.TIER_CHOICES),
                                            (3, "backup", "worker", view_routing.WORKER_CHOICES),
                                            (4, "backup", "tier", view_routing.TIER_CHOICES)):
                var = tk.StringVar(value=str(v[side].get(key)))
                var.trace_add("write", lambda *_: self._mark())
                self.vars[(task, side, key)] = var
                ttk.Combobox(self.grid_frame, textvariable=var, values=choices, state="readonly", width=10).grid(
                    row=r, column=col, padx=(16 if col == 3 else 4, 4), pady=5)
            rv = tk.StringVar(value=str(v["primary"].get("reason", "")))
            rv.trace_add("write", lambda *_: self._mark())
            self.vars[(task, "primary", "reason")] = rv
            ttk.Entry(self.grid_frame, textvariable=rv, width=48).grid(row=r, column=5, sticky="we", padx=4, pady=5)
            r += 1
        self.grid_frame.grid_columnconfigure(5, weight=1)
        self.status.configure(text="已載入", fg=self.c["fg_muted"])
        self._mark()

    def _mark(self) -> None:
        """Show 「● 尚未儲存」 and enable Save/Revert only while there are unsaved edits."""
        if not hasattr(self, "save_btn"):
            return
        d = self.dirty()
        if d != self.unsaved_visible:
            if d:
                self.unsaved.pack(side="right", padx=(0, 12))
            else:
                self.unsaved.pack_forget()
            self.unsaved_visible = d
        state = "normal" if d else "disabled"
        self.save_btn.configure(state=state)
        self.revert_btn.configure(state=state)

    def _collect(self) -> dict:
        new = self.routing
        for (task, side, key), var in self.vars.items():
            if str(new[task][side].get(key)) != var.get():
                new = view_routing.with_edit(new, task, side, self.models, **{key: var.get()})
        return new

    def dirty(self) -> bool:
        try:
            return bool(view_routing.describe_changes(self.routing, self._collect()))
        except Exception:
            return False

    def save(self) -> None:
        from tkinter import messagebox
        try:
            res = view_routing.save(self.project_dir, self._collect())
        except (SurveyError, ValueError, KeyError) as e:
            messagebox.showerror("沒有儲存", f"分派表沒有通過檢查，沒有寫入：\n{e}")
            return
        except OSError as e:
            messagebox.showerror("沒有儲存", f"寫檔失敗：{e}")
            return
        if not res["changed"]:
            self.status.configure(text="沒有任何修改", fg=self.c["fg_muted"])
            return
        note = f"已儲存 {len(res['changed'])} 處修改（本機紀錄）"
        if res["error"]:
            note += f"；git：{res['error']}"
        self.reload()
        self.status.configure(text=note, fg=self.c["ok"])


class DebatesTab:
    def __init__(self, parent, log_dir=None, colors=None) -> None:
        import tkinter as tk
        from tkinter import ttk
        self.tk = tk
        c = self.c = _palette(colors)
        self.log_dir = log_dir
        self.frame = ttk.Frame(parent, padding=(16, 12))
        self.debates: list[dict] = []
        self.calls: list[dict] = []
        self._mtime = None
        paned = ttk.PanedWindow(self.frame, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = ttk.Frame(paned)
        right = ttk.Frame(paned)
        paned.add(left, weight=1)
        paned.add(right, weight=2)
        lb = dict(exportselection=False, font=_FONT, height=12, bg=c["surface"], fg=c["fg"], borderwidth=0,
                  highlightthickness=1, highlightbackground=c["border"], highlightcolor=c["accent"],
                  selectbackground=c["accent"], selectforeground=c["accent_fg"], activestyle="none")
        ttk.Label(left, text="討論（debate）", font=(_FONT[0], 10, "bold"), style="Muted.TLabel").pack(fill="x", pady=(0, 4))
        self.debate_list = tk.Listbox(left, **lb)
        self.debate_list.pack(fill="both", expand=True)
        ttk.Label(left, text="一般呼叫", font=(_FONT[0], 10, "bold"), style="Muted.TLabel").pack(fill="x", pady=(12, 4))
        self.call_list = tk.Listbox(left, **lb)
        self.call_list.pack(fill="both", expand=True)
        self.text = tk.Text(right, wrap="word", state="disabled", font=_FONT, bg=c["surface"], fg=c["fg"], borderwidth=0,
                            highlightthickness=1, highlightbackground=c["border"], padx=16, pady=12, spacing1=2, spacing3=2)
        bar = ttk.Scrollbar(right, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True, padx=(8, 0))
        self.debate_list.bind("<<ListboxSelect>>", lambda e: self._select(self.debate_list))
        self.call_list.bind("<<ListboxSelect>>", lambda e: self._select(self.call_list))
        self._set_text("在左邊點一筆討論或呼叫，這裡會顯示完整內容。")
        self.refresh(force=True)

    @staticmethod
    def _format_call(r: dict) -> str:
        return (f"{view_debates.call_title(r)}\n\n任務：{r.get('task', '')}\n\n結果摘要：\n{r.get('result_summary', '')}\n\n"
                f"用時：{r.get('seconds')} 秒　工作資料夾：{r.get('workdir') or '-'}")

    def _set_text(self, s: str) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", s)
        self.text.configure(state="disabled")

    def _select(self, lb) -> None:
        """Only one list keeps a selection, so it is always clear which record the right side shows."""
        other = self.call_list if lb is self.debate_list else self.debate_list
        if lb.curselection():
            other.selection_clear(0, "end")
        if lb is self.debate_list:
            self._show(lb, self.debates, view_debates.format_debate)
        else:
            self._show(lb, self.calls, self._format_call)

    def _show(self, lb, items, fmt) -> None:
        sel = lb.curselection()
        if sel and sel[0] < len(items):
            self._set_text(fmt(items[sel[0]]))

    def refresh(self, force: bool = False) -> None:
        from .config import LOG_DIR
        path = Path(self.log_dir or LOG_DIR) / "calls.jsonl"
        try:
            m = path.stat().st_mtime
        except OSError:
            m = None
        if not force and m == self._mtime:
            return
        self._mtime = m
        self.debates, self.calls = view_debates.split(view_debates.load_records(self.log_dir or LOG_DIR))
        for lb, items, title in ((self.debate_list, self.debates, view_debates.debate_title),
                                 (self.call_list, self.calls, view_debates.call_title)):
            lb.delete(0, "end")
            for r in items:
                lb.insert("end", title(r))
