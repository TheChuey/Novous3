"""Project requirements: install and verify what requirements.txt lists, in the project's own .venv.

This skill works in the run's project folder itself (works_in: output-folder): NOVOUS_OUTPUT_DIR is that
folder. requirements.txt is the project's single list of dependencies: these commands never choose
packages, they install and check what it lists. Every command prints "RESULT: PASS <command>: ..." or
"RESULT: BLOCKED <command>: ..." first and never raises. Standard library only; the project's own Python
(.venv) is started as a separate process.
"""
import json
import os
import re
import subprocess
from pathlib import Path

VENV = ".venv"
REQUIREMENTS_FILE = "requirements.txt"
# A plain requirement: a name, optional [extras], optional version specifiers (no markers, URLs or options).
REQUIREMENT_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
    r"(?:\[[A-Za-z0-9._-]+(?:\s*,\s*[A-Za-z0-9._-]+)*\])?"
    r"(?:\s*(?:===|==|!=|~=|>=|<=|>|<)\s*[A-Za-z0-9.*+!_-]+"
    r"(?:\s*,\s*(?:===|==|!=|~=|>=|<=|>|<)\s*[A-Za-z0-9.*+!_-]+)*)?$")

# Run by the project's own Python: each requirement's installed version and whether its line allows it
# (pip's own copy of the packaging library reads the line; without it only the name is checked).
VERSIONS_CODE = r'''
import json, sys
from importlib import metadata
try:
    from pip._vendor.packaging.requirements import Requirement
except Exception:
    Requirement = None
found = []
for line in json.loads(sys.argv[1]):
    name = line
    spec = None
    if Requirement is not None:
        try:
            req = Requirement(line)
            name, spec = req.name, req.specifier
        except Exception:
            pass
    try:
        version = metadata.version(name)
    except metadata.PackageNotFoundError:
        version = None
    ok = version is not None and (spec is None or not str(spec) or spec.contains(version, prereleases=True))
    found.append({"line": line, "name": name, "version": version, "ok": ok})
print(json.dumps(found))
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
    env.update({"PYTHONIOENCODING": "utf-8", "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1"})
    return env


def _venv_python(folder: Path) -> Path:
    return folder / VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _run(args, timeout: float, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(arg) for arg in args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, cwd=str(cwd), env=_clean_env(), stdin=subprocess.DEVNULL)


def _tail(done: subprocess.CompletedProcess, count: int = 10) -> list[str]:
    lines = [line.rstrip() for line in f"{done.stdout}\n{done.stderr}".splitlines() if line.strip()]
    return lines[-count:]


def _requirement_problem(line: str) -> str:
    """Why a requirement line is not a plain requirement, or ""."""
    text = line.strip()
    if text.startswith("-"):
        return f"{text!r} is an option line; only plain package requirements are allowed"
    if "://" in text or text.lower().startswith(("git+", "hg+", "svn+", "bzr+")):
        return f"{text!r} is a URL; only package names from the package index are allowed"
    if "/" in text or "\\" in text or text.startswith("."):
        return f"{text!r} is a path; only package names from the package index are allowed"
    if "@" in text or ";" in text:
        return f"{text!r} has a direct reference or a marker; write a plain requirement such as pywebview>=5"
    if not REQUIREMENT_RE.match(text):
        return f"{text!r} is not a plain requirement such as pywebview, flask>=3 or requests[socks]==2.32.3"
    return ""


def _unquote(part: str) -> str:
    """One package as given, with its spaces tidied and any quotes that wrap it removed."""
    text = " ".join(part.split())
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'`":
        text = text[1:-1].strip()
    return text


def _requirement_name(line: str) -> str:
    name = re.split(r"[\[<>=!~\s]", line.strip(), maxsplit=1)[0]
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        text = raw.split(" #", 1)[0].strip()
        if text and not text.startswith("#"):
            lines.append(text)
    return lines


def _checked_requirements(folder: Path) -> tuple[list[str], str]:
    """(the requirement lines, why they cannot be used or "")."""
    path = folder / REQUIREMENTS_FILE
    if not path.is_file():
        return [], f"there is no {REQUIREMENTS_FILE} in the project folder; add packages with add_requirements"
    lines = _requirement_lines(path)
    if not lines:
        return [], f"{REQUIREMENTS_FILE} lists no package; add packages with add_requirements"
    bad = [problem for problem in map(_requirement_problem, lines) if problem]
    if bad:
        return lines, f"{REQUIREMENTS_FILE} has a line that is not allowed: {bad[0]}"
    return lines, ""


def _versions(python: Path, lines: list[str], folder: Path) -> list[dict]:
    done = _run([python, "-c", VERSIONS_CODE, json.dumps(lines)], 120, folder)
    if done.returncode != 0:
        raise RuntimeError("the project's Python could not list its packages: " + " | ".join(_tail(done, 3)))
    return json.loads(done.stdout.strip().splitlines()[-1])


def add_requirements(packages):
    """Add comma-separated packages to requirements.txt, keeping every line already there and adding none twice.

    packages: plain requirements, comma-separated, for example "pywebview, requests>=2".
    """
    def work():
        wanted = [_unquote(part) for part in str(packages or "").replace("\n", ",").split(",") if part.strip()]
        if not wanted:
            return False, 'give the packages to add, for example "pywebview, requests"', []
        bad = [problem for problem in map(_requirement_problem, wanted) if problem]
        if bad:
            return False, bad[0], [f"refused: {problem}" for problem in bad]
        path = _output() / REQUIREMENTS_FILE
        existing = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        listed = {_requirement_name(line): line for line in _requirement_lines(path)}
        report, added = [], []
        for item in wanted:
            name = _requirement_name(item)
            if name in listed:
                report.append(f"already listed: {listed[name]}")
                continue
            listed[name] = item
            added.append(item)
            report.append(f"added: {item}")
        if added:
            text = "\n".join([*existing, *added]).strip("\n")
            path.write_text(text + "\n", encoding="utf-8")
        lines = _requirement_lines(path)
        return True, (f"{len(added)} added; {REQUIREMENTS_FILE} lists {', '.join(lines)}" if lines
                      else f"{REQUIREMENTS_FILE} lists nothing"), report

    return _report("add_requirements", work)


def install_requirements():
    """Install every package requirements.txt lists into the project's own .venv with pip."""
    def work():
        folder = _output()
        lines, problem = _checked_requirements(folder)
        if problem:
            return False, problem, []
        python = _venv_python(folder)
        if not python.is_file():
            return False, f"there is no {VENV} in the project folder; run create_venv first", [f"looked for: {python}"]
        report = []
        upgrade = _run([python, "-m", "pip", "install", "--upgrade", "pip"], 120, folder)
        report.append("pip upgrade: " + ("done" if upgrade.returncode == 0 else
                                         f"failed (exit {upgrade.returncode}): {' | '.join(_tail(upgrade, 2))}"))
        done = _run([python, "-m", "pip", "install", "-r", REQUIREMENTS_FILE], 280, folder)
        if done.returncode != 0:
            said = _tail(done, 12)
            reason = next((line for line in reversed(said) if line.startswith("ERROR:")), "")
            return False, (f"pip install -r {REQUIREMENTS_FILE} failed with exit code {done.returncode}"
                           + (f": {reason[len('ERROR:'):].strip()}" if reason else "")), report + ["pip said:"] + said
        found = _versions(python, lines, folder)
        missing = [item["line"] for item in found if not item["ok"]]
        report += [f"{item['line']}: {item['version'] or 'NOT installed'}" for item in found]
        if missing:
            return False, f"pip finished, but these are not installed as listed: {', '.join(missing)}", report
        shown = ", ".join(f"{item['name']} {item['version']}" for item in found)
        return True, f"installed {len(found)} requirement{'s' if len(found) != 1 else ''}: {shown}", report

    return _report("install_requirements", work)


def verify_requirements():
    """Check with the project's own Python that every requirement is installed as listed, then run pip check."""
    def work():
        folder = _output()
        lines, problem = _checked_requirements(folder)
        if problem:
            return False, problem, []
        python = _venv_python(folder)
        if not python.is_file():
            return False, f"there is no {VENV} in the project folder; run create_venv first", [f"looked for: {python}"]
        found = _versions(python, lines, folder)
        report = [f"{item['line']}: {item['version'] or 'NOT installed'}"
                  + ("" if item["ok"] or not item["version"] else " (not a version this line allows)") for item in found]
        missing = [item["line"] for item in found if not item["ok"]]
        if missing:
            return False, f"not installed as listed: {', '.join(missing)}; run install_requirements", report
        check = _run([python, "-m", "pip", "check"], 120, folder)
        report += [f"pip check: {line}" for line in _tail(check, 6)]
        if check.returncode != 0:
            return False, "pip check found broken dependencies", report
        shown = ", ".join(f"{item['name']} {item['version']}" for item in found)
        return True, f"all {len(found)} requirement{'s' if len(found) != 1 else ''} installed ({shown}); pip check found no problem", report

    return _report("verify_requirements", work)
