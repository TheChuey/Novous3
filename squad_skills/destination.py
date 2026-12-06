"""Check a folder the user proposes for a project before anything is made there. Standard library only.

    check_destination(path, forbidden_roots=()) -> {ok, folder, exists, holds, lines, problem}

The checks: a full path on a drive that exists; not one of the forbidden roots (Novous itself), not inside one
and not holding one; something there may be written (a temporary folder is made and removed in the folder, or
for a new folder in its nearest existing parent); at least MIN_FREE_BYTES free. It also says what is already
there ("new folder", "empty", "holds 4 files"). It never creates the folder itself.

The confirm window (scripts/choose_destination.py) loads this file by its path, so the window and the host
judge a folder with the same code.
"""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import Iterable

MIN_FREE_BYTES = 50 * 1024 * 1024
COUNT_LIMIT = 10_000


def _nearest_existing(path: Path) -> Path | None:
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate
    return None


def _holds(folder: Path) -> tuple[str, int]:
    """("empty" | "holds N files" | "holds N files in M folders", file count) for an existing folder."""
    files = folders = 0
    for _, dirs, names in os.walk(folder):
        files += len(names)
        folders += len(dirs)
        if files + folders > COUNT_LIMIT:
            return f"holds more than {COUNT_LIMIT:,} items", files
    if not files and not folders:
        return "empty", 0
    if not files:
        return f"holds {folders} empty folder{'' if folders == 1 else 's'}", 0
    text = f"holds {files} file{'' if files == 1 else 's'}"
    return (text + f" in {folders + 1} folders" if folders else text), files


def _can_write(folder: Path) -> str:
    """"" when a folder may be made (and removed) inside folder, else why not."""
    probe = folder / f".novous-write-check-{uuid.uuid4().hex[:8]}"
    try:
        probe.mkdir()
    except OSError as exc:
        return f"Novous cannot write in {folder}: {exc.strerror or exc}"
    try:
        probe.rmdir()
    except OSError:
        pass
    return ""


def check_destination(path: str, forbidden_roots: Iterable[str | Path] = ()) -> dict:
    """Judge a proposed project folder. Never creates it. See the module docstring."""
    answer = {"ok": False, "folder": "", "exists": False, "holds": "", "lines": [], "problem": ""}
    lines: list[str] = answer["lines"]
    text = str(path or "").strip().strip('"').strip()

    def fail(problem: str) -> dict:
        lines.append(f"✗ {problem}")
        answer["problem"] = problem
        return answer

    if not text:
        return fail("Type a folder, or Browse… to one.")
    given = Path(text)
    if not given.is_absolute():
        return fail(f"{text!r} is not a full path; give the drive too, for example E:\\Projects\\MyWebApp.")
    anchor = given.anchor
    if anchor and not Path(anchor).exists():
        return fail(f"The drive {anchor} does not exist on this computer.")
    folder = Path(os.path.abspath(given))
    answer["folder"] = str(folder)
    lines.append(f"✓ a full path on {anchor or folder.anchor}")
    resolved = folder.resolve()
    for root in forbidden_roots:
        home = Path(root).resolve()
        if resolved == home or resolved.is_relative_to(home) or home.is_relative_to(resolved):
            return fail(f"{folder} holds Novous itself (or is inside it); choose a folder of its own.")
    if folder.exists() and not folder.is_dir():
        return fail(f"{folder} is a file, not a folder.")
    answer["exists"] = folder.is_dir()
    base = folder if answer["exists"] else _nearest_existing(folder.parent)
    if base is None or not base.is_dir():
        return fail(f"No part of {folder} exists yet, so nothing can be made there.")
    problem = _can_write(base)
    if problem:
        return fail(problem)
    lines.append("✓ Novous can write here" if answer["exists"] else f"✓ Novous can make the folder (in {base})")
    try:
        free = shutil.disk_usage(base).free
    except OSError as exc:
        return fail(f"The free space on {anchor} could not be read: {exc.strerror or exc}")
    if free < MIN_FREE_BYTES:
        return fail(f"Only {free // (1024 * 1024)} MB is free on {anchor}; a project needs at least "
                    f"{MIN_FREE_BYTES // (1024 * 1024)} MB.")
    lines.append(f"✓ {free / 1024 ** 3:.1f} GB free")
    if answer["exists"]:
        holds, _ = _holds(folder)
        answer["holds"] = holds
        lines.append(f"• the folder exists and {holds}" if holds != "empty" else "• the folder exists and is empty")
    else:
        answer["holds"] = "new folder"
        lines.append("• a new folder: it is made when you choose Create here")
    answer["ok"] = True
    return answer
