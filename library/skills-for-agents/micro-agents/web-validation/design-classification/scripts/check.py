"""Design classification validation: check that the project's design is the page type the user chose, complete.

check_classification() reads project.json, design/selection.json and design/profile.json, and checks, in order:
- the recorded answer means the recorded page type, which is one of the six, and project.json agrees;
- the profile is for that type and has every field;
- the profile has the type's layout, title component and chrome, and every signature component of the type
  (this checker's own criteria, assets/criteria.json); every rule's component is in its components, and every
  region it names is in the layout;
- the light and dark tokens are complete #rrggbb colours, the fonts and the type scale are set, the
  breakpoints are in order, and the theme and menu behaviours are there.
It changes no file. It prints "RESULT: PASS check_classification: ..." or "RESULT: BLOCKED
check_classification: ..." first, and never raises.
"""
import json
import os
import re
from pathlib import Path

PROJECT = "project.json"
SELECTION = "design/selection.json"
PROFILE = "design/profile.json"
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _skill() -> Path:
    return Path(os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1])


def _a(word) -> str:
    """"a dashboard", "an admin": the word with its article."""
    word = str(word)
    return f"a{'n' if word[:1] in 'aeiou' else ''} {word}"


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _normalise(text, aliases: dict) -> str:
    value = " ".join(str(text or "").replace("_", " ").split()).strip("\"'`.").lower()
    return aliases.get(value, value.replace(" ", "-"))


def check_classification():
    """Check the chosen page type and its full design profile."""
    def work():
        folder = _output()
        for rel, step in ((PROJECT, "create_structure"), (SELECTION, "select_profile"), (PROFILE, "apply_profile")):
            if not (folder / rel).is_file():
                return False, f"there is no {rel}; {step} has not run", []
        project = json.loads((folder / PROJECT).read_text(encoding="utf-8"))
        selection = json.loads((folder / SELECTION).read_text(encoding="utf-8"))
        profile = json.loads((folder / PROFILE).read_text(encoding="utf-8"))
        criteria = json.loads((_skill() / "assets" / "criteria.json").read_text(encoding="utf-8"))
        types = criteria["types"]

        # the choice
        chosen = selection.get("page_type")
        if chosen not in types:
            return False, f"the selection records {chosen!r}, which is not one of {', '.join(sorted(types))}", []
        answer = selection.get("answer")
        if not str(answer or "").strip():
            return False, "the selection does not record the user's answer", []
        if _normalise(answer, criteria["aliases"]) != chosen:
            return False, f"the user answered {answer!r}, but the selection records {chosen}", []
        if project.get("page_type") != chosen:
            return False, f"project.json records the page type {project.get('page_type')!r}, not the chosen {chosen}", []

        # the profile
        absent = [field for field in criteria["fields"] if field not in profile]
        if absent:
            return False, f"the profile has no {', '.join(absent)}", []
        if profile["page_type"] != chosen:
            other = str(profile["page_type"])
            return False, (f"the profile is for a{'n' if other[:1] in 'aeiou' else ''} {other} page, but the user "
                           f"chose {chosen}"), []
        if profile["profile_file"] != selection.get("profile_file"):
            return False, (f"the profile was made from {profile['profile_file']}, not the chosen "
                           f"{selection.get('profile_file')}"), []
        want = types[chosen]
        layout = profile["layout"] or {}
        if layout.get("name") != want["layout"]:
            return False, f"{_a(chosen)} page uses the {want['layout']} layout, not {layout.get('name')}", []
        regions = layout.get("regions") or []
        if profile["title"].get("component") != want["title"]:
            return False, f"{_a(chosen)} page's title is {_a(want['title'])}, not {_a(profile['title'].get('component'))}", []
        if profile["title"].get("region") not in regions:
            return False, f"the title's region {profile['title'].get('region')} is not in the {want['layout']} layout", []
        if list(profile["chrome"]) != want["chrome"]:
            return False, f"{_a(chosen)} page's chrome is {', '.join(want['chrome'])}, not {', '.join(profile['chrome'])}", []
        components = set(profile["components"])
        lacking = [name for name in want["signature"] if name not in components]
        if lacking:
            return False, f"{_a(chosen)} page needs the component{'s' if len(lacking) > 1 else ''} {', '.join(lacking)}, which the profile lacks", []
        used = {profile["title"]["component"], profile["fallback"], *profile["chrome"]}
        for rule in profile["rules"]:
            for part in [rule, *(rule.get("also") or [])]:
                used.add(part.get("component"))
                if part.get("region", "main") not in regions:
                    return False, (f"a rule puts {part.get('component')} in the region {part.get('region')}, which "
                                   f"the {want['layout']} layout does not have"), []
        stray = sorted(name for name in used - components if name)
        if stray:
            return False, f"the profile uses {', '.join(stray)} but does not list {'them' if len(stray) > 1 else 'it'} in its components", []

        # the look
        for theme in ("light", "dark"):
            tokens = (profile["tokens"] or {}).get(theme) or {}
            gaps = [name for name in criteria["tokens"] if name not in tokens]
            if gaps:
                return False, f"the {theme} theme has no {', '.join(gaps)} token", []
            odd = [name for name in criteria["tokens"] if not HEX.match(str(tokens[name]))]
            if odd:
                return False, f"the {theme} theme's {odd[0]} token is {tokens[odd[0]]}, not a #rrggbb colour", []
        empty = [role for role in criteria["fonts"] if not str((profile["fonts"] or {}).get(role) or "").strip()]
        if empty:
            return False, f"the profile sets no {empty[0]} font", []
        steps = (profile["typography"] or {}).get("steps") or {}
        if sorted(steps) != sorted(criteria["steps"]):
            return False, "the profile's type scale does not have the steps -1 to 5", []
        points = profile["breakpoints"] or {}
        if not (isinstance(points.get("md"), int) and isinstance(points.get("lg"), int) and points["md"] < points["lg"]):
            return False, "the profile's breakpoints md and lg are not in order", []
        missing = [name for name in criteria["behaviours"] if name not in profile["behaviours"]]
        if missing:
            return False, f"the profile lacks the behaviour {missing[0]}, which every page needs", []

        summary = (f"the {chosen} classification is sound: the user's answer {str(answer)!r} is recorded as {chosen} "
                   f"in selection.json and project.json; the profile has the {want['layout']} layout, a "
                   f"{want['title']} title, {len(components)} components with all of the type's own "
                   f"({', '.join(want['signature'])}), and complete {profile['palette']} colours in light and dark")
        lines = [f"regions: {', '.join(regions)}", f"chrome: {', '.join(profile['chrome'])}",
                 f"type: {profile['typography'].get('scale')} scale; breakpoints {points['md']}px and {points['lg']}px",
                 f"behaviours: {', '.join(profile['behaviours'])}"]
        return True, summary, lines
    return _report("check_classification", work)
