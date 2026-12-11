"""Look of the dashboard: Win11-style palette (designed with Gemini), dark-mode detection, DPI, ttk styles.

sv-ttk is optional: if it is installed it draws the Win11 widgets; if not (or if the environment is half broken) we
fall back to ttk's "clam" theme painted with the same palette, so the dashboard always opens."""
from __future__ import annotations

import ctypes

PALETTE: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#FAFAFA", "surface": "#FFFFFF", "log_bg": "#F4F5F7", "border": "#E2E5E9",
        "fg": "#1C1C1C", "fg_muted": "#5F6368", "accent": "#0067C0", "accent_fg": "#FFFFFF",
        "ok": "#15803D", "ok_bg": "#DCFCE7", "warn": "#B45309", "warn_bg": "#FEF3C7",
        "error": "#B91C1C", "error_bg": "#FEE2E2", "idle": "#52525B", "idle_bg": "#E4E4E7",
    },
    "dark": {
        "bg": "#1C1C1C", "surface": "#262626", "log_bg": "#141414", "border": "#383838",
        "fg": "#F3F4F6", "fg_muted": "#A1A1AA", "accent": "#4CC2FF", "accent_fg": "#FFFFFF",
        "ok": "#4ADE80", "ok_bg": "#143321", "warn": "#FBBF24", "warn_bg": "#3B2A0F",
        "error": "#F87171", "error_bg": "#3F191B", "idle": "#A1A1AA", "idle_bg": "#323236",
    },
}
STATE_STYLE: dict[str, tuple[str, str]] = {
    "ok": ("●", "正常"), "warn": ("▲", "提醒"), "error": ("✕", "異常"), "checking": ("◌", "檢查中"),
}
STATE_COLOR_KEY = {"ok": "ok", "warn": "warn", "error": "error", "checking": "idle"}
UI_FONT = "Microsoft JhengHei UI"
ACCENT_BUTTON_BG = "#0078D4"  # solid primary button (white text) in both modes


def _apps_use_light_theme() -> int | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return int(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except (OSError, ImportError, ValueError):
        return None


def is_dark_mode() -> bool:
    return _apps_use_light_theme() == 0


def enable_dpi_awareness() -> None:
    """Call before tk.Tk(): without it Windows bitmap-stretches the window and Chinese text looks blurry."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass


def fonts(available: set[str] | None = None) -> dict[str, tuple]:
    if available is None:
        try:
            import tkinter.font as tkfont

            available = set(tkfont.families())
        except Exception:  # noqa: BLE001 - no Tk root yet: just assume the defaults exist
            available = {UI_FONT, "Cascadia Mono"}
    log = next((f for f in ("Cascadia Mono", "Consolas") if f in available), "Courier New")
    return {"ui": (UI_FONT, 10), "ui_small": (UI_FONT, 9), "title": (UI_FONT, 11, "bold"),
            "summary": (UI_FONT, 13, "bold"), "log": (log, 10)}


def _dark_title_bar(root) -> None:
    try:
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)
    except (AttributeError, OSError):
        pass


def apply(root) -> dict[str, str]:
    """Style the whole app; returns the palette in use (widgets that are not ttk paint themselves from it)."""
    from tkinter import ttk

    mode = "dark" if is_dark_mode() else "light"
    c = PALETTE[mode]
    f = fonts()
    style = ttk.Style(root)
    try:
        import sv_ttk

        sv_ttk.set_theme(mode)
    except Exception:  # noqa: BLE001 - ImportError, or an sv-ttk that does not work with this Tk
        style.theme_use("clam")
        style.configure(".", background=c["bg"], foreground=c["fg"], fieldbackground=c["surface"],
                        bordercolor=c["border"], lightcolor=c["border"], darkcolor=c["border"],
                        troughcolor=c["log_bg"], font=f["ui"])
        style.configure("TButton", background=c["surface"], padding=(12, 5))
        style.map("TButton", background=[("active", c["log_bg"]), ("disabled", c["bg"])],
                  foreground=[("disabled", c["fg_muted"])])
        style.configure("TNotebook", background=c["bg"], borderwidth=0)
        style.configure("TNotebook.Tab", background=c["bg"], foreground=c["fg_muted"], padding=(16, 8))
        style.map("TNotebook.Tab", background=[("selected", c["surface"])], foreground=[("selected", c["fg"])])
        style.configure("TCombobox", fieldbackground=c["surface"], background=c["surface"], arrowcolor=c["fg"])
        style.configure("Treeview", background=c["surface"], fieldbackground=c["surface"], foreground=c["fg"], rowheight=26)
        style.configure("Treeview.Heading", background=c["bg"], foreground=c["fg_muted"])
        style.map("Treeview", background=[("selected", c["accent"])], foreground=[("selected", c["accent_fg"])])
        style.configure("TCheckbutton", background=c["bg"])
    style.configure("Accent.TButton", background=ACCENT_BUTTON_BG, foreground="#FFFFFF", padding=(14, 6))
    style.map("Accent.TButton", background=[("active", c["accent"]), ("disabled", c["idle_bg"])],
              foreground=[("disabled", c["fg_muted"])])
    style.configure("Card.TFrame", background=c["surface"])
    style.configure("Muted.TLabel", foreground=c["fg_muted"])
    style.configure("Card.TLabel", background=c["surface"], foreground=c["fg"])
    style.configure("CardMuted.TLabel", background=c["surface"], foreground=c["fg_muted"], font=f["ui"])
    style.configure("CardTitle.TLabel", background=c["surface"], foreground=c["fg"], font=f["title"])
    style.configure("Summary.TLabel", background=c["surface"], foreground=c["fg"], font=f["summary"])
    root.configure(background=c["bg"])
    if mode == "dark":
        _dark_title_bar(root)
    return c
