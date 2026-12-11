import builtins
import re

import pytest

from all_ai import theme
from all_ai.theme import PALETTE, STATE_STYLE


def _lum(hex_):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_palettes_have_same_keys_and_valid_hex():
    assert PALETTE["light"].keys() == PALETTE["dark"].keys()
    assert all(re.fullmatch(r"#[0-9A-Fa-f]{6}", v) for p in PALETTE.values() for v in p.values())
    assert PALETTE["light"]["accent"] == "#0067C0" and PALETTE["dark"]["bg"] == "#1C1C1C"


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_text_contrast_at_least_4_5(mode):
    p = PALETTE[mode]
    for fg in ("fg", "fg_muted"):
        for bg in ("bg", "surface", "log_bg"):
            assert _contrast(p[fg], p[bg]) >= 4.5, (mode, fg, bg)
    for s in ("ok", "warn", "error"):
        assert _contrast(p[s], p[s + "_bg"]) >= 4.5, (mode, s)


def test_every_state_has_symbol_and_word():
    assert set(STATE_STYLE) == {"ok", "warn", "error", "checking"}
    assert STATE_STYLE["error"] == ("✕", "異常")


@pytest.mark.parametrize("value,dark", [(0, True), (1, False), (None, False)])
def test_is_dark_mode_reads_registry(monkeypatch, value, dark):
    monkeypatch.setattr(theme, "_apps_use_light_theme", lambda: value)
    assert theme.is_dark_mode() is dark


def test_fonts_have_all_roles():
    f = theme.fonts(available={"Microsoft JhengHei UI", "Consolas"})
    assert set(f) == {"ui", "ui_small", "title", "summary", "log"}
    assert f["log"][0] == "Consolas" and f["summary"] == ("Microsoft JhengHei UI", 13, "bold")


def test_theme_without_sv_ttk_falls_back(monkeypatch, tk_root):
    real_import = builtins.__import__

    def no_sv(name, *a, **k):
        if name == "sv_ttk":
            raise ImportError("no sv_ttk")
        return real_import(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_sv)
    monkeypatch.setattr(theme, "is_dark_mode", lambda: False)
    colors = theme.apply(tk_root)
    from tkinter import ttk
    assert ttk.Style(tk_root).theme_use() == "clam" and colors == PALETTE["light"]
