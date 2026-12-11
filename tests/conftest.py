

import pytest


@pytest.fixture(autouse=True)
def _no_live_files_in_real_profile(tmp_path_factory, monkeypatch):
    """Tests that build a JobManager without live_dir must not write into the real %LOCALAPPDATA% folder or open windows."""
    from all_ai import jobs, liveview
    monkeypatch.setattr(liveview, "LIVE_DIR", tmp_path_factory.mktemp("live"))


@pytest.fixture(autouse=True)
def _no_calls_in_real_log(tmp_path_factory, monkeypatch):
    """Tests must not append to the real %LOCALAPPDATA%\\ai-relay\\logs\\calls.jsonl: the user reads that log in the dashboard."""
    from all_ai import logbook
    real, tmp = logbook.write, tmp_path_factory.mktemp("calllog")
    monkeypatch.setattr(logbook, "write", lambda rec, log_dir=None: real(rec, log_dir or tmp))


@pytest.fixture
def tk_root():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as e:  # no display
        pytest.skip(f"Tk unavailable: {e}")
    root.withdraw()
    yield root
    root.destroy()
