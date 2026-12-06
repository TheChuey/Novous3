"""pywebview-install: check that pywebview works in the project's own .venv.

This skill works in the run's project folder itself (works_in: output-folder): NOVOUS_OUTPUT_DIR is that
folder. Installing is the generic install_requirements command's job; this script only checks. Every
command prints "RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first and never raises.
Standard library only; the project's own Python (.venv) is started as a separate process.
"""
import json
import os
import re
import subprocess
from pathlib import Path

VENV = ".venv"
REQUIREMENTS_FILE = "requirements.txt"
WINDOW_TIMEOUT_S = 60

# Run by the project's own Python: the import, the backend and a hidden window, one JSON line per step.
CHECK_CODE = r'''
import json, os, sys
def say(step, ok, detail=""):
    print(json.dumps({"step": step, "ok": ok, "detail": str(detail)[:300]}), flush=True)
    if not ok:
        sys.exit(0)
try:
    import webview
    from importlib import metadata
    say("import", True, metadata.version("pywebview"))
except Exception as exc:
    say("import", False, f"{type(exc).__name__}: {exc}")
if os.name == "nt":
    try:
        import clr  # noqa: F401  pythonnet, which the Windows backend needs
        from webview.platforms import winforms  # noqa: F401
        say("backend", True, "winforms with pythonnet")
    except Exception as exc:
        say("backend", False, f"{type(exc).__name__}: {exc}")
else:
    say("backend", True, "chosen by pywebview when the window starts")
seen = {}
def close(window):
    seen["opened"] = True
    window.destroy()
try:
    window = webview.create_window("Novous pywebview check", html="<p>pywebview check</p>", hidden=True)
    webview.start(close, window)
    say("window", bool(seen.get("opened")), "a hidden window opened and closed" if seen.get("opened")
        else "webview.start returned before the window opened")
except Exception as exc:
    say("window", False, f"{type(exc).__name__}: {exc}")
'''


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


def _clean_env() -> dict:
    """The environment for the project's own Python: none of Novous's import paths or virtual environment."""
    env = dict(os.environ)
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__", "PYTHONSTARTUP"):
        env.pop(key, None)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _venv_python(folder: Path) -> Path:
    return folder / VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _requirement_names(path: Path) -> list[str]:
    if not path.is_file():
        return []
    names = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        text = raw.split(" #", 1)[0].strip()
        if text and not text.startswith(("#", "-")):
            name = re.split(r"[\[<>=!~;@\s]", text, maxsplit=1)[0]
            names.append(re.sub(r"[-_.]+", "-", name).lower())
    return names


def verify_pywebview():
    """Check that requirements.txt lists pywebview, that it imports in .venv with its backend, and that a hidden window opens."""
    def work():
        folder = _output()
        if "pywebview" not in _requirement_names(folder / REQUIREMENTS_FILE):
            return False, (f"{REQUIREMENTS_FILE} does not list pywebview; add it with add_requirements, then run "
                           "install_requirements"), []
        python = _venv_python(folder)
        if not python.is_file():
            return False, f"there is no {VENV} in the project folder; run create_venv first", [f"looked for: {python}"]
        try:
            done = subprocess.run([str(python), "-c", CHECK_CODE], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=WINDOW_TIMEOUT_S, cwd=str(folder), env=_clean_env(),
                                  stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return False, f"the test window did not open and close within {WINDOW_TIMEOUT_S} seconds", []
        steps = {}
        for line in done.stdout.splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and "step" in item:
                steps[item["step"]] = item
        lines = [f"{name}: {'ok' if item['ok'] else 'FAILED'} ({item['detail']})" for name, item in steps.items()]
        errors = [line.rstrip() for line in done.stderr.splitlines() if line.strip()][-4:]
        if "import" in steps and not steps["import"]["ok"]:
            return False, (f"pywebview is not installed in {VENV}: {steps['import']['detail']}; "
                           "run install_requirements"), lines
        for name, what in (("backend", "the webview backend does not import"),
                           ("window", "pywebview could not open a test window")):
            if name in steps and not steps[name]["ok"]:
                return False, f"{what}: {steps[name]['detail']}", lines + errors
        if not all(name in steps for name in ("import", "backend", "window")):
            return False, f"the check stopped early (exit code {done.returncode})", lines + errors
        version = steps["import"]["detail"]
        return True, (f"pywebview {version} imports in {VENV}, its backend loads "
                      f"({steps['backend']['detail']}), and a hidden window opened and closed"), lines

    return _report("verify_pywebview", work)
