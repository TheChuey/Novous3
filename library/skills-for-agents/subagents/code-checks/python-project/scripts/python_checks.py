"""Python project checks: compile every file and run the unit tests in the run's output folder.

Novous runs each command in this skill's output/ working folder (also NOVOUS_OUTPUT_DIR): a copy of the
run's work, copied back to the run's output folder afterwards. Every command
prints "RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first and never raises.
Standard library only; tests run with the interpreter that runs this script (CodeBuilder's).
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SKIP_DIRS = {".venv", "venv", "env", "__pycache__", ".git", ".ruff_cache", ".pytest_cache", "node_modules"}
TEST_TIMEOUT_S = 60
OUTPUT_TAIL = 1500


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd())


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _python_files(folder: Path):
    return sorted(path for path in folder.rglob("*.py")
                  if not SKIP_DIRS.intersection(path.relative_to(folder).parts))


def _tail(text: str) -> str:
    text = str(text or "").replace("\r\n", "\n").strip()
    return text if len(text) <= OUTPUT_TAIL else "..." + text[-OUTPUT_TAIL:]


def compile_all():
    """Compile every .py file in the output folder, without running any of them."""
    def work():
        folder = _output()
        files = _python_files(folder)
        if not files:
            return False, "there is no .py file in the output folder", [f"folder: {folder}"]
        errors = []
        for path in files:
            rel = path.relative_to(folder).as_posix()
            try:
                compile(path.read_text(encoding="utf-8"), rel, "exec")
            except SyntaxError as exc:
                errors.append(f"{rel} line {exc.lineno}: {exc.msg}")
            except (UnicodeDecodeError, ValueError) as exc:
                errors.append(f"{rel}: {exc}")
        lines = [f"folder: {folder}", f"python files: {len(files)}"] + [f"problem: {error}" for error in errors]
        if errors:
            return False, f"{len(errors)} of {len(files)} files do not compile; first: {errors[0]}", lines
        return True, f"{len(files)} file{'s' if len(files) != 1 else ''} compile", lines

    return _report("compile_all", work)


def run_tests():
    """Run the project's unit tests (unittest, test*.py); zero tests counts as BLOCKED."""
    def work():
        folder = _output()
        start = "tests" if (folder / "tests").is_dir() else "."
        command = [sys.executable, "-m", "unittest", "discover", "-s", start, "-v"]
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        started = time.monotonic()
        try:
            done = subprocess.run(command, cwd=str(folder), capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=TEST_TIMEOUT_S, env=env)
            code, output = done.returncode, (done.stdout or "") + (done.stderr or "")
        except subprocess.TimeoutExpired:
            code, output = None, f"(the tests did not finish in {TEST_TIMEOUT_S} s)"
        seconds = round(time.monotonic() - started, 1)
        found = re.findall(r"^Ran (\d+) tests? in", output, re.M)
        ran = int(found[-1]) if found else 0
        failed = re.search(r"^FAILED \(([^)]*)\)", output, re.M)
        ok = code == 0 and ran > 0 and re.search(r"^OK\b", output, re.M) is not None
        if code is None:
            summary = f"the tests did not finish in {TEST_TIMEOUT_S} s"
        elif ran == 0:
            summary = "zero tests ran"
        elif failed:
            summary = f"{ran} test{'s' if ran != 1 else ''} ran, FAILED ({failed.group(1)})"
        else:
            summary = f"{ran} test{'s' if ran != 1 else ''} ran, " + ("all passed" if ok else "not OK")
        lines = [f"folder: {folder}", f"command: python -m unittest discover -s {start} -v", f"exit code: {code}",
                 f"seconds: {seconds}", f"output:\n{_tail(output)}"]
        return ok, summary, lines

    return _report("run_tests", work)
