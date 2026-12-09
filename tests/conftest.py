

import pytest


@pytest.fixture(autouse=True)
def _no_live_files_in_real_profile(tmp_path_factory, monkeypatch):
    """Tests that build a JobManager without live_dir must not write into the real %LOCALAPPDATA% folder or open windows."""
    from all_ai import jobs, liveview
    monkeypatch.setattr(liveview, "LIVE_DIR", tmp_path_factory.mktemp("live"))
    monkeypatch.setattr(liveview, "open_window", lambda path, title: None)
