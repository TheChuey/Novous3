"""Project setup: start a project in the run's project folder, and check it.

This skill works in the run's project folder itself (works_in: output-folder): NOVOUS_OUTPUT_DIR is that
folder, and the command runs there. Every command prints "RESULT: PASS <command>: ..." or
"RESULT: BLOCKED <command>: ..." first and never raises. Standard library only.
"""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

PROJECT_FILE = "project.json"
REQUIREMENTS_FILE = "requirements.txt"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
# A plain requirement: a name, optional [extras], optional version specifiers (no markers, URLs or options).
REQUIREMENT_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
    r"(?:\[[A-Za-z0-9._-]+(?:\s*,\s*[A-Za-z0-9._-]+)*\])?"
    r"(?:\s*(?:===|==|!=|~=|>=|<=|>|<)\s*[A-Za-z0-9.*+!_-]+"
    r"(?:\s*,\s*(?:===|==|!=|~=|>=|<=|>|<)\s*[A-Za-z0-9.*+!_-]+)*)?$")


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


def _requirement_name(line: str) -> str:
    """The normalised package name of a requirement line (PEP 503): lower case, runs of -_. as one -."""
    name = re.split(r"[\[<>=!~\s]", line.strip(), maxsplit=1)[0]
    return re.sub(r"[-_.]+", "-", name).lower()


def _packages(packages) -> list[str]:
    parts = str(packages or "").replace("\n", ",").split(",")
    found = [" ".join(part.split()).strip("\"'") for part in parts if part.strip()]
    return [] if [item.lower() for item in found] in ([], ["none"]) else found


def _requirement_lines(path: Path) -> list[str]:
    """The requirement lines of a requirements file: no blank lines or comments."""
    if not path.is_file():
        return []
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        text = raw.split(" #", 1)[0].strip()
        if text and not text.startswith("#"):
            lines.append(text)
    return lines


def _merge(path: Path, wanted: list[str]) -> list[str]:
    """Add the wanted requirements to the file, keeping every line already there; the lines report it."""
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
    if added or not path.is_file():
        text = "\n".join([*existing, *added]).strip("\n")
        path.write_text(text + "\n" if text else "", encoding="utf-8")
    return report


def start_project(name, packages):
    """Start the project here: project.json with its name, and requirements.txt with the packages it needs.

    name: the project's short name, 1-40 lower-case letters, digits and hyphens, for example hello-world.
    packages: the Python packages it needs, comma-separated, for example "pywebview, requests"; or "none".
    """
    def work():
        clean = str(name or "").strip()
        if not NAME_RE.match(clean):
            return False, (f"the name must be 1-40 lower-case letters, digits and hyphens, for example "
                           f"hello-world; got {clean!r}"), []
        wanted = _packages(packages)
        bad = [problem for problem in map(_requirement_problem, wanted) if problem]
        if bad:
            return False, bad[0], [f"refused: {problem}" for problem in bad]
        folder = _output()
        project_path = folder / PROJECT_FILE
        if project_path.is_file():
            data = json.loads(project_path.read_text(encoding="utf-8"))
            other = str(data.get("name") or "") if isinstance(data, dict) else ""
            if other != clean:
                return False, (f"this folder already holds the project {other!r}; choose an empty folder "
                               f"for {clean!r}"), [f"project file: {project_path}"]
            lines = [f"project.json: kept (the project {clean} was started here before)"]
        else:
            data = {"name": clean, "folder": folder.as_posix(),
                    "created": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            project_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            lines = [f"project.json: wrote name {clean} and folder {folder.as_posix()}"]
        requirements = folder / REQUIREMENTS_FILE
        if wanted:
            lines += [f"requirements.txt: {line}" for line in _merge(requirements, wanted)]
        listed = _requirement_lines(requirements)
        summary = (f"project {clean} in {folder.as_posix()}; requirements: {', '.join(listed)}" if listed
                   else f"project {clean} in {folder.as_posix()}; no requirements")
        return True, summary, lines

    return _report("start_project", work)


def check_project():
    """Check that project.json names the project and that every requirements.txt line is a plain requirement."""
    def work():
        folder = _output()
        project_path = folder / PROJECT_FILE
        if not project_path.is_file():
            return False, "there is no project.json here; run start_project first", [f"folder: {folder.as_posix()}"]
        data = json.loads(project_path.read_text(encoding="utf-8"))
        name = str(data.get("name") or "") if isinstance(data, dict) else ""
        if not NAME_RE.match(name):
            return False, f"project.json has no valid name (got {name!r})", [f"project file: {project_path}"]
        lines = [f"project.json: name {name}"]
        made_in = str(data.get("folder") or "")
        if made_in and Path(made_in).resolve() != folder:
            lines.append(f"note: project.json was written in {made_in}; the project is now in {folder.as_posix()}")
        requirements = _requirement_lines(folder / REQUIREMENTS_FILE)
        bad = [problem for problem in map(_requirement_problem, requirements) if problem]
        if bad:
            return False, f"requirements.txt has a line that is not allowed: {bad[0]}", [f"refused: {p}" for p in bad]
        lines.append(f"requirements.txt: {', '.join(requirements) if requirements else '(none)'}")
        listed = f"{len(requirements)} requirement{'s' if len(requirements) != 1 else ''}"
        return True, f"project {name} is set up with {listed}", lines

    return _report("check_project", work)
