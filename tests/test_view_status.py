import threading

import pytest

from all_ai.status_checks import CHECKS, CheckResult, summarize
from all_ai.theme import PALETTE


def _result(key, state="ok", action=None):
    return CheckResult(key, dict(CHECKS)[key], state, f"{key} summary", "" if state == "ok" else f"{key} fix", action)


def _pump(root, tab, limit=200):
    for _ in range(limit):
        root.update()
        if not tab.running:
            return
        threading.Event().wait(0.01)
    raise AssertionError("checks never finished")


def _tab(tk_root, runner, goto=lambda: None):
    from all_ai.view_status import StatusTab

    return StatusTab(tk_root, tk_root, PALETTE["light"], on_goto_routing=goto, runner=runner)


def test_rows_created_for_every_check(tk_root):
    gate = threading.Event()

    def runner(key):
        gate.wait(2)
        return _result(key)
    tab = _tab(tk_root, runner)
    tk_root.update()
    assert len(tab.rows) == len(CHECKS) and all(r.state == "checking" for r in tab.rows.values())
    gate.set()
    _pump(tk_root, tab)


def test_results_fill_rows_and_summary(tk_root):
    states = {"ollama": "error", "survey": "warn"}
    tab = _tab(tk_root, lambda k: _result(k, states.get(k, "ok")))
    _pump(tk_root, tab)
    assert tab.rows["ollama"].state == "error" and tab.rows["env"].state == "ok"
    expected = summarize([_result(k, states.get(k, "ok")) for k, _ in CHECKS])[1]
    assert tab.summary_text.startswith(expected)


def test_ok_row_hides_fix_line(tk_root):
    tab = _tab(tk_root, lambda k: _result(k, "error" if k == "env" else "ok"))
    _pump(tk_root, tab)
    assert not tab.rows["cfg_claude"].fix_visible
    assert tab.rows["env"].fix_visible and tab.rows["env"].fix_text == "env fix"


def test_action_button_only_when_action(tk_root):
    tab = _tab(tk_root, lambda k: _result(k, "error", "start_ollama") if k == "ollama" else _result(k))
    _pump(tk_root, tab)
    assert tab.rows["ollama"].action_button is not None
    assert tab.rows["env"].action_button is None


def test_recheck_ignored_while_running(tk_root):
    gate, calls = threading.Event(), []

    def runner(key):
        calls.append(key)
        gate.wait(2)
        return _result(key)
    tab = _tab(tk_root, runner)
    tab.recheck()
    tab.recheck()
    gate.set()
    _pump(tk_root, tab)
    assert len(calls) == len(CHECKS)
    tab.recheck()
    _pump(tk_root, tab)
    assert len(calls) == 2 * len(CHECKS)


def test_copy_action_puts_command_on_clipboard(tk_root):
    tab = _tab(tk_root, lambda k: _result(k, "error", "copy:codex login") if k == "login_codex" else _result(k))
    _pump(tk_root, tab)
    tab.run_action("login_codex", "copy:codex login")
    assert tk_root.clipboard_get() == "codex login"
    assert "已複製" in tab.rows["login_codex"].fix_text


def test_goto_routing_action_calls_back(tk_root):
    hits = []
    tab = _tab(tk_root, lambda k: _result(k), goto=lambda: hits.append(1))
    _pump(tk_root, tab)
    tab.run_action("login_gemini", "goto_routing")
    assert hits == [1]


def test_a_runner_that_raises_still_finishes(tk_root):
    def runner(key):
        raise RuntimeError("boom")
    tab = _tab(tk_root, runner)
    _pump(tk_root, tab)
    assert all(r.state == "error" for r in tab.rows.values())


def test_preload_runs_in_main_thread_before_checks(tk_root, monkeypatch):
    from all_ai import status_checks
    order = []
    monkeypatch.setattr(status_checks, "preload", lambda: order.append(("preload", threading.current_thread().name)))
    tab = _tab(tk_root, lambda k: order.append(("run", k)) or _result(k))
    _pump(tk_root, tab)
    assert order[0] == ("preload", threading.main_thread().name)


def test_worker_threads_never_hold_the_tab():
    """If a worker thread drops the last reference to the tab, Tcl objects die on the wrong thread and Tk aborts."""
    import inspect
    from all_ai import view_status
    src = inspect.getsource(view_status.StatusTab.recheck) + inspect.getsource(view_status.StatusTab._recheck_one)
    assert "self.pool.submit(_work," in src and "lambda" not in src.split("self.pool.submit")[1].split(")")[0]
