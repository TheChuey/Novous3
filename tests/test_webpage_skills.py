"""The Webpage Developer Squad's skills: the libraries agree with each other, and the whole chain of commands
turns every page type and every kind of content into a page that passes all five checks.

The chain runs each command the way a squad run does: checked with check_call and run by run_staged through
real CodeBuilder, in a copy of library/skills-for-agents. The two browser checks need Playwright (in the
sandbox's base Python); without it the chain test is skipped with that reason, never passed."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from orchestration.logic_orchestration import SkillsHost
from squad_skills import interface as sk

REPO_SKILLS = Path(__file__).resolve().parents[1] / "library" / "skills-for-agents"
PATTERNS = REPO_SKILLS / "squad/web-design/ui-ux-design-patterns"
PROFILES = REPO_SKILLS / "squad/web-design/design-profiles/assets/profiles"
HTML = REPO_SKILLS / "squad/web-html/html-components/assets/components"
CSS = REPO_SKILLS / "squad/web-css/css-design-library/assets/components"
JS = REPO_SKILLS / "squad/web-js/javascript-development/assets/event-handling"
CHECKS = REPO_SKILLS / "micro-agents/web-validation"
TYPES = ("dashboard", "storybook", "landing", "admin", "magazine", "e-commerce")
NO_BROWSER = ("Playwright is not installed", "no browser for Playwright")

# in the squad's order: each check runs right after its member's step, before the later steps exist
STEPS = [
    ("squad/project/filesystem-organization/scripts/structure.py", "create_structure", {}),
    ("squad/web-design/design-profiles/scripts/profiles.py", "select_profile", {"page_type": None}),
    ("squad/web-design/design-profiles/scripts/profiles.py", "apply_profile", {}),
    ("micro-agents/web-validation/design-classification/scripts/check.py", "check_classification", {}),
    ("squad/web-design/ui-ux-design-patterns/scripts/content.py", "analyze_content", {}),
    ("squad/web-design/ui-ux-design-patterns/scripts/layout.py", "plan_layout", {}),
    ("micro-agents/web-validation/design-specification/scripts/check.py", "check_spec", {}),
    ("squad/web-html/html-components/scripts/html_build.py", "build_structure", {}),
    ("squad/web-html/html-components/scripts/html_build.py", "build_components", {}),
    ("micro-agents/web-validation/html-validation/scripts/check.py", "check_html", {}),
    ("squad/web-css/css-design-library/scripts/css_build.py", "build_base_css", {}),
    ("squad/web-css/css-design-library/scripts/css_build.py", "build_component_css", {}),
    ("micro-agents/web-validation/css-validation/scripts/check.py", "check_css", {}),
    ("squad/web-js/javascript-development/scripts/js_build.py", "build_core_js", {}),
    ("squad/web-js/javascript-development/scripts/js_build.py", "build_behaviours", {}),
    ("micro-agents/web-validation/javascript-validation/scripts/check.py", "check_js", {}),
]
SKILL_IDS = sorted({script.split("/scripts/")[0] for script, _, _ in STEPS})


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _catalogue() -> dict:
    data = _json(PATTERNS / "assets/ui-ux-design-patterns/components.json")
    return {name: rule for name, rule in data.items() if name != "about"}


def _profile_components(profile: dict) -> set[str]:
    names = {profile["title_component"], profile["fallback"], *profile["chrome"]}
    for rule in profile["rules"]:
        names.add(rule["component"])
        names.update(extra["component"] for extra in rule.get("also") or [])
    return names


# --- The libraries agree ------------------------------------------------------------------------------

def test_every_component_has_a_template_and_styles():
    for name in _catalogue():
        assert (HTML / f"{name}.html").is_file(), f"no HTML template for {name}"
        assert (CSS / f"{name}.css").is_file(), f"no CSS for {name}"


def test_every_profile_names_only_catalogue_components_and_has_starter_content():
    catalogue = _catalogue()
    for page_type in TYPES:
        profile = _json(PROFILES / f"{page_type}.json")
        assert _profile_components(profile) <= set(catalogue), page_type
        starter = PATTERNS / "assets/starter-content" / page_type
        assert starter.is_dir() and any(starter.iterdir()), f"no starter content for {page_type}"


def test_every_behaviour_has_a_module_and_checker_criteria():
    catalogue = _catalogue()
    named = {name for rule in catalogue.values() for name in rule.get("behaviours") or []}
    named |= {name for rule in catalogue.values() for names in (rule.get("options") or {}).values() for name in names}
    for page_type in TYPES:
        named |= set(_json(PROFILES / f"{page_type}.json")["behaviours"])
    described = set(_json(JS / "behaviours.json")) - {"about"}
    for name in named:
        assert (JS / f"{name}.js").is_file(), f"no module for {name}"
        assert (CHECKS / f"javascript-validation/assets/criteria/{name}.js").is_file(), f"no criteria for {name}"
        assert name in described, f"behaviours.json does not describe {name}"
    assert set(_json(CHECKS / "design-specification/assets/criteria.json")["behaviours"]) == named


def test_the_checkers_own_criteria_agree_with_the_libraries():
    """The checkers keep their own copies on purpose; these must still say the same."""
    catalogue = _catalogue()
    spec_criteria = _json(CHECKS / "design-specification/assets/criteria.json")["components"]
    assert set(spec_criteria) == set(catalogue)
    for name, rule in catalogue.items():
        mine = spec_criteria[name]
        assert (mine["role"], mine["accepts"], mine["behaviours"], mine.get("options") or {}) == \
               (rule["role"], rule["accepts"], rule["behaviours"], rule.get("options") or {}), name
    types = _json(CHECKS / "design-classification/assets/criteria.json")["types"]
    assert set(types) == set(TYPES)
    for page_type, want in types.items():
        profile = _json(PROFILES / f"{page_type}.json")
        assert (profile["layout"], profile["title_component"], profile["chrome"]) == \
               (want["layout"], want["title"], want["chrome"]), page_type
        assert set(want["signature"]) <= _profile_components(profile), page_type


def test_the_two_browser_helpers_are_one_file():
    first = (CHECKS / "css-validation/scripts/_render.py").read_bytes()
    assert first == (CHECKS / "javascript-validation/scripts/_render.py").read_bytes()


def test_the_skills_load_without_problems():
    skills, missing, problems = sk.find(REPO_SKILLS, SKILL_IDS)
    assert not missing and not problems and len(skills) == len(SKILL_IDS), (missing, problems)
    for skill in skills:
        assert not skill.problems, (skill.id, skill.problems)


# --- The whole chain ----------------------------------------------------------------------------------

@pytest.fixture
def skills(tmp_path) -> list[sk.Skill]:
    root = tmp_path / "skills"
    shutil.copytree(REPO_SKILLS, root, ignore=shutil.ignore_patterns("__pycache__"))
    found, missing, problems = sk.find(root, SKILL_IDS)
    assert not missing and not problems
    return found


CHAINS = [(page_type, "") for page_type in TYPES] + [
    ("magazine", "html-page"), ("landing", "markdown"), ("storybook", "plain-text"), ("e-commerce", "data"),
    ("storybook", "long-story"),   # one untitled story: cut into pages, and no menu (no nav links)
]


@pytest.mark.parametrize("page_type,content", CHAINS, ids=[f"{t}-{c or 'starter'}" for t, c in CHAINS])
def test_the_chain_builds_a_page_that_passes_every_check(page_type, content, skills, tmp_path):
    project = tmp_path / "MyWebApp"
    source = str(PATTERNS / "tests/content" / content) if content else ""
    before = {path: path.read_bytes() for path in Path(source).rglob("*") if path.is_file()} if source else {}
    lines = {}
    for script, command, values in STEPS:
        args = {key: (page_type if value is None else value) for key, value in values.items()}
        call, problems = sk.check_call(skills, script, command, args)
        assert call and not problems, problems
        result = sk.run_staged(call, sk.Folders(str(project), source), SkillsHost.execute)
        line = result.line or result.problem
        if result.status != sk.PASS and any(reason in line for reason in NO_BROWSER):
            pytest.skip(f"{command}: {line}")
        assert result.status == sk.PASS, f"{command}: {line}"
        lines[command] = line
    assert (lines["analyze_content"].count("starter content") > 0) == (not content)
    for rel in ("site/index.html", "site/css/components.css", "site/js/behaviours.js",
                "design/preview-desktop.png", "design/preview-mobile.png"):
        assert (project / rel).is_file(), rel
    assert re.search(r"all \d+ behaviours? of the .+ page work in the browser", lines["check_js"])
    if source:  # the content folder is only ever read
        assert before == {path: path.read_bytes() for path in Path(source).rglob("*") if path.is_file()}
