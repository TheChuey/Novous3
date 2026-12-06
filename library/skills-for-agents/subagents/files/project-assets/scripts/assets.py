"""Files and assets: list the run's assets, copy assets or templates into the output folder, check files.

Novous runs each command in this skill's output/ working folder and sets NOVOUS_OUTPUT_DIR (output/, a copy
of the run's work that Novous copies back afterwards), NOVOUS_INPUT_DIR (input/, a copy of the assets the
user pointed the run to; never changed here) and NOVOUS_SKILL_DIR (this skill, for its own assets/). Every command prints "RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first and
never raises. Standard library only.
"""
import os
import shutil
from pathlib import Path

SKIP_DIRS = {"__pycache__", ".git"}


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _assets() -> Path | None:
    value = os.environ.get("NOVOUS_INPUT_DIR") or ""
    return Path(value).resolve() if value else None


def _skill() -> Path:
    return Path(os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1]).resolve()


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _names(files) -> list[str]:
    """Comma- or line-separated relative paths, cleaned, each once."""
    parts = str(files or "").replace("\n", ",").split(",")
    cleaned = [part.strip().strip("\"'").replace("\\", "/") for part in parts if part.strip()]
    return list(dict.fromkeys(item[2:] if item.startswith("./") else item for item in cleaned))


def _inside(base: Path, rel: str) -> Path:
    """A path inside base; anything that leaves it (.., an absolute path) is refused."""
    target = (base / rel).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"{rel} is outside the folder")
    return target


def _files(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob("*")
                  if path.is_file() and not SKIP_DIRS.intersection(path.relative_to(folder).parts))


def _same(a: Path, b: Path) -> bool:
    return a.read_bytes() == b.read_bytes()


def _copy(pairs, overwrite) -> tuple[list[str], list[str]]:
    """Copy (source, target) pairs; a target with other content is kept unless overwrite is yes."""
    replace = str(overwrite or "").strip().lower() == "yes"
    kept = [target for source, target in pairs if target.is_file() and not _same(source, target) and not replace]
    if kept:
        return [], [str(target) for target in kept]
    lines = []
    for source, target in pairs:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file() and _same(source, target):
            lines.append(f"unchanged {target}")
            continue
        shutil.copyfile(source, target)
        lines.append(f"copied {source.name} -> {target} ({target.stat().st_size} bytes)")
    return lines, []


def list_assets():
    """List every file in the run's assets folder with its size."""
    def work():
        assets = _assets()
        if assets is None or not assets.is_dir():
            return False, "this run has no assets", [f"assets folder: {assets or '(none given)'}"]
        files = _files(assets)
        lines = [f"assets folder: {assets}"] + [f"{path.relative_to(assets).as_posix()} ({path.stat().st_size} bytes)"
                                                for path in files]
        return True, f"{len(files)} asset file{'s' if len(files) != 1 else ''}", lines

    return _report("list_assets", work)


def copy_assets(files="", overwrite="no"):
    """Copy assets into the output folder at the same relative paths: all of them, or the comma-separated files.

    files: asset paths as list_assets prints them, for example "notes/intro.md, data.csv"; empty copies all.
    overwrite: "yes" to replace output files that have other content.
    """
    def work():
        assets, output = _assets(), _output()
        if assets is None or not assets.is_dir():
            return False, "this run has no assets", []
        wanted = _names(files)
        if wanted:
            missing = [name for name in wanted if not _inside(assets, name).is_file()]
            if missing:
                return False, f"no asset named {', '.join(missing)}", [f"assets: {', '.join(p.relative_to(assets).as_posix() for p in _files(assets)) or 'none'}"]
            sources = [_inside(assets, name) for name in wanted]
        else:
            sources = _files(assets)
        if not sources:
            return False, "the assets folder is empty", [f"assets folder: {assets}"]
        pairs = [(source, _inside(output, source.relative_to(assets).as_posix())) for source in sources]
        lines, kept = _copy(pairs, overwrite)
        if kept:
            return False, (f"{len(kept)} file{'s' if len(kept) != 1 else ''} in the output folder already "
                           f"{'have' if len(kept) != 1 else 'has'} other content; pass overwrite \"yes\" only to replace them on purpose"), [f"kept: {path}" for path in kept]
        return True, f"copied {len(pairs)} asset file{'s' if len(pairs) != 1 else ''} into the output folder", lines

    return _report("copy_assets", work)


def check_required(files):
    """Check that every comma-separated path in files exists in the output folder and is not empty.

    files: paths relative to the output folder, for example "report.md, tests/test_calc.py".
    """
    def work():
        output = _output()
        wanted = _names(files)
        if not wanted:
            return False, "give the files to check, for example \"report.md, README.md\"", []
        missing = [name for name in wanted if not _inside(output, name).is_file()]
        empty = [name for name in wanted if name not in missing and _inside(output, name).stat().st_size == 0]
        lines = [f"output folder: {output}"] + [f"{'missing' if name in missing else 'empty' if name in empty else 'present'}: {name}"
                                                 for name in wanted]
        if missing or empty:
            parts = ([f"missing {', '.join(missing)}"] if missing else []) + ([f"empty {', '.join(empty)}"] if empty else [])
            return False, f"{len(missing) + len(empty)} of {len(wanted)} required files: " + "; ".join(parts), lines
        return True, (f"all {len(wanted)} required files are present" if len(wanted) != 1
                      else "the required file is present"), lines

    return _report("check_required", work)


def copy_templates(name, overwrite="no"):
    """Copy the template set assets/<name>/ from this skill into the output folder.

    name: python-starter (a small module with unit tests) or readme (a README outline).
    overwrite: "yes" to replace output files that have other content.
    """
    def work():
        resources = _skill() / "assets"
        sets = sorted(path.name for path in resources.iterdir() if path.is_dir()) if resources.is_dir() else []
        chosen = str(name or "").strip()
        if chosen not in sets:
            return False, f"there is no template set {chosen!r}; the sets are: {', '.join(sets) or 'none'}", []
        source_dir = resources / chosen
        output = _output()
        pairs = [(source, _inside(output, source.relative_to(source_dir).as_posix())) for source in _files(source_dir)]
        lines, kept = _copy(pairs, overwrite)
        if kept:
            return False, (f"{len(kept)} file{'s' if len(kept) != 1 else ''} in the output folder already "
                           f"{'have' if len(kept) != 1 else 'has'} other content; pass overwrite \"yes\" only to replace them on purpose"), [f"kept: {path}" for path in kept]
        return True, f"copied the {chosen} templates ({len(pairs)} files) into the output folder", lines

    return _report("copy_templates", work)
