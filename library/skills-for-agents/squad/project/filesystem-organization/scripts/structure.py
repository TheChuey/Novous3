"""Filesystem organization: create a webpage project's folders and project.json, and report what really exists.

This skill works in the run's project folder itself (works_in: output-folder): NOVOUS_OUTPUT_DIR is that
folder, which the user chose and confirmed. The folder plan is in the skill's assets/folder-plan.json.
The command never changes, moves or deletes a file that was already in the folder. It prints
"RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first and never raises. Standard library only.
"""
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _plan() -> dict:
    skill = os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1]
    return json.loads((Path(skill) / "assets" / "folder-plan.json").read_text(encoding="utf-8"))


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _name_from_folder(folder: Path) -> str:
    """A project name made from the folder's name: MyWebApp -> my-web-app, "Sales Report" -> sales-report."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", folder.name)
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:40].strip("-")


def _count(folder: Path, skip: set[str]) -> tuple[int, int]:
    """(files, bytes) under the folder, without the folders that are never copied."""
    files = size = 0
    for root, dirs, names in os.walk(folder):
        dirs[:] = [name for name in dirs if name not in skip]
        for name in names:
            files += 1
            try:
                size += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return files, size


def _writable(folder: Path) -> str:
    """Why nothing can be written in the folder, or "" (a temporary folder is made and removed)."""
    try:
        probe = tempfile.mkdtemp(prefix=".novous-write-check-", dir=folder)
        os.rmdir(probe)
        return ""
    except OSError as exc:
        return f"nothing can be written in {folder.as_posix()}: {exc.strerror or exc}"


def create_structure(name=""):
    """Create the project's folders (content, design, site with css, js and images) and project.json.

    name: optional project name, 1-40 lower-case letters, digits and hyphens; leave it empty to make it from
    the folder's name (MyWebApp becomes my-web-app).
    """
    def work():
        folder = _output()
        plan = _plan()
        if not folder.is_dir():
            return False, f"the project folder {folder.as_posix()} does not exist; choose it with choose_project_folder", []
        clean = " ".join(str(name or "").split()).strip("\"'")
        project = clean or _name_from_folder(folder)
        if not NAME_RE.match(project):
            if clean:
                return False, (f"the name must be 1-40 lower-case letters, digits and hyphens, for example "
                               f"my-web-app; got {clean!r}"), []
            return False, (f"the folder name {folder.name!r} gives no usable project name; pass a name such as "
                           "my-web-app"), []
        project_path = folder / plan["project_file"]
        existing = None
        if project_path.exists():
            try:
                existing = json.loads(project_path.read_text(encoding="utf-8"))
            except ValueError:
                return False, f"{plan['project_file']} in this folder is not valid JSON; choose an empty folder", []
            other = str(existing.get("name") or "") if isinstance(existing, dict) else ""
            if other != project:
                return False, (f"this folder already holds the project {other!r}; choose an empty folder for "
                               f"{project!r}"), [f"project file: {project_path.as_posix()}"]
        files, size = _count(folder, set(plan["never_copied"]))
        if files > plan["max_files"] or size > plan["max_bytes"]:
            return False, (f"the folder holds {files} files ({size // (1024 * 1024)} MB); later steps copy the "
                           f"project, so it may hold at most {plan['max_files']} files and "
                           f"{plan['max_bytes'] // (1024 * 1024)} MB; choose an emptier folder"), []
        problem = _writable(folder)
        if problem:
            return False, problem, []
        blocked = [rel for rel in plan["folders"] if (folder / rel).exists() and not (folder / rel).is_dir()]
        if blocked:
            return False, (f"{', '.join(blocked)} {'is a file' if len(blocked) == 1 else 'are files'} in this folder, "
                           "but the project needs a folder of that name; choose another folder"), []
        before = sorted(path.name for path in folder.iterdir())
        lines = []
        for rel in plan["folders"]:
            path = folder / rel
            if path.is_dir():
                lines.append(f"{rel}/: already there")
            else:
                path.mkdir(parents=True)
                lines.append(f"{rel}/: made")
        if existing is None:
            data = {"name": project, "folder": folder.as_posix(),
                    "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "folders": plan["folders"]}
            project_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            lines.append(f"{plan['project_file']}: written (name {project})")
        else:
            lines.append(f"{plan['project_file']}: kept (the project {project} was started here before)")
        missing = [rel for rel in plan["folders"] if not (folder / rel).is_dir()]
        if missing or not project_path.is_file():
            return False, f"after creating, {', '.join(missing) or plan['project_file']} still do not exist", lines
        mine = {plan["project_file"], *(rel.split("/")[0] for rel in plan["folders"])}
        theirs = [item for item in before if item not in mine]
        if theirs:
            shown = ", ".join(theirs[:6]) + (f" and {len(theirs) - 6} more" if len(theirs) > 6 else "")
            lines.append(f"already in the folder and left as they are: {shown}")
        made = [line.split(":")[0] for line in lines if line.endswith(": made")]
        summary = (f"project {project} in {folder.as_posix()}: "
                   + (f"made {', '.join(made)}" if made else "every folder was already there")
                   + f"; {plan['project_file']} {'written' if existing is None else 'kept'}")
        if theirs:
            summary += f"; {len(theirs)} item{'s' if len(theirs) != 1 else ''} already here left as they are"
        free = shutil.disk_usage(folder).free // (1024 * 1024)
        lines.append(f"free space: {free} MB")
        return True, summary, lines

    return _report("create_structure", work)
