"""Run a skill command: its working folders, the code that calls it, and the status Python reads.

A call works in the skill's own folders. Before it, input/ gets a copy of the run's assets (the path the
user typed) and output/ a copy of the run's work (the output folder the user picked); the command runs in
output/; afterwards, every file it added or changed there is copied back to the run's output folder. A skill
with works_in: output-folder runs in the run's output folder itself instead, with nothing copied (run_in_place),
for work that cannot be copied, such as a virtual environment. The host executes the code (Novous uses
CodeBuilder, a separate process) and gives back what came out.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .contract import BLOCKED, ERROR, PASS, RESULT_RE, WORK_FOLDERS, Folders, Skill, SkillCall, SkillResult

# Runs one call in its own process. The JSON payload is embedded as a string literal, so a folder with
# backslashes, spaces, quotes or non-ASCII letters reaches the command exactly as the host chose it.
HARNESS = '''import json, os, runpy, sys
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")
_call = json.loads({payload!r})
os.makedirs(_call["output"], exist_ok=True)
os.chdir(_call["output"])
os.environ["NOVOUS_OUTPUT_DIR"] = _call["output"]
os.environ["NOVOUS_INPUT_DIR"] = _call["input"]
os.environ["NOVOUS_SKILL_DIR"] = _call["skill"]
sys.path.insert(0, os.path.dirname(_call["script"]))
_names = runpy.run_path(_call["script"], run_name="novous_skill")
_names[_call["command"]](**_call["args"])
'''

# What is never copied into or out of the working folders.
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "env", "node_modules", ".ruff_cache", ".pytest_cache",
             ".mypy_cache"}
KEEP_FILES = {".gitkeep"}
MAX_STAGE_FILES = 2000
MAX_STAGE_BYTES = 200 * 1024 * 1024

Execute = Callable[[str, float], tuple[str, str, int | None, bool, float | None]]


class StageError(ValueError):
    """The run's folders cannot be copied into the skill's working folders (too big, or unsafe)."""


def build_call(call: SkillCall, folders: Folders) -> str:
    """The Python code that runs one checked call in the given folders (normally the skill's working ones)."""
    payload = json.dumps({
        "script": call.script_file, "command": call.command.name, "args": call.args,
        "output": str(folders.output), "input": str(folders.assets or ""), "skill": str(folders.skill or call.skill.folder),
    }, ensure_ascii=False)
    return HARNESS.format(payload=payload)


def first_line(text: str) -> str:
    return next((line.strip().lstrip("﻿") for line in str(text or "").splitlines() if line.strip()), "")


def read_result(stdout: str, stderr: str = "", exit_code: int | None = 0, timed_out: bool = False,
                seconds: float | None = None, call: SkillCall | None = None) -> SkillResult:
    """The status, decided by Python:
    PASS     the first line is "RESULT: PASS ...", the exit code is 0 and it did not time out;
    BLOCKED  the first line is "RESULT: BLOCKED ...";
    ERROR    anything else (no RESULT line first, a crash after PASS, a timeout)."""
    line = first_line(stdout)
    match = RESULT_RE.match(line)
    result = SkillResult(ERROR, line if match else "", str(stdout or ""), str(stderr or ""), exit_code, timed_out,
                         seconds)
    if call is not None:
        result.skill, result.command = call.skill.id, call.command.name
        result.script = call.skill.script_path(call.command.script)
    if timed_out:
        result.problem = "The command did not finish in time" + (f" ({call.skill.timeout_s} s)." if call else ".")
    elif not match:
        crashed = first_line(_last_lines(stderr))
        result.problem = ("The command printed no RESULT line first"
                          + (f"; it stopped with: {crashed}" if crashed else "")
                          + ". A skill command must print RESULT: PASS or RESULT: BLOCKED as its first line.")
    elif match.group(1) == BLOCKED:
        result.status = BLOCKED
    elif exit_code not in (0, None):
        result.problem = f"The command printed RESULT: PASS but then exited with code {exit_code}."
    else:
        result.status = PASS
    return result


def _last_lines(text: str, count: int = 1) -> str:
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    return "\n".join(lines[-count:])


# --- The working folders: input/ and output/ inside the skill ------------------------------------------

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def skill_lock(skill: Skill) -> threading.Lock:
    """One call at a time per skill, since a call fills and empties its working folders."""
    with _locks_guard:
        return _locks.setdefault(str(Path(skill.folder).resolve()).lower(), threading.Lock())


def working_folders(skill: Skill) -> Folders:
    folder = Path(skill.folder)
    return Folders(output=str(folder / "output"), assets=str(folder / "input"),
                   skill=skill.resource_folder or str(folder))


def _walk_error(exc: OSError) -> None:
    raise exc


def _check_working_folders(skill: Skill) -> None:
    """Detect inaccessible existing working directories before clearing either one."""
    for name in WORK_FOLDERS:
        folder = Path(skill.folder) / name
        try:
            folder.lstat()
        except FileNotFoundError:
            continue
        for _root, _dirs, _names in os.walk(folder, onerror=_walk_error):
            pass


def _files(folder: Path) -> list[Path]:
    """Every file under a folder, without tool folders, links or .gitkeep."""
    found = []
    for root, dirs, names in os.walk(folder, onerror=_walk_error):
        dirs[:] = [name for name in dirs if name not in SKIP_DIRS and not (Path(root) / name).is_symlink()]
        for name in names:
            path = Path(root) / name
            if name not in KEEP_FILES and stat.S_ISREG(path.lstat().st_mode):
                found.append(path)
    return sorted(found)


def _clear(folder: Path) -> None:
    """Empty a working folder completely, so the command sees only run data (_keep puts .gitkeep back)."""
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def _keep(skill: Skill) -> None:
    """Put back the .gitkeep that keeps an empty working folder in git (the last call's files stay, for
    people to look at, until the next call empties the folder)."""
    for name in WORK_FOLDERS:
        folder = Path(skill.folder) / name
        if folder.is_dir():
            for keep in KEEP_FILES:
                (folder / keep).touch(exist_ok=True)


def _check_source(source: Path, skill: Skill, label: str) -> list[Path]:
    """The files to copy from a run folder, refused when the folder holds the skill itself or is too big."""
    source, home = source.resolve(), Path(skill.folder).resolve()
    if source == home or home.is_relative_to(source) or source.is_relative_to(home):
        raise StageError(f"The {label} {source} contains this skill's own folder (or is inside it); choose a "
                         "folder of its own for the run.")
    files = _files(source)
    size = sum(path.stat().st_size for path in files)
    if len(files) > MAX_STAGE_FILES or size > MAX_STAGE_BYTES:
        raise StageError(f"The {label} {source} is too big to copy for a skill ({len(files)} files, {size // 1_000_000} MB; "
                         f"at most {MAX_STAGE_FILES} files and {MAX_STAGE_BYTES // 1_000_000} MB). Choose a project folder.")
    return files


def stage(skill: Skill, run: Folders, work: Folders | None = None) -> Folders:
    """Fill the skill's working folders from the run's: input/ <- assets, output/ <- the run's work so far.
    The folders the command gets; their assets is "" when the run has no assets, so a command can tell
    "no assets were given" from an empty assets folder."""
    work = work or working_folders(skill)
    copies = []
    for target, source, label in ((work.assets, run.assets, "assets folder"), (work.output, run.output, "output folder")):
        files = []
        if source:
            path = Path(source)
            try:
                mode = path.stat().st_mode
            except FileNotFoundError as exc:
                raise StageError(f"The {label} {source} no longer exists.") from exc
            if not stat.S_ISDIR(mode):
                raise StageError(f"The {label} {source} is not a directory.")
            files = _check_source(path, skill, label)
        copies.append((Path(target), Path(source) if source else None, files))
    for target, source, files in copies:
        _clear(target)
        for path in files:
            dest = target / path.relative_to(source)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
    return Folders(work.output, work.assets if run.assets else "", work.skill)


def collect(skill: Skill, run: Folders, work: Folders | None = None) -> list[str]:
    """Copy what the command added or changed in output/ back to the run's output folder; nothing is ever
    deleted there. Returns the paths copied, relative to the output folder."""
    work, target = Path((work or working_folders(skill)).output), Path(run.output)
    saved = []
    for path in _files(work):
        rel = path.relative_to(work)
        dest = target / rel
        if dest.is_file() and dest.stat().st_size == path.stat().st_size and dest.read_bytes() == path.read_bytes():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        saved.append(rel.as_posix())
    return saved


# --- Skills that work in the run's output folder itself (works_in: output-folder) -------------------------

def folder_lock(folder: Path) -> threading.Lock:
    """One in-place call at a time per run folder."""
    with _locks_guard:
        return _locks.setdefault(f"folder:{str(Path(folder).resolve()).lower()}", threading.Lock())


def _check_place(folder: Path, skill: Skill) -> None:
    """A run folder an in-place command may work in: a full path, never the skills library or inside it."""
    if not folder.is_absolute():
        raise StageError(f"The output folder {folder} is not a full path.")
    folder = folder.resolve()
    home = Path(skill.folder).resolve()
    library = home.parents[1] if skill.resource_folder else home.parents[2]
    if folder == library or folder.is_relative_to(library) or library.is_relative_to(folder):
        raise StageError(f"The output folder {folder} holds the skills library (or is inside it); choose a folder "
                         "of its own for the run.")


def snapshot(folder: Path) -> tuple[dict[str, tuple[int, int]], set[str]]:
    """({file: (size, modified)}, {skipped folder}) under a folder: the tool folders (SKIP_DIRS, such as .venv)
    are not walked, only noted, so a big environment costs nothing."""
    files: dict[str, tuple[int, int]] = {}
    skipped: set[str] = set()
    for top, dirs, names in os.walk(folder):
        rel_top = Path(top).relative_to(folder)
        for name in list(dirs):
            if name in SKIP_DIRS or Path(top, name).is_symlink():
                dirs.remove(name)
                if name in SKIP_DIRS:
                    skipped.add((rel_top / name).as_posix())
        for name in names:
            path = Path(top, name)
            if name in KEEP_FILES or path.is_symlink():
                continue
            try:
                info = path.stat()
            except OSError:
                continue
            files[(rel_top / name).as_posix()] = (info.st_size, info.st_mtime_ns)
    return files, skipped


def changed(folder: Path, before: tuple[dict[str, tuple[int, int]], set[str]]) -> list[str]:
    """What a command added or changed in the folder: files, then each new tool folder as "<path>/"."""
    files, skipped = snapshot(folder)
    old_files, old_skipped = before
    found = [rel for rel, info in sorted(files.items()) if old_files.get(rel) != info]
    return found + [f"{rel}/" for rel in sorted(skipped - old_skipped)]


def run_in_place(call: SkillCall, run: Folders, execute: Execute) -> SkillResult:
    """One call of a works_in: output-folder skill: the command runs in the run's output folder itself
    (NOVOUS_OUTPUT_DIR is that folder, NOVOUS_INPUT_DIR the run's assets folder, read only); nothing is
    copied, and saved lists what it added or changed there."""
    folder = Path(run.output)
    try:
        _check_place(folder, call.skill)
        folder.mkdir(parents=True, exist_ok=True)
    except (StageError, OSError) as exc:
        result = read_result("", "", None, False, None, call)
        result.problem = f"{exc} The command did not run."
        return result
    with folder_lock(folder):
        before = snapshot(folder)
        work = Folders(str(folder.resolve()), str(run.assets or ""), call.skill.resource_folder or call.skill.folder)
        stdout, stderr, code, timed_out, seconds = execute(build_call(call, work), float(call.skill.timeout_s))
        result = read_result(stdout, stderr, code, timed_out, seconds, call)
        try:
            result.saved = changed(folder, before)
        except OSError:
            result.saved = []
        return result


def _run_staged(call: SkillCall, run: Folders, execute: Execute, work: Folders | None = None) -> SkillResult:
    try:
        Path(run.output).mkdir(parents=True, exist_ok=True)
        work = stage(call.skill, run, work)
    except (StageError, OSError) as exc:
        result = read_result("", "", None, False, None, call)
        result.problem = f"{exc} The command did not run."
        return result
    stdout, stderr, code, timed_out, seconds = execute(build_call(call, work), float(call.skill.timeout_s))
    result = read_result(stdout, stderr, code, timed_out, seconds, call)
    try:
        result.saved = collect(call.skill, run, work)
    except OSError as exc:
        result.status = ERROR
        result.problem = f"The command ran, but its output could not be copied to {run.output}: {exc}"
    return result


def run_staged(call: SkillCall, run: Folders, execute: Execute) -> SkillResult:
    """Run a checked call in its usual workspace, or an isolated one if that workspace is inaccessible."""
    if call.skill.in_place:
        return run_in_place(call, run, execute)
    with skill_lock(call.skill):
        try:
            _check_working_folders(call.skill)
        except PermissionError as exc:
            warning = (f"The skill's working folders could not be accessed ({exc}); Novous attempted isolated "
                       "temporary staging and left the existing working folders unchanged.")
            result = None
            try:
                with tempfile.TemporaryDirectory(prefix="novous-skill-stage-") as directory:
                    workspace = Path(directory).resolve()
                    for source in (run.output, run.assets):
                        if source and workspace.is_relative_to(Path(source).resolve()):
                            raise StageError("The temporary workspace is inside a run folder; choose a different "
                                             "project or assets folder.")
                    work = Folders(str(Path(directory) / "output"), str(Path(directory) / "input"),
                                   call.skill.resource_folder or call.skill.folder)
                    result = _run_staged(call, run, execute, work)
            except (StageError, OSError) as exc:
                if result is None:
                    result = read_result("", "", None, False, None, call)
                result.status = ERROR
                result.problem = f"The isolated skill workspace could not be used or cleaned up: {exc}"
            result.warnings.append(warning)
            return result
        except OSError as exc:
            result = read_result("", "", None, False, None, call)
            result.problem = f"The skill's working folders could not be checked: {exc} The command did not run."
            return result
        result = None
        try:
            result = _run_staged(call, run, execute)
        finally:
            try:
                _keep(call.skill)
            except OSError as exc:
                if result is None:
                    raise
                result.warnings.append(f"Could not restore a working-folder .gitkeep: {exc}")
        return result


# --- Test cases: tests/cases.json, run in isolated working folders ---------------------------------------

@dataclass
class CaseResult:
    name: str
    ok: bool
    status: str
    line: str
    problems: list[str]
    seconds: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": self.ok, "status": self.status, "line": self.line,
                "problems": self.problems, "seconds": self.seconds}


def load_cases(skill: Skill) -> tuple[list[dict[str, Any]], list[str]]:
    path = Path(skill.folder, "tests", "cases.json")
    if not path.is_file():
        return [], ["The skill has no tests/cases.json."]
    try:
        cases = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [], [f"tests/cases.json cannot be read: {exc}"]
    if not isinstance(cases, list) or not all(isinstance(case, dict) for case in cases):
        return [], ["tests/cases.json must be a list of cases."]
    return cases, []


def _copy_tree(source: Path, target: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)


def run_case(skill: Skill, case: dict[str, Any], execute: Execute, check: Callable[..., Any]) -> CaseResult:
    """One case, run like a real call with throwaway run and staging folders, then check its output.

    A case is {"name", "command", "script"?, "args"?, "input"?, "output"?, "no_assets"?, "expect":
    {"status", "output_contains"?, "files"?}}; "input" (old name "assets") and "output" are folders in the
    skill's tests/ copied into the run's assets and output folders first; "no_assets": true runs it as a
    run whose user gave no assets path."""
    name = str(case.get("name") or case.get("command") or "case")
    script = str(case.get("script") or (skill.scripts[0] if skill.scripts else ""))
    call, problems = check([skill], skill.script_path(script), str(case.get("command") or ""), case.get("args") or {})
    if call is None:
        return CaseResult(name, False, ERROR, "", problems)
    work = Path(tempfile.mkdtemp(prefix="novous-skill-case-"))
    try:
        tests = Path(skill.folder, "tests")
        run = Folders(output=str(work / "output"), assets="" if case.get("no_assets") else str(work / "assets"),
                      skill=skill.folder)
        Path(run.output).mkdir()
        if run.assets:
            Path(run.assets).mkdir()
        given = case.get("input") or case.get("assets")
        if given:
            _copy_tree(tests / str(given), Path(run.assets))
        if case.get("output"):
            _copy_tree(tests / str(case["output"]), Path(run.output))
        if skill.in_place:
            result = run_in_place(call, run, execute)
        else:
            staging = Folders(str(work / "staging" / "output"), str(work / "staging" / "input"),
                              skill.resource_folder or skill.folder)
            result = _run_staged(call, run, execute, staging)
        expect = case.get("expect") or {}
        problems = []
        if expect.get("status") and result.status != str(expect["status"]).upper():
            problems.append(f"status {result.status}, expected {str(expect['status']).upper()}"
                            + (f" ({result.problem})" if result.problem else ""))
        wanted = expect.get("output_contains") or []
        for text in [wanted] if isinstance(wanted, str) else wanted:
            if str(text) not in result.output:
                problems.append(f"the output does not contain {text!r}")
        for rel in expect.get("files") or []:
            if not Path(run.output, rel).is_file():
                problems.append(f"the output folder has no {rel}" + ("" if skill.in_place
                                                                     else " (it was not copied back from output/)"))
        return CaseResult(name, not problems, result.status, result.line, problems, result.seconds)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_cases(skill: Skill, execute: Execute, check: Callable[..., Any]) -> tuple[list[CaseResult], list[str]]:
    """Every case uses throwaway folders and leaves the skill's existing working folders untouched."""
    if skill.problems:
        return [], [f"The skill has problems: {'; '.join(skill.problems)}"]
    cases, problems = load_cases(skill)
    return [run_case(skill, case, execute, check) for case in cases], problems
