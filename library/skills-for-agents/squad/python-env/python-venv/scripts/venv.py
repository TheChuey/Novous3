"""Python virtual environment: create the project's .venv in the run's project folder.

This skill works in the run's project folder itself (works_in: output-folder): NOVOUS_OUTPUT_DIR is that
folder. Every command prints "RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first and
never raises. Standard library only; the project's own Python is started as a separate process.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

VENV = ".venv"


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


def _run(args, timeout: float, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(arg) for arg in args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, cwd=str(cwd), env=_clean_env(), stdin=subprocess.DEVNULL)


def _python_version(python: Path, folder: Path) -> str:
    """The version the environment's Python reports, or "" when it does not run."""
    if not python.is_file():
        return ""
    try:
        done = _run([python, "-c", "import sys; print(sys.version.split()[0])"], 60, folder)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def _same_folder(given: str, folder: Path) -> bool:
    text = str(given or "").strip().strip("\"'`").rstrip("/\\")
    if not text or not Path(text).is_absolute():
        return False
    return os.path.normcase(os.path.normpath(str(Path(text).resolve()))) == \
        os.path.normcase(os.path.normpath(str(folder)))


def create_venv(project_folder, overwrite="no"):
    """Create the project's own Python virtual environment, .venv, in the project folder.

    project_folder: the project folder exactly as the squad notepad note "Project folder" gives it.
    overwrite: "yes" to replace a .venv that exists but does not work.
    """
    def work():
        folder = _output()
        if not _same_folder(project_folder, folder):
            return False, (f"{str(project_folder).strip()!r} is not this run's project folder; read the note "
                           f"\"Project folder\" and pass it exactly"), [f"this run's project folder: {folder.as_posix()}"]
        python = _venv_python(folder)
        venv = folder / VENV
        if venv.exists():
            version = _python_version(python, folder)
            if version:
                return True, f"{VENV} is already there with Python {version} in {folder.as_posix()}", \
                    [f"python: {python}"]
            if str(overwrite or "").strip().lower() != "yes":
                return False, (f"{VENV} exists but its Python does not run; pass overwrite \"yes\" to make it "
                               "again"), [f"folder: {venv}"]
            shutil.rmtree(venv)
        base = getattr(sys, "_base_executable", "") or sys.executable
        done = _run([base, "-m", "venv", venv], 150, folder)
        if done.returncode != 0:
            tail = [line for line in (done.stderr or done.stdout).splitlines() if line.strip()][-8:]
            return False, f"python -m venv failed with exit code {done.returncode}", tail
        version = _python_version(python, folder)
        if not version:
            return False, f"{VENV} was made but its Python does not run", [f"python: {python}"]
        return True, f"{VENV} created with Python {version} in {folder.as_posix()}", \
            [f"python: {python}", f"made from: {base}"]

    return _report("create_venv", work)
