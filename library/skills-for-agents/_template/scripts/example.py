"""Example skill: one command that shows the rules every skill command follows.

Novous runs each command in this skill's output/ working folder and sets:
    NOVOUS_OUTPUT_DIR   output/: a copy of the run's work; what you write here is copied back to the
                        output folder the user chose for the run
    NOVOUS_INPUT_DIR    input/: a copy of the assets the user pointed the run to (read them, never change them);
                        empty when the user gave no assets path, so answer BLOCKED if you need assets
    NOVOUS_SKILL_DIR    this skill's folder (its own files are in assets/)
Every command prints "RESULT: PASS <command>: <summary>" or "RESULT: BLOCKED <command>: <summary>" as its
first line, then the lines its verdict rests on, and never raises. Standard library only.
"""
import os
from pathlib import Path


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd())


def _report(command, work):
    """Print the verdict first, then the details; an exception becomes BLOCKED with its reason."""
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _write(path: Path, text: str, overwrite: str) -> str:
    """Write a file in the output folder; an existing file with other content is kept unless overwrite is yes."""
    if path.is_file() and path.read_text(encoding="utf-8") != text and str(overwrite).lower() != "yes":
        raise FileExistsError(f"{path.name} already exists with other content; pass overwrite \"yes\" to replace it")
    path.write_text(text, encoding="utf-8")
    return f"wrote {path} ({path.stat().st_size} bytes)"


def hello(name, overwrite="no"):
    """Write hello.txt with a greeting for name into the output folder.

    name: who to greet, for example Ada. overwrite: "yes" to replace an existing hello.txt.
    """
    def work():
        clean = " ".join(str(name or "").split())
        if not clean:
            return False, "give a name, for example Ada", []
        line = _write(_output() / "hello.txt", f"Hello, {clean}!\n", overwrite)
        return True, f"greeted {clean}", [line]

    return _report("hello", work)
