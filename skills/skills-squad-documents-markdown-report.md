# Report from assets

Legacy skill ID: `squad/documents/markdown-report`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-documents-markdown-report/scripts/report.py`.

Assets: `skills/assets/squad-documents-markdown-report/assets/.gitkeep`.

Execution: `copy`, timeout 60 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Report from assets
description: Builds report.md from the run's Markdown assets and checks that its required sections are there.
scripts: [scripts/report.py]
timeout_s: 60
---
# Report from assets

## How it works
- `build_report(title)` reads every `.md` file in the run's assets (copied into this skill's `input/`) and
  writes `report.md` into the run's output folder.
  - **Order:** the files are read in name order, including those in sub-folders. Give them numbered names,
    such as `01-intro.md` and `02-method.md`, to set the order.
  - **Sections:** each file becomes one `##` section. The section heading is the file's first `#` heading,
    or its file name when it has none. Its own `##` headings move one level down.
  - **Top of the report:** a `# title` heading and a contents list.
  - **PASS:** the report was written; the line gives the number of sections and words.
  - **BLOCKED:**
    - there are no Markdown assets;
    - the title is empty;
    - `report.md` already exists and was not built by this skill, unless `overwrite` is "yes".
- `check_sections(sections)` checks that `report.md` in the output folder has a `##` section for each
  comma-separated name in `sections`. Case and extra spaces are ignored.
  - **BLOCKED:** a section is missing (the missing ones are listed), or there is no `report.md`.

The text of the assets is copied as it is: the skill never rewrites or summarises it.

## For the agent
Run build_report with the title the task gives, then check_sections with the sections the task requires.
If check_sections is BLOCKED, report which sections are missing; do not write them yourself.
