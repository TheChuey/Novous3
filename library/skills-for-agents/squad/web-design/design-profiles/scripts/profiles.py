"""Design profiles: record the page type the user chose, and expand it into the project's full design.

The profiles are data in the skill's assets/profiles/<type>.json; the names they use (layouts, palettes, fonts,
type scales) are resolved from assets/web-design-patterns/. A new page type is one more profile file.
Commands run in the skill's output/ working folder, a copy of the project (NOVOUS_OUTPUT_DIR); what they write
there is copied back. Every command prints "RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..."
first and never raises. Standard library only.
"""
import json
import os
import re
from pathlib import Path

PROJECT_FILE = "project.json"
SELECTION = "design/selection.json"
PROFILE = "design/profile.json"
TOKENS = ("bg", "surface", "surface-2", "text", "muted", "border", "primary", "primary-contrast", "accent",
          "accent-contrast", "success", "danger", "shadow")
KEYS = ("type", "name", "description", "layout", "palette", "fonts", "type_scale", "shape", "title_component",
        "title_region", "chrome", "rules", "fallback", "behaviours", "breakpoints")
WHEN_KEYS = {"kind", "numeric", "subtype", "items_min", "items_max", "list_min", "quotes_min", "question_items",
             "heading", "first", "last", "link", "image", "categories_min"}
KINDS = {"section", "table", "records", "stats", "form", "gallery"}
ALIASES = {"landing page": "landing", "admin panel": "admin", "admin page": "admin", "ecommerce": "e-commerce",
           "e commerce": "e-commerce", "online shop": "e-commerce", "online store": "e-commerce", "shop": "e-commerce",
           "store": "e-commerce", "story book": "storybook"}


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _assets() -> Path:
    skill = os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1]
    return Path(skill) / "assets"


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(data) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _write(path: Path, text: str, overwrite) -> str:
    """Write a file of the project; one with other content is replaced only when overwrite is "yes"."""
    rel = path.relative_to(_output()).as_posix()
    if path.is_file():
        if path.read_text(encoding="utf-8") == text:
            return f"{rel}: unchanged"
        if str(overwrite or "").strip().lower() != "yes":
            raise FileExistsError(f"{rel} already holds other content; pass overwrite \"yes\" to replace it")
    existed = path.is_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return f"{rel}: {'replaced' if existed else 'written'}"


def _project() -> tuple[dict, str]:
    path = _output() / PROJECT_FILE
    if not path.is_file():
        return {}, "there is no project.json in the project; run create_structure first"
    try:
        data = _read(path)
    except ValueError as exc:
        return {}, f"project.json is not valid JSON: {exc}"
    if not isinstance(data, dict) or not data.get("name"):
        return {}, "project.json has no project name; run create_structure first"
    return data, ""


def _patterns() -> dict:
    folder = _assets() / "web-design-patterns"
    return {name: _read(folder / f"{name}.json") for name in ("layouts", "palettes", "fonts", "type-scales")}


def _profile_problems(kind: str, profile, patterns: dict) -> list[str]:
    """What is wrong with one profile file, so a broken custom profile is refused with its reason."""
    if not isinstance(profile, dict):
        return ["the file is not a JSON object"]
    problems = [f"it has no {key!r}" for key in KEYS if key not in profile]
    if problems:
        return problems
    if profile["type"] != kind:
        problems.append(f"its type {profile['type']!r} must equal the file name {kind!r}")
    layout = patterns["layouts"].get(profile["layout"])
    if not isinstance(layout, dict):
        problems.append(f"its layout {profile['layout']!r} is not in layouts.json")
        regions = []
    else:
        regions = layout.get("regions") or []
    palette = patterns["palettes"].get(profile["palette"])
    if not isinstance(palette, dict):
        problems.append(f"its palette {profile['palette']!r} is not in palettes.json")
    else:
        for theme in ("light", "dark"):
            missing = [token for token in TOKENS if token not in (palette.get(theme) or {})]
            if missing:
                problems.append(f"palette {profile['palette']} {theme} lacks {', '.join(missing)}")
    fonts = profile["fonts"] if isinstance(profile["fonts"], dict) else {}
    for role in ("body", "heading", "mono"):
        if fonts.get(role) not in patterns["fonts"] or fonts.get(role) == "about":
            problems.append(f"its {role} font {fonts.get(role)!r} is not in fonts.json")
    if profile["type_scale"] not in patterns["type-scales"] or profile["type_scale"] == "about":
        problems.append(f"its type_scale {profile['type_scale']!r} is not in type-scales.json")
    if profile["title_region"] not in regions:
        problems.append(f"its title_region {profile['title_region']!r} is not a region of the {profile['layout']} layout")
    points = profile["breakpoints"] if isinstance(profile["breakpoints"], dict) else {}
    if not (isinstance(points.get("md"), int) and isinstance(points.get("lg"), int) and 320 <= points["md"] < points["lg"]):
        problems.append("its breakpoints must be whole pixel widths with 320 <= md < lg")
    rules = profile["rules"] if isinstance(profile["rules"], list) else []
    if not rules:
        problems.append("it has no rules")
    for number, rule in enumerate(rules, 1):
        when = rule.get("when") if isinstance(rule, dict) else None
        if not isinstance(when, dict) or not isinstance(rule.get("component"), str):
            problems.append(f"rule {number} needs a 'when' object and a 'component' name")
            continue
        unknown = set(when) - WHEN_KEYS
        if unknown:
            problems.append(f"rule {number} tests unknown keys: {', '.join(sorted(unknown))}")
        if when.get("kind") not in KINDS:
            problems.append(f"rule {number} must test a kind: one of {', '.join(sorted(KINDS))}")
        if when.get("heading"):
            try:
                re.compile(str(when["heading"]))
            except re.error as exc:
                problems.append(f"rule {number}'s heading pattern does not compile: {exc}")
        for extra in [rule, *(rule.get("also") or [])]:
            if extra.get("region", "main") not in regions:
                problems.append(f"rule {number} places {extra.get('component')} in {extra.get('region')!r}, "
                                f"not a region of the {profile['layout']} layout")
    if "content" in profile:  # optional: how the content is cut, for example {"split_untitled": 2}
        rule = profile["content"]
        if not isinstance(rule, dict) or set(rule) - {"split_untitled"}:
            problems.append('its "content" must be an object with only "split_untitled"')
        elif not (isinstance(rule.get("split_untitled"), int) and 1 <= rule["split_untitled"] <= 20):
            problems.append('its "content" split_untitled must be a whole number from 1 to 20')
    return problems


def _profiles() -> dict:
    """Every profile file: {type: (data, problems)}."""
    patterns = _patterns()
    found = {}
    for path in sorted((_assets() / "profiles").glob("*.json")):
        try:
            data = _read(path)
        except ValueError as exc:
            found[path.stem] = ({}, [f"it is not valid JSON: {exc}"])
            continue
        found[path.stem] = (data, _profile_problems(path.stem, data, patterns))
    return found


def _normalise(text) -> str:
    value = " ".join(str(text or "").replace("_", " ").split()).strip("\"'`.").lower()
    value = re.sub(r"\s+(page|website|site|design)$", "", value).strip()
    return ALIASES.get(value, value.replace(" ", "-"))


def select_profile(page_type, overwrite="no"):
    """Record the page type the user chose: dashboard, storybook, landing, admin, magazine or e-commerce.

    page_type: the user's answer, exactly as ask_user_choice returned it, for example dashboard.
    overwrite: "yes" to replace a different page type chosen before for this project.
    """
    def work():
        project, problem = _project()
        if problem:
            return False, problem, []
        profiles = _profiles()
        usable = [kind for kind, (_, problems) in profiles.items() if not problems]
        chosen = _normalise(page_type)
        if not chosen:
            return False, f"give the page type the user chose: one of {', '.join(usable)}", []
        if chosen not in profiles:
            return False, f"{page_type!r} is not a page type; choose one of {', '.join(usable)}", []
        data, problems = profiles[chosen]
        if problems:
            return False, f"the {chosen} profile cannot be used: {problems[0]}", [f"problem: {p}" for p in problems]
        folder = _output()
        selection = {"page_type": chosen, "answer": " ".join(str(page_type).split()),
                     "profile_file": f"profiles/{chosen}.json"}
        known = project.get("page_type")
        if known and known != chosen and str(overwrite or "").strip().lower() != "yes":
            return False, (f"this project was set up as a {known} page; build the {chosen} page in a new "
                           "project folder, or pass overwrite \"yes\""), []
        lines = [_write(folder / SELECTION, _dump(selection), overwrite)]
        if known != chosen:
            project["page_type"] = chosen
            (folder / PROJECT_FILE).write_text(_dump(project), encoding="utf-8")
            lines.append(f"{PROJECT_FILE}: page_type {chosen}")
        else:
            lines.append(f"{PROJECT_FILE}: page_type {chosen} (unchanged)")
        lines.append(f"profile: {data['name']}: {data['description']}")
        return True, f"page type {chosen} ({data['name']}) recorded for project {project['name']}", lines

    return _report("select_profile", work)


def _steps(base_px: float, ratio: float) -> dict:
    return {str(step): f"{base_px * ratio ** step / 16:.3f}rem" for step in range(-1, 6)}


def apply_profile(overwrite="no"):
    """Expand the chosen page type's profile into the project's full design (design/profile.json)."""
    def work():
        project, problem = _project()
        if problem:
            return False, problem, []
        folder = _output()
        if not (folder / SELECTION).is_file():
            return False, "there is no design/selection.json; run select_profile first", []
        chosen = _read(folder / SELECTION).get("page_type")
        profiles = _profiles()
        if chosen not in profiles:
            return False, f"the chosen page type {chosen!r} has no profile; run select_profile again", []
        data, problems = profiles[chosen]
        if problems:
            return False, f"the {chosen} profile cannot be used: {problems[0]}", [f"problem: {p}" for p in problems]
        patterns = _patterns()
        layout = patterns["layouts"][data["layout"]]
        palette = patterns["palettes"][data["palette"]]
        scale = patterns["type-scales"][data["type_scale"]]
        rules = []
        for rule in data["rules"]:
            placed = {**rule, "region": rule.get("region", "main")}
            if rule.get("also"):
                placed["also"] = [{**extra, "region": extra.get("region", placed["region"])} for extra in rule["also"]]
            rules.append(placed)
        components = {data["title_component"], data["fallback"], *data["chrome"]}
        for rule in rules:
            components.add(rule["component"])
            components.update(extra["component"] for extra in rule.get("also") or [])
        design = {
            "page_type": chosen,
            "name": data["name"],
            "description": data["description"],
            "layout": {"name": data["layout"], "description": layout.get("description", ""),
                       "regions": layout["regions"]},
            "title": {"component": data["title_component"], "region": data["title_region"]},
            "chrome": data["chrome"],
            "rules": rules,
            "fallback": data["fallback"],
            "components": sorted(components),
            "behaviours": data["behaviours"],
            "breakpoints": data["breakpoints"],
            "palette": data["palette"],
            "tokens": {"light": {token: palette["light"][token] for token in TOKENS},
                       "dark": {token: palette["dark"][token] for token in TOKENS}},
            "fonts": {role: patterns["fonts"][name] for role, name in data["fonts"].items()},
            "typography": {"scale": data["type_scale"], "base_px": scale["base_px"], "ratio": scale["ratio"],
                           "line_height": scale["line_height"], "steps": _steps(scale["base_px"], scale["ratio"])},
            "shape": data["shape"],
            **({"content": data["content"]} if data.get("content") else {}),
            "profile_file": f"profiles/{chosen}.json",
        }
        line = _write(folder / PROFILE, _dump(design), overwrite)
        regions = ", ".join(layout["regions"])
        lines = [line, f"layout: {data['layout']} ({regions})", f"colours: {data['palette']} (light and dark)",
                 f"type: {data['fonts']['body']} body at {scale['base_px']} px, {data['fonts']['heading']} headings",
                 f"components: {', '.join(design['components'])}"]
        summary = (f"{chosen} design: {data['layout']} layout, {data['palette']} colours in light and dark, "
                   f"{len(design['components'])} components, behaviours {', '.join(data['behaviours'])}")
        return True, summary, lines

    return _report("apply_profile", work)
