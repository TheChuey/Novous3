"""Refresh the opt-in flat skills catalog from the tracked legacy skill library."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from squad_skills import interface as skills  # noqa: E402

LEGACY = ROOT / "library" / "skills-for-agents"
FLAT = ROOT / "skills"
ROLES = {
    "squad": ["squad", "agent", "subagent", "microagent"],
    "agents": ["agent"],
    "subagents": ["squad", "subagent"],
    "micro-agents": ["microagent"],
}


def main() -> None:
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
         "library/skills-for-agents"], cwd=ROOT
    ).decode("utf-8").split("\0")
    tracked = {Path(path).as_posix() for path in tracked if path}
    entries = []
    slugs = set()
    for skill in sorted(skills.all_skills(LEGACY).values(), key=lambda item: item.id):
        if skill.problems:
            raise ValueError(f"{skill.id}: {'; '.join(skill.problems)}")
        slug = skill.id.replace("/", "-")
        if slug in slugs:
            raise ValueError(f"Flat skill filename collision: {slug}")
        slugs.add(slug)
        script_root = FLAT / "scripts_skills" / slug
        assets_root = FLAT / "assets" / slug / "assets"
        script_files, asset_files = [], []
        for area, dest, result in (("scripts", script_root / "scripts", script_files),
                                   ("assets", assets_root, asset_files)):
            prefix = f"library/skills-for-agents/{skill.id}/{area}/"
            for name in sorted(item for item in tracked if item.startswith(prefix)):
                source = ROOT / name
                relative = name[len(prefix):]
                target = dest / relative
                if source.is_symlink() or not source.is_file():
                    raise ValueError(f"Tracked skill file is missing or a link: {name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                result.append(target.relative_to(ROOT).as_posix())
        doc = f"skills/skills-{slug}.md"
        entry = {
            "id": skill.id, "title": skill.name, "description": skill.description,
            "doc": doc, "scripts": script_files, "assets": asset_files,
            "allowed_scripts": [(script_root / path).relative_to(ROOT).as_posix() for path in skill.scripts],
            "roles": ROLES[skill.kind], "works_in": skill.works_in, "timeout_s": skill.timeout_s,
            "execution_notes": ("External project required; may write directly to it."
                                if skill.in_place else
                                "External project required; may write staged output copied back to it."),
        }
        entries.append(entry)
        document = (
            f"# {skill.name}\n\n"
            f"Legacy skill ID: `{skill.id}`. This opt-in copy retains the original role restrictions.\n\n"
            f"Scripts and data: {', '.join(f'`{path}`' for path in script_files) or 'none'}.\n\n"
            f"Assets: {', '.join(f'`{path}`' for path in asset_files) or 'none'}.\n\n"
            f"Execution: `{skill.works_in}`, timeout {skill.timeout_s} seconds. "
            "Commands and RESULT lines are checked by the host; see the original instructions below.\n\n"
            "## Original skill definition\n\n" + skill.markdown.strip() + "\n"
        )
        (ROOT / doc).write_text(document, encoding="utf-8", newline="\n")

    FLAT.mkdir(parents=True, exist_ok=True)
    header = yaml.safe_dump({"skills": entries}, allow_unicode=True, sort_keys=False, width=120)
    rows = [
        "# Flat skills index",
        "",
        "Opt-in copies of the legacy skills. Run `python scripts/migrate_flat_skills.py` after changing "
        "legacy definitions or assets; this refreshes the copies and index.",
        "",
        "[Example template](skills-example.md) (not a runnable skill).",
        "",
        "| Skill ID / title | Description | Skill doc | Scripts and data | Assets | Allowed roles | Execution |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for entry in entries:
        clean = lambda text: str(text).replace("|", "\\|").replace("\n", " ")
        scripts = ", ".join(f"`{path}`" for path in entry["scripts"]) or "none"
        assets = ", ".join(f"`{path}`" for path in entry["assets"]) or "none"
        rows.append(f"| `{entry['id']}` / {clean(entry['title'])} | {clean(entry['description'])} | "
                    f"[{clean(entry['title'])}]({Path(entry['doc']).name}) | {scripts} | {assets} | "
                    f"{', '.join(entry['roles'])} | {entry['works_in']}; {entry['timeout_s']}s; "
                    f"{entry['execution_notes']} |")
    (FLAT / "TOC_skills.md").write_text("---\n" + header + "---\n\n" + "\n".join(rows) + "\n",
                                        encoding="utf-8", newline="\n")
    print(f"Refreshed {len(entries)} skills in {FLAT}")


if __name__ == "__main__":
    main()
