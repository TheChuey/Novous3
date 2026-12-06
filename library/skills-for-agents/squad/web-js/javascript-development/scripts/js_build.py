"""JavaScript development: write the page's scripts from the design spec and the library's tested modules.

build_core_js() writes site/js/main.js from assets/dom-manipulation/core.js: the DOM helpers
(window.NovousPage) and the list of behaviours the spec needs, which it starts when the page has loaded.
build_behaviours() writes site/js/behaviours.js: assets/event-handling/<behaviour>.js for each behaviour the spec
needs, and nothing else; and design/behaviours.json, which says what each one does and the hooks it uses.

No agent writes JavaScript. Commands run in the skill's output/ working folder (a copy of the project) and print
"RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first, and never raise. Standard library only.
"""
import json
import os
import re
from pathlib import Path

SPEC = "design/spec.json"
FILES = {"main": "js/main.js", "behaviours": "js/behaviours.js"}
DESCRIBED = "design/behaviours.json"
MARK = "/*BEHAVIOURS*/[]"
NAME = re.compile(r"^[a-z][a-z0-9-]*$")


class Refused(Exception):
    """A script of the project that holds other content, and overwrite was not "yes"."""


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
    """(spec, behaviours, problem)."""
    path = folder / SPEC
    if not path.is_file():
        return None, [], f"there is no {SPEC}; run plan_layout first"
    spec = json.loads(path.read_text(encoding="utf-8"))
    planned = spec.get("files", {}).get("js") or []
    if sorted(planned) != sorted(FILES.values()):
        return None, [], (f"the spec plans the scripts {', '.join(planned) or 'none'}; this skill writes "
                          f"{', '.join(FILES.values())}")
    behaviours = list(dict.fromkeys(spec.get("behaviours") or []))
    odd = [name for name in behaviours if not NAME.match(str(name))]
    if odd:
        return None, [], f"the spec names a behaviour {odd[0]!r} that is not a plain name"
    catalogue = json.loads((_assets() / "event-handling" / "behaviours.json").read_text(encoding="utf-8"))
    unknown = [name for name in behaviours if name not in catalogue or not
               (_assets() / "event-handling" / f"{name}.js").is_file()]
    if unknown:
        return None, [], f"the JavaScript library has no {', '.join(unknown)} behaviour"
    return spec, behaviours, ""


def _store(folder: Path, rel: str, text: str, replace: bool) -> str:
    path = folder / rel
    if path.is_file():
        if path.read_text(encoding="utf-8") == text:
            return "unchanged"
        if not replace:
            raise Refused(f"{rel} already holds other content; use a new project folder, or pass overwrite \"yes\"")
    state = "replaced" if path.is_file() else "written"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return state


def _yes(value) -> bool:
    return str(value or "").strip().lower() == "yes"


def build_core_js(overwrite="no"):
    """Write site/js/main.js: the DOM helpers and the start of each behaviour the spec needs."""
    def work():
        folder = _output()
        spec, behaviours, problem = _spec(folder)
        if problem:
            return False, problem, []
        core = (_assets() / "dom-manipulation" / "core.js").read_text(encoding="utf-8")
        if core.count(MARK) != 1:
            return False, f"the library's core.js must hold {MARK} once", []
        text = core.replace(MARK, json.dumps(behaviours))
        state = _store(folder, f"site/{FILES['main']}", text, _yes(overwrite))
        lines = [f"site/{FILES['main']}: {state}", f"starts: {', '.join(behaviours) or 'no behaviours'}",
                 "helpers: NovousPage.$, $$, on, store, register"]
        summary = (f"core script written for the {spec['page_type']} page; it starts {len(behaviours)} "
                   f"behaviour{'s' if len(behaviours) != 1 else ''}: {', '.join(behaviours) or 'none'}")
        return True, summary, lines

    return _report("build_core_js", work)


def build_behaviours(overwrite="no"):
    """Write site/js/behaviours.js with each behaviour the spec needs, and design/behaviours.json."""
    def work():
        folder = _output()
        spec, behaviours, problem = _spec(folder)
        if problem:
            return False, problem, []
        if not (folder / "site" / FILES["main"]).is_file():
            return False, f"there is no site/{FILES['main']}; run build_core_js first", []
        catalogue = json.loads((_assets() / "event-handling" / "behaviours.json").read_text(encoding="utf-8"))
        parts = [f"/* behaviours.js: the behaviours of the {spec['page_type']} page, each registered with "
                 "NovousPage.register. Written by Novous (javascript-development) from design/spec.json. */", ""]
        for name in behaviours:
            parts.append((_assets() / "event-handling" / f"{name}.js").read_text(encoding="utf-8").rstrip() + "\n")
        text = "\n".join(parts)
        described = {"page_type": spec["page_type"], "file": f"site/{FILES['behaviours']}",
                     "behaviours": [{"name": name, "purpose": catalogue[name]["purpose"], "hooks": catalogue[name]["hooks"]}
                                    for name in behaviours]}
        described_text = json.dumps(described, indent=2) + "\n"
        replace = _yes(overwrite)
        for rel, body in ((f"site/{FILES['behaviours']}", text), (DESCRIBED, described_text)):
            path = folder / rel
            if path.is_file() and path.read_text(encoding="utf-8") != body and not replace:
                raise Refused(f"{rel} already holds other content; use a new project folder, or pass overwrite \"yes\"")
        states = [_store(folder, f"site/{FILES['behaviours']}", text, replace), _store(folder, DESCRIBED, described_text, replace)]
        lines = [f"site/{FILES['behaviours']}: {states[0]}", f"{DESCRIBED}: {states[1]}"]
        lines += [f"{name}: {catalogue[name]['purpose']}" for name in behaviours]
        summary = (f"{len(behaviours)} behaviour{'s' if len(behaviours) != 1 else ''} written to "
                   f"site/{FILES['behaviours']}: {', '.join(behaviours) or 'none'}")
        return True, summary, lines

    return _report("build_behaviours", work)
