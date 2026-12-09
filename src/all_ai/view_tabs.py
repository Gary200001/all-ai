"""The dashboard's routing and discussion tabs (Tkinter). All logic lives in view_routing / view_debates."""
from __future__ import annotations

from pathlib import Path

from . import view_debates, view_routing
from .config import PROJECT_DIR, load_models
from .survey import SurveyError

_FONT = ("Microsoft JhengHei UI", 10)


class RoutingTab:
    def __init__(self, parent, project_dir=PROJECT_DIR) -> None:
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.project_dir = Path(project_dir)
        self.frame = tk.Frame(parent)
        self.vars: dict[tuple[str, str, str], tk.StringVar] = {}
        self.model_labels: dict[tuple[str, str], tk.Label] = {}
        self.models: dict = {}
        self.routing: dict = {}
        top = tk.Frame(self.frame)
        top.pack(fill="x", padx=8, pady=6)
        tk.Label(top, text="改完要按「儲存」才會生效；儲存只存在這台電腦（本機 git 紀錄），不會推上 GitHub。", font=_FONT, fg="#555").pack(side="left")
        self.status = tk.Label(top, text="", font=_FONT)
        self.status.pack(side="right")
        self.grid_frame = tk.Frame(self.frame)
        self.grid_frame.pack(fill="both", expand=True, padx=8)
        bar = tk.Frame(self.frame)
        bar.pack(fill="x", padx=8, pady=8)
        tk.Button(bar, text="儲存", command=self.save, width=10, font=_FONT).pack(side="left")
        tk.Button(bar, text="還原（放棄未儲存的修改）", command=self.reload, font=_FONT).pack(side="left", padx=8)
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
            self.status.configure(text=f"讀不到分派表：{e}", fg="#c62828")
            return
        heads = ["任務類型", "主要 AI", "等級", "備用 AI", "等級", "理由（主要）"]
        for c, h in enumerate(heads):
            tk.Label(self.grid_frame, text=h, font=(_FONT[0], 10, "bold")).grid(row=0, column=c, sticky="w", padx=4, pady=2)
        r = 1
        for task, v in self.routing.items():
            if task == "changes":
                continue
            tk.Label(self.grid_frame, text=task, font=_FONT).grid(row=r, column=0, sticky="w", padx=4)
            for col, side, key, choices in ((1, "primary", "worker", view_routing.WORKER_CHOICES),
                                            (2, "primary", "tier", view_routing.TIER_CHOICES),
                                            (3, "backup", "worker", view_routing.WORKER_CHOICES),
                                            (4, "backup", "tier", view_routing.TIER_CHOICES)):
                var = tk.StringVar(value=str(v[side].get(key)))
                self.vars[(task, side, key)] = var
                ttk.Combobox(self.grid_frame, textvariable=var, values=choices, state="readonly", width=10).grid(row=r, column=col, padx=4, pady=1)
            rv = tk.StringVar(value=str(v["primary"].get("reason", "")))
            self.vars[(task, "primary", "reason")] = rv
            tk.Entry(self.grid_frame, textvariable=rv, width=48, font=_FONT).grid(row=r, column=5, sticky="we", padx=4)
            r += 1
        self.grid_frame.grid_columnconfigure(5, weight=1)
        self.status.configure(text="已載入", fg="#555")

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
            self.status.configure(text="沒有任何修改", fg="#555")
            return
        note = f"已儲存 {len(res['changed'])} 處修改（本機紀錄）"
        if res["error"]:
            note += f"；git：{res['error']}"
        self.reload()
        self.status.configure(text=note, fg="#2e7d32")


class DebatesTab:
    def __init__(self, parent, log_dir=None) -> None:
        import tkinter as tk
        self.tk = tk
        self.log_dir = log_dir
        self.frame = tk.Frame(parent)
        self.debates: list[dict] = []
        self.calls: list[dict] = []
        self._mtime = None
        left = tk.Frame(self.frame, width=420)
        left.pack(side="left", fill="y", padx=4, pady=4)
        left.pack_propagate(False)
        tk.Label(left, text="討論（debate）", font=(_FONT[0], 10, "bold"), anchor="w").pack(fill="x")
        self.debate_list = tk.Listbox(left, exportselection=False, font=_FONT, height=12)
        self.debate_list.pack(fill="both", expand=True)
        tk.Label(left, text="一般呼叫", font=(_FONT[0], 10, "bold"), anchor="w").pack(fill="x", pady=(6, 0))
        self.call_list = tk.Listbox(left, exportselection=False, font=_FONT, height=12)
        self.call_list.pack(fill="both", expand=True)
        right = tk.Frame(self.frame)
        right.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        self.text = tk.Text(right, wrap="word", state="disabled", font=_FONT, bg="#fafafa")
        bar = tk.Scrollbar(right, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.debate_list.bind("<<ListboxSelect>>", lambda e: self._show(self.debate_list, self.debates, view_debates.format_debate))
        self.call_list.bind("<<ListboxSelect>>", lambda e: self._show(self.call_list, self.calls, self._format_call))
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

    def _show(self, lb, items, fmt) -> None:
        sel = lb.curselection()
        if sel:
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
