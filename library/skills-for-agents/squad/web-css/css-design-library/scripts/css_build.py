"""CSS design library: write the page's stylesheets from the design spec and the library's tested CSS.

build_base_css() writes site/css/base.css (the spec's tokens as custom properties for the light and dark themes,
then assets/css-theme-examples/base.css: spacing, the reset, the elements and the shared patterns) and
site/css/layout.css (assets/responsive-layouts/_frame.css and <layout>.css, with the spec's breakpoints).
build_component_css() writes site/css/components.css: assets/components/<component>.css for each component the
spec places, and nothing for the others.

No agent writes CSS. Commands run in the skill's output/ working folder (a copy of the project) and print
"RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first, and never raise. Standard library only.
"""
import json
import os
import re
from pathlib import Path

SPEC = "design/spec.json"
FILES = {"base": "css/base.css", "layout": "css/layout.css", "components": "css/components.css"}
SAFE_VALUE = re.compile(r"^[#\w\s.,%()/'\"+-]+$")   # a token value: no ; { } < > or backslash
STEP = re.compile(r"^-?\d+(\.\d+)?rem$")


class Refused(Exception):
    """A stylesheet of the project that holds other content, and overwrite was not "yes"."""


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _assets() -> Path:
    skill = os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1]
    return Path(skill) / "assets"


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Refused as exc:
        ok, summary, lines = False, str(exc), []
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _spec(folder: Path):
    """(spec, problem); the spec's file plan must name the three stylesheets this skill writes."""
    path = folder / SPEC
    if not path.is_file():
        return None, f"there is no {SPEC}; run plan_layout first"
    spec = json.loads(path.read_text(encoding="utf-8"))
    planned = spec.get("files", {}).get("css") or []
    if sorted(planned) != sorted(FILES.values()):
        return None, (f"the spec plans the stylesheets {', '.join(planned) or 'none'}; this skill writes "
                      f"{', '.join(FILES.values())}")
    return spec, ""


def _breakpoints(spec: dict) -> dict:
    points = spec.get("breakpoints") or {}
    if not all(isinstance(points.get(name), int) and 320 <= points[name] <= 2400 for name in ("md", "lg")):
        raise ValueError("the spec's breakpoints md and lg must be widths between 320 and 2400 px")
    if points["md"] >= points["lg"]:
        raise ValueError(f"the spec's breakpoints are out of order: md {points['md']} px is not below lg {points['lg']} px")
    return points


def _fill(css: str, points: dict) -> str:
    css = css.replace("{{md}}", f"{points['md']}px").replace("{{lg}}", f"{points['lg']}px")
    left = re.search(r"\{\{[^}]*\}\}", css)
    if left:
        raise ValueError(f"the library's CSS has an unknown placeholder {left.group(0)}")
    return css


def _store(folder: Path, rel: str, text: str, replace: bool) -> str:
    path = folder / "site" / rel
    if path.is_file():
        old = path.read_text(encoding="utf-8")
        if old == text:
            return "unchanged"
        if not replace:
            raise Refused(f"site/{rel} already holds other styles; use a new project folder, or pass overwrite \"yes\"")
    state = "replaced" if path.is_file() else "written"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return state


def _token_block(spec: dict) -> tuple[str, list[str]]:
    """The custom properties for the light and dark themes, and the problems with the spec's tokens."""
    names = json.loads((_assets() / "css-theme-examples" / "tokens.json").read_text(encoding="utf-8"))
    problems = []
    themes = spec.get("tokens") or {}
    for theme in ("light", "dark"):
        missing = [name for name in names["colours"] if name not in (themes.get(theme) or {})]
        if missing:
            problems.append(f"the spec's {theme} theme has no {', '.join(missing)} token")
    fonts = spec.get("fonts") or {}
    problems += [f"the spec names no {name} font" for name in names["fonts"] if not fonts.get(name)]
    typography = spec.get("typography") or {}
    steps = typography.get("steps") or {}
    problems += [f"the spec's type scale has no step {step}" for step in names["steps"]
                 if not STEP.match(str(steps.get(step, "")))]
    values = [str(value) for theme in themes.values() for value in theme.values()] + [str(v) for v in fonts.values()]
    values += [str((spec.get("shape") or {}).get("radius", "")), str(typography.get("line_height", ""))]
    problems += [f"the token value {value!r} is not safe to write into CSS" for value in values
                 if value and not SAFE_VALUE.match(value)]
    if problems:
        return "", problems

    def colours(theme: str, indent: str) -> list[str]:
        return [f"{indent}--np-{name}: {themes[theme][name]};" for name in names["colours"]]

    lines = [f"/* {spec['name']} design: tokens from design/spec.json. The light theme comes first; the dark theme is",
             "   used when the reader's system prefers it, or when they choose it with the theme switch. */",
             ":root {", "  color-scheme: light;"]
    lines += colours("light", "  ")
    lines += [f"  --np-font-{name}: {fonts[name]};" for name in names["fonts"]]
    lines += [f"  --np-step-{step}: {steps[step]};" for step in names["steps"]]
    lines += [f"  --np-leading: {typography['line_height']};", f"  --np-radius: {spec['shape']['radius']};", "}",
              "@media (prefers-color-scheme: dark) {", "  :root:not([data-theme=\"light\"]) {", "    color-scheme: dark;"]
    lines += colours("dark", "    ")
    lines += ["  }", "}", ":root[data-theme=\"dark\"] {", "  color-scheme: dark;"]
    lines += colours("dark", "  ")
    lines += ["}", ""]
    return "\n".join(lines), []


def _yes(value) -> bool:
    return str(value or "").strip().lower() == "yes"


def build_base_css(overwrite="no"):
    """Write site/css/base.css (tokens, reset, elements, shared patterns) and site/css/layout.css (the layout)."""
    def work():
        folder = _output()
        spec, problem = _spec(folder)
        if problem:
            return False, problem, []
        points = _breakpoints(spec)
        tokens, problems = _token_block(spec)
        if problems:
            return False, problems[0], [f"problem: {item}" for item in problems]
        layout = spec["layout"]["name"]
        library = _assets() / "responsive-layouts"
        if not (library / f"{layout}.css").is_file():
            return False, f"the CSS library has no responsive layout for the {layout} layout", []
        base = tokens + "\n" + _fill((_assets() / "css-theme-examples" / "base.css").read_text(encoding="utf-8"), points)
        layout_css = (f"/* The {layout} layout: {spec['layout']['description']}. Breakpoints: md {points['md']}px, "
                      f"lg {points['lg']}px. */\n\n"
                      + _fill((library / "_frame.css").read_text(encoding="utf-8"), points) + "\n"
                      + _fill((library / f"{layout}.css").read_text(encoding="utf-8"), points))
        replace = _yes(overwrite)
        for rel, text in ((FILES["base"], base), (FILES["layout"], layout_css)):
            path = folder / "site" / rel
            if path.is_file() and path.read_text(encoding="utf-8") != text and not replace:
                raise Refused(f"site/{rel} already holds other styles; use a new project folder, or pass overwrite \"yes\"")
        states = [_store(folder, FILES["base"], base, replace), _store(folder, FILES["layout"], layout_css, replace)]
        light = spec["tokens"]["light"]
        lines = [f"site/{FILES['base']}: {states[0]}", f"site/{FILES['layout']}: {states[1]}",
                 f"tokens: light and dark themes ({len(light)} colours each), fonts, a type scale of 7 steps, "
                 f"radius {spec['shape']['radius']}",
                 f"breakpoints: md {points['md']}px, lg {points['lg']}px"]
        summary = (f"base and {layout} layout styles written for the {spec['page_type']} page: light and dark themes, "
                   f"body font {spec['fonts']['body'].split(',')[0]}, breakpoints {points['md']}px and {points['lg']}px")
        return True, summary, lines

    return _report("build_base_css", work)


def build_component_css(overwrite="no"):
    """Write site/css/components.css with the styles of every component the spec places, and no others."""
    def work():
        folder = _output()
        spec, problem = _spec(folder)
        if problem:
            return False, problem, []
        points = _breakpoints(spec)
        used = list(dict.fromkeys(placement["component"] for placement in spec["placements"]))
        library = _assets() / "components"
        missing = [name for name in used if not (library / f"{name}.css").is_file()]
        if missing:
            return False, f"the CSS library has no styles for {', '.join(missing)}", []
        parts = [f"/* Component styles for the {spec['page_type']} page: {', '.join(used)}. */", ""]
        for name in used:
            parts += [f"/* ---- {name} ---- */", _fill((library / f"{name}.css").read_text(encoding="utf-8"), points)]
        text = "\n".join(parts)
        if not (folder / "site" / FILES["base"]).is_file():
            return False, f"there is no site/{FILES['base']}; run build_base_css first", []
        state = _store(folder, FILES["components"], text, _yes(overwrite))
        rules = len(re.findall(r"\{", re.sub(r"/\*.*?\*/", "", text, flags=re.S)))
        lines = [f"site/{FILES['components']}: {state}", f"components: {', '.join(used)}"]
        summary = f"styles for {len(used)} components written to site/{FILES['components']} ({rules} rules)"
        return True, summary, lines

    return _report("build_component_css", work)
