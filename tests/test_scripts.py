from all_ai.config import PROJECT_DIR

SHORTCUT = PROJECT_DIR / "scripts" / "make_shortcut.ps1"


def test_shortcut_script_targets_pythonw_on_the_real_desktop():
    raw = SHORTCUT.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # Windows PowerShell 5.1 needs the BOM to read Chinese text
    s = raw.decode("utf-8-sig")
    for needle in ("[Environment]::GetFolderPath('Desktop')", "pythonw.exe", "-m all_ai.view", "WScript.Shell",
                   "SupportsShouldProcess", "IconLocation"):
        assert needle in s, needle
    assert "C:\\Users\\" not in s and "$HOME" in s  # no hard-coded user folder
