"""Report from assets: build report.md from the run's Markdown assets, then check its sections.

Novous runs each command in this skill's output/ working folder and sets NOVOUS_OUTPUT_DIR (output/) and
NOVOUS_INPUT_DIR (input/, a copy of the run's assets). Every
command prints "RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first and never raises.
Standard library only.
"""
import os
import re
from pathlib import Path

REPORT = "report.md"
MARK = "<!-- built by the squad skill documents/markdown-report -->"


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd())


def _assets() -> Path | None:
    value = os.environ.get("NOVOUS_INPUT_DIR") or ""
    return Path(value) if value else None


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _section(path: Path) -> tuple[str, str]:
    """(heading, body): the first '# ' heading (or the file name) and the rest, headings one level down."""
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    lines = text.splitlines()
    heading = next((line[2:].strip() for line in lines if line.startswith("# ")), "")
    if heading:
        lines.remove(next(line for line in lines if line.startswith("# ")))
    else:
        heading = re.sub(r"^\d+[-_ ]*", "", path.stem).replace("-", " ").replace("_", " ").strip().capitalize() or path.stem
    body = "\n".join(f"#{line}" if re.match(r"^#{2,5} ", line) else line for line in lines).strip()
    return heading, body


def build_report(title, overwrite="no"):
    """Write report.md into the output folder from every Markdown asset, one section per file.

    title: the report's title. overwrite: "yes" to replace a report.md this skill did not build.
    """
    def work():
        clean = " ".join(str(title or "").split())
        if not clean:
            return False, "give the report's title", []
        assets = _assets()
        files = sorted(assets.rglob("*.md")) if assets and assets.is_dir() else []
        if not files:
            return False, "there are no Markdown (.md) files in the assets folder", [f"assets folder: {assets or '(none given)'}"]
        target = _output() / REPORT
        if target.is_file() and not target.read_text(encoding="utf-8").startswith(MARK) \
                and str(overwrite).strip().lower() != "yes":
            return False, f"{REPORT} already exists and was not built by this skill; pass overwrite \"yes\" to replace it", []
        sections = [_section(path) for path in files]
        parts = [MARK, f"# {clean}", "## Contents", "\n".join(f"- {heading}" for heading, _ in sections)]
        for heading, body in sections:
            parts += [f"## {heading}", body] if body else [f"## {heading}"]
        text = "\n\n".join(parts) + "\n"
        target.write_text(text, encoding="utf-8")
        words = len(re.findall(r"\w+", "\n".join(body for _, body in sections)))
        lines = [f"wrote {target} ({target.stat().st_size} bytes)"]
        lines += [f"section from {path.relative_to(assets).as_posix()}: {heading}" for path, (heading, _) in zip(files, sections)]
        return True, f"{len(sections)} section{'s' if len(sections) != 1 else ''}, {words} words", lines

    return _report("build_report", work)


def check_sections(sections):
    """Check that report.md has a ## section for each comma-separated name in sections.

    sections: the required section headings, for example "Introduction, Method, Results".
    """
    def work():
        wanted = [" ".join(part.split()) for part in str(sections or "").replace("\n", ",").split(",") if part.strip()]
        if not wanted:
            return False, "give the sections to check, for example \"Introduction, Results\"", []
        target = _output() / REPORT
        if not target.is_file():
            return False, f"there is no {REPORT} in the output folder; run build_report first", []
        found = [" ".join(line[3:].split()) for line in target.read_text(encoding="utf-8").splitlines() if line.startswith("## ")]
        have = {item.lower() for item in found}
        missing = [name for name in wanted if name.lower() not in have]
        lines = [f"sections in {REPORT}: {', '.join(found) or 'none'}"] + [f"missing: {name}" for name in missing]
        if missing:
            return False, f"{len(missing)} of {len(wanted)} required sections missing: {', '.join(missing)}", lines
        return True, f"all {len(wanted)} required section{'s' if len(wanted) != 1 else ''} present", lines

    return _report("check_sections", work)
