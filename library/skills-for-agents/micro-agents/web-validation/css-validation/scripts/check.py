"""CSS validation: check the page's stylesheets as written, and the page as a browser draws it.

check_css() reads site/css/*.css, site/index.html and design/spec.json, and checks that:
- each stylesheet's braces balance, every var(--name) it uses is defined, and its media queries sit at the
  spec's breakpoints;
- every class the page uses has a rule, components.css styles exactly the components the spec places;
- in a headless browser (scripts/_render.py) the three stylesheets load, the page never scrolls sideways at
  375, 768 or 1280 px, the body font is the spec's body font and the colour tokens are the spec's.
It changes no file. It prints "RESULT: PASS check_css: ..." or "RESULT: BLOCKED check_css: ..." first, and
never raises. Standard library, plus Playwright in the browser's own process.
"""
import html.parser
import json
import os
import re
from pathlib import Path

import _render

SPEC = "design/spec.json"
PAGE = "site/index.html"
WIDTHS = [375, 768, 1280]
COMMENT = re.compile(r"/\*.*?\*/", re.S)
STRING = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'")


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


class _Classes(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.classes: set[str] = set()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "class" and value:
                self.classes.update(value.split())


def _first_family(stack: str) -> str:
    return stack.split(",")[0].strip().strip("\"'").lower()


def _balanced(css: str) -> str:
    """"" when the braces balance, else where they do not."""
    depth = 0
    for number, line in enumerate(STRING.sub("\"\"", css).splitlines(), 1):
        for char in line:
            depth += char == "{"
            depth -= char == "}"
            if depth < 0:
                return f"a closing brace on line {number} has no opening brace"
    return "" if depth == 0 else f"{depth} opening brace{'s are' if depth > 1 else ' is'} never closed"


def check_css():
    """Check the page's three stylesheets and how the page renders at 375, 768 and 1280 px."""
    def work():
        folder = _output()
        if not (folder / SPEC).is_file():
            return False, f"there is no {SPEC}; the design was not planned", []
        spec = json.loads((folder / SPEC).read_text(encoding="utf-8"))
        if not (folder / PAGE).is_file():
            return False, f"there is no {PAGE}; the page was not built", []
        sheets = spec["files"]["css"]
        missing = [rel for rel in sheets if not (folder / "site" / rel).is_file()]
        if missing:
            return False, f"site/{missing[0]} is missing; the page's styles were not written", []
        texts = {rel: COMMENT.sub("", (folder / "site" / rel).read_text(encoding="utf-8")) for rel in sheets}
        for rel, css in texts.items():
            problem = _balanced(css)
            if problem:
                return False, f"site/{rel} is broken: {problem}", []
        every = "\n".join(texts.values())
        defined = set(re.findall(r"(--[\w-]+)\s*:", every))
        used = set(re.findall(r"var\(\s*(--[\w-]+)", every))
        undefined = sorted(used - defined)
        if undefined:
            return False, f"the stylesheets use {', '.join(undefined[:5])}, which no stylesheet defines", []
        points = spec["breakpoints"]
        preludes = " ".join(re.findall(r"@media([^{]*)\{", every))
        widths = {int(width) for width in re.findall(r"(?:min|max)-width:\s*(?:calc\(\s*)?(\d+)px", preludes)}
        odd = sorted(widths - {points["md"], points["lg"]})
        if odd:
            return False, (f"a media query sits at {odd[0]}px, not at the spec's breakpoints ({points['md']}px and "
                           f"{points['lg']}px)"), []
        selectors = " ".join(selector for selector in re.findall(r"([^{}]+)\{", STRING.sub("\"\"", every))
                             if not selector.strip().startswith("@"))   # an at-rule's prelude is not a selector
        styled = set(re.findall(r"\.(-?[_a-zA-Z][\w-]*)", selectors))
        reader = _Classes()
        reader.feed((folder / PAGE).read_text(encoding="utf-8"))
        unstyled = sorted(reader.classes - styled)
        if unstyled:
            return False, (f"the page uses the class{'es' if len(unstyled) > 1 else ''} {', '.join(unstyled[:6])}, "
                           "which no stylesheet styles"), []
        placed = list(dict.fromkeys(placement["component"] for placement in spec["placements"]))
        components = [rel for rel in sheets if rel.endswith("components.css")]
        if components:
            sections = re.findall(r"/\* ---- ([\w-]+) ---- \*/", (folder / "site" / components[0]).read_text(encoding="utf-8"))
            extra = [name for name in sections if name not in placed]
            if extra:
                return False, f"site/{components[0]} styles {', '.join(extra)}, which the page does not use", []
            absent = [name for name in placed if name not in sections]
            if absent:
                return False, f"site/{components[0]} has no styles for {', '.join(absent)}", []
        answer = _render.render({"page": str(folder / PAGE), "tasks": [
            {"kind": "layout", "widths": WIDTHS, "root_vars": ["--np-bg", "--np-text", "--np-primary"]}]})
        if answer.get("problem"):
            return False, f"the page could not be checked in a browser: {answer['problem']}", []
        failed = [url for url in answer["failed"] if url.lower().endswith(".css")]
        if failed:
            return False, f"the browser could not load {failed[0].rsplit('/', 2)[-2:]}", []
        layout = answer["tasks"][0]["widths"]
        light = spec["tokens"]["light"]
        body_name = spec["fonts"]["body"].split(",")[0].strip().strip("\"'")
        body = _first_family(body_name)
        for view in layout:
            loaded = [rel for rel in sheets if any(href.endswith("/" + rel) for href in view["sheets"])]
            if len(loaded) != len(sheets):
                lost = [rel for rel in sheets if rel not in loaded]
                return False, f"the browser did not load site/{lost[0]} at {view['width']} px", []
            if view["overflow"] > 1:
                return False, (f"the page scrolls sideways at {view['width']} px by {view['overflow']} px "
                               f"(too wide: {', '.join(view['widest']) or 'unknown'})"), []
            if _first_family(view["font"]) != body:
                return False, f"the body text is drawn in {view['font'].split(',')[0]}, not the spec's {body_name}", []
            for name, token in (("--np-bg", "bg"), ("--np-text", "text"), ("--np-primary", "primary")):
                if view["vars"].get(name, "").lower() != str(light[token]).lower():
                    return False, (f"the page's {name} is {view['vars'].get(name) or 'not set'}, not the spec's "
                                   f"{light[token]}"), []
        rules = len(re.findall(r"\{", re.sub(r"@media[^{]*\{", "", STRING.sub("\"\"", every))))
        lines = [f"site/{rel}: braces balance" for rel in sheets]
        lines += [f"custom properties: {len(used)} used, all defined",
                  f"media queries: at {', '.join(f'{width}px' for width in sorted(widths)) or 'none'}",
                  f"classes: all {len(reader.classes)} classes of the page have rules",
                  f"components.css: styles exactly the {len(placed)} components the page uses",
                  "rendered: " + ", ".join(f"{view['width']} px no sideways scroll" for view in layout),
                  f"body font: {body}; colours: the spec's light theme"]
        summary = (f"the page's 3 stylesheets are sound ({rules} rules, {len(used)} custom properties all defined) "
                   f"and the page renders without sideways scrolling at {', '.join(str(w) for w in WIDTHS)} px")
        return True, summary, lines

    return _report("check_css", work)
