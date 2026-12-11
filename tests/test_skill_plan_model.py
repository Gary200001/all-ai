import pytest
import yaml

from all_ai.config import PROJECT_DIR

SKILL = PROJECT_DIR / "skills" / "plan-model" / "SKILL.md"


def _text():
    return SKILL.read_text(encoding="utf-8")


def test_skill_frontmatter_name_matches_folder():
    fm = yaml.safe_load(_text().split("---")[1])
    assert fm["name"] == "plan-model" and fm["description"] and "model" not in fm


@pytest.mark.parametrize("word", ["opus", "sonnet", "haiku", "gpt-", "gemini-4", "hydrogen", "neon", "carbon", "argon"])
def test_skill_names_no_specific_model(word):
    assert word not in _text().lower()


def test_skill_mentions_all_three_hosts_and_approval():
    t = _text()
    for s in ("Claude Code", "Codex", "agy", 'phase="plan"', 'phase="execute"', "list_workers", "同意", "/plan-model", "$plan-model"):
        assert s in t, s


def test_skill_allows_a_stronger_model_of_the_same_vendor():
    assert "不要挑目前這家自己" not in _text()


def test_skill_explains_how_to_cancel():
    t = _text()
    assert "取消 plan-model" in t and "## 取消" in t


def test_installer_has_uninstall_switch():
    ps = (PROJECT_DIR / "scripts" / "install_skills.ps1").read_text(encoding="utf-8-sig")
    assert "[switch]$Uninstall" in ps and "Remove-Item" in ps
