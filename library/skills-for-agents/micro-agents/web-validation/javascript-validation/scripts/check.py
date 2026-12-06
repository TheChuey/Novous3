"""JavaScript validation: check the page's scripts, and that every behaviour the spec needs works in a browser.

check_js() reads site/js/*.js, site/index.html and design/spec.json, and checks that:
- each script passes `node --check`;
- in a headless browser (scripts/_render.py) the page logs no errors, asks for no missing file, starts every
  behaviour the spec needs, never scrolls sideways, and each behaviour passes the interaction steps of this
  checker's own criteria (assets/criteria/<behaviour>.js);
and saves the previews design/preview-desktop.png and design/preview-mobile.png. It changes no other file.
It prints "RESULT: PASS check_js: ..." or "RESULT: BLOCKED check_js: ..." first, and never raises.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import _render

SPEC = "design/spec.json"
PAGE = "site/index.html"
PREVIEWS = {"desktop": ("design/preview-desktop.png", 1280, 900), "mobile": ("design/preview-mobile.png", 375, 800)}


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _skill() -> Path:
    return Path(os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1])


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _criteria(name: str):
    """(viewport, source) of a behaviour's criteria, or None."""
    path = _skill() / "assets" / "criteria" / f"{name}.js"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    viewport = re.search(r"^//\s*viewport:\s*(\d+)", text, re.M)
    source = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
    return (int(viewport.group(1)) if viewport else 1280), source


def check_js():
    """Check the page's scripts and every behaviour the spec needs, in a headless browser; save the previews."""
    def work():
        folder = _output()
        if not (folder / SPEC).is_file():
            return False, f"there is no {SPEC}; the design was not planned", []
        spec = json.loads((folder / SPEC).read_text(encoding="utf-8"))
        if not (folder / PAGE).is_file():
            return False, f"there is no {PAGE}; the page was not built", []
        scripts = spec["files"]["js"]
        missing = [rel for rel in scripts if not (folder / "site" / rel).is_file()]
        if missing:
            return False, f"site/{missing[0]} is missing; the page's scripts were not written", []
        node = shutil.which("node")
        if not node:
            return False, "Node.js is not installed, so the scripts' syntax cannot be checked", []
        for rel in scripts:
            done = subprocess.run([node, "--check", str(folder / "site" / rel)], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=60)
            if done.returncode != 0:
                first = next((line for line in done.stderr.splitlines() if "Error" in line), done.stderr.strip()[:200])
                return False, f"site/{rel} has a syntax error: {first}", []
        behaviours = list(dict.fromkeys(spec.get("behaviours") or []))
        tasks = []
        for name in behaviours:
            criteria = _criteria(name)
            if criteria is None:
                return False, f"this checker has no criteria for the {name} behaviour", []
            tasks.append({"kind": "behaviour", "name": name, "viewport": criteria[0], "source": criteria[1]})
        tasks.append({"kind": "layout", "widths": [375, 1280], "root_vars": []})
        for rel, width, height in PREVIEWS.values():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            tasks.append({"kind": "screenshot", "width": width, "height": height, "path": str(folder / rel),
                          "max_height": 2400})
        answer = _render.render({"page": str(folder / PAGE), "tasks": tasks})
        if answer.get("problem"):
            return False, f"the page could not be checked in a browser: {answer['problem']}", []
        if answer["page_errors"]:
            return False, f"the page's scripts fail in the browser: {answer['page_errors'][0]}", []
        if answer["failed"]:  # before the console, which only says "Failed to load resource" for these
            return False, f"the page asks for a file that is missing: {answer['failed'][0].rsplit('/', 1)[-1]}", []
        if answer["console"]:
            return False, f"the page logs an error in the browser: {answer['console'][0]}", []
        started = (answer.get("started") or "").split()
        idle = [name for name in behaviours if name not in started]
        if idle:
            return False, f"these behaviours did not start in the browser: {', '.join(idle)}", []
        results = {task["name"]: task for task in answer["tasks"] if task["kind"] == "behaviour"}
        for name in behaviours:
            result = results.get(name) or {}
            if not result.get("ok"):
                return False, f"{name} does not work: {result.get('problem') or 'no answer from its check'}", []
        for view in next(task for task in answer["tasks"] if task["kind"] == "layout")["widths"]:
            if view["overflow"] > 1:
                return False, f"with its scripts running, the page scrolls sideways at {view['width']} px", []
        saved = [rel for rel, _, _ in PREVIEWS.values() if (folder / rel).is_file()]
        checks = sum(int(results[name].get("checks") or 0) for name in behaviours)
        lines = [f"site/{rel}: node --check passed" for rel in scripts]
        lines += [f"{name}: works ({results[name].get('checks', 0)} checks)" for name in behaviours]
        lines += ["browser: no errors, no missing files, no sideways scrolling at 375 and 1280 px"]
        lines += [f"preview: {rel}" for rel in saved]
        summary = (f"all {len(behaviours)} behaviours of the {spec['page_type']} page work in the browser "
                   f"({', '.join(behaviours)}; {checks} checks passed); no console errors or missing files; "
                   f"previews saved to {' and '.join(saved)}")
        return True, summary, lines

    return _report("check_js", work)
