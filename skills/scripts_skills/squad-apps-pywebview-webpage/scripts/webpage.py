"""pywebview web page: build a page and its pywebview launcher from the skill's example, and check it.

This skill works in the run's project folder itself (works_in: output-folder): NOVOUS_OUTPUT_DIR is that
folder. The example is in the skill's assets/example/ (NOVOUS_SKILL_DIR). The agent gives only the text;
this script writes every file. Every command prints "RESULT: PASS <command>: ..." or
"RESULT: BLOCKED <command>: ..." first and never raises. Standard library only; the project's own Python
(.venv) is started as a separate process for the check.
"""
import html
import json
import os
import re
import subprocess
from pathlib import Path

VENV = ".venv"
PROJECT_FILE = "project.json"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
MAX_TEXT = 200
CHECK_TIMEOUT_S = 60
FILES = ("index.html", "app.py", "README.md")

# Run by the project's own Python: import app.py (its main() does not run), open the page it opens in a
# hidden window, and read the text the page shows.
CHECK_CODE = r'''
import importlib.util, json, sys
from pathlib import Path
found = {}
try:
    spec = importlib.util.spec_from_file_location("novous_checked_app", sys.argv[1])
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    page = Path(getattr(app, "PAGE", None) or Path(sys.argv[1]).with_name("index.html"))
    found["page"] = page.name
    import webview
except Exception as exc:
    print(json.dumps({"error": f"app.py does not import: {type(exc).__name__}: {exc}"}))
    sys.exit(0)
def read(window):
    try:
        found["text"] = window.evaluate_js("document.body ? document.body.innerText : ''")
        found["title"] = window.evaluate_js("document.title")
    except Exception as exc:
        found["error"] = f"the page could not be read: {type(exc).__name__}: {exc}"
    finally:
        window.destroy()
try:
    window = webview.create_window("Novous page check", page.resolve().as_uri(), hidden=True)
    webview.start(read, window)
except Exception as exc:
    found["error"] = f"pywebview could not open the page: {type(exc).__name__}: {exc}"
print(json.dumps(found))
'''


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _example() -> Path:
    skill = os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1]
    return Path(skill) / "assets" / "example"


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _clean_env() -> dict:
    """The environment for the project's own Python: none of Novous's import paths or virtual environment."""
    env = dict(os.environ)
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__", "PYTHONSTARTUP"):
        env.pop(key, None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # importing app.py for the check leaves no __pycache__ behind
    return env


def _venv_python(folder: Path) -> Path:
    return folder / VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _one_line(text) -> str:
    """The text on one line with its spaces tidied, and any quotes that wrap it removed."""
    value = " ".join(str(text or "").split())
    if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'`":
        value = value[1:-1].strip()
    return value


def _project(folder: Path) -> tuple[dict, str]:
    """(project.json's data, why it cannot be used or "")."""
    path = folder / PROJECT_FILE
    if not path.is_file():
        return {}, f"there is no {PROJECT_FILE} in the project folder; run start_project first"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return {}, f"{PROJECT_FILE} is not valid JSON: {exc}"
    if not isinstance(data, dict) or not NAME_RE.match(str(data.get("name") or "")):
        return {}, f"{PROJECT_FILE} has no valid project name; run start_project first"
    return data, ""


def build_webpage(text, overwrite="no"):
    """Build index.html, app.py and README.md from the skill's example, so the page shows the given text.

    text: the exact words the page must show, for example "Hello World" (1 to 200 characters, one line).
    overwrite: "yes" to replace files that already hold other content.
    """
    def work():
        folder = _output()
        data, problem = _project(folder)
        if problem:
            return False, problem, [f"folder: {folder.as_posix()}"]
        value = _one_line(text)
        if not value:
            return False, 'give the text the page must show, for example "Hello World"', []
        if len(value) > MAX_TEXT:
            return False, (f"the text has {len(value)} characters; the page text may have at most {MAX_TEXT}. "
                           "Give only the words the page must show"), []
        name = data["name"]
        shown = html.escape(value)
        values = {"index.html": {"{{title}}": shown, "{{text}}": shown},
                  "app.py": {"{{name}}": name},
                  "README.md": {"{{name}}": name, "{{text}}": value}}
        example = _example()
        made = {}
        for file in FILES:
            content = (example / file).read_text(encoding="utf-8")
            for key, replacement in values[file].items():
                content = content.replace(key, replacement)
            made[file] = content
        replace = str(overwrite or "").strip().lower() == "yes"
        other = [file for file in FILES if (folder / file).is_file()
                 and (folder / file).read_text(encoding="utf-8") != made[file]]
        if other and not replace:
            return False, (f"{', '.join(other)} already hold{'s' if len(other) == 1 else ''} other content; pass "
                           "overwrite \"yes\" to replace it"), [f"folder: {folder.as_posix()}"]
        lines = []
        for file in FILES:
            path = folder / file
            if path.is_file() and path.read_text(encoding="utf-8") == made[file]:
                lines.append(f"{file}: unchanged")
                continue
            lines.append(f"{file}: {'replaced' if path.is_file() else 'written'}")
            path.write_text(made[file], encoding="utf-8")
        data["page_text"] = value
        (folder / PROJECT_FILE).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        lines.append(f"{PROJECT_FILE}: page_text {value!r}")
        lines.append(f'index.html heading: <h1 id="page-text">{shown}</h1>')
        return True, (f"built index.html, app.py and README.md for project {name}; the page says {value!r}"), lines

    return _report("build_webpage", work)


def check_webpage():
    """Open the page app.py opens in a hidden pywebview window and check it shows the text project.json records."""
    def work():
        folder = _output()
        data, problem = _project(folder)
        if problem:
            return False, problem, []
        expected = _one_line(data.get("page_text"))
        if not expected:
            return False, f"{PROJECT_FILE} records no page_text; run build_webpage first", []
        missing = [file for file in ("index.html", "app.py") if not (folder / file).is_file()]
        if missing:
            return False, f"{' and '.join(missing)} {'is' if len(missing) == 1 else 'are'} missing; run build_webpage", []
        app = folder / "app.py"
        try:
            compile(app.read_text(encoding="utf-8"), str(app), "exec")
        except SyntaxError as exc:
            return False, f"app.py does not compile: {exc}", []
        python = _venv_python(folder)
        if not python.is_file():
            return False, f"there is no {VENV} in the project folder; run create_venv first", [f"looked for: {python}"]
        try:
            done = subprocess.run([str(python), "-c", CHECK_CODE, str(app)], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=CHECK_TIMEOUT_S, cwd=str(folder),
                                  env=_clean_env(), stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return False, f"the page did not open and close within {CHECK_TIMEOUT_S} seconds", []
        found = {}
        for line in reversed(done.stdout.splitlines()):
            try:
                found = json.loads(line)
                break
            except ValueError:
                continue
        errors = [line.rstrip() for line in done.stderr.splitlines() if line.strip()][-4:]
        if not isinstance(found, dict) or not found:
            return False, f"the check printed nothing it could read (exit code {done.returncode})", errors
        if found.get("error"):
            return False, str(found["error"])[:300], errors
        seen = _one_line(found.get("text"))
        lines = [f"page: {found.get('page', 'index.html')}", f"title: {found.get('title')!r}",
                 f"the page shows: {seen!r}"]
        if expected not in seen:
            return False, f"the page shows {seen!r}, but {PROJECT_FILE} says it must show {expected!r}", lines
        return True, f"the page shows {seen!r} in a pywebview window, opened from app.py", lines

    return _report("check_webpage", work)
