# Files and assets

Legacy skill ID: `subagents/files/project-assets`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/subagents-files-project-assets/scripts/assets.py`.

Assets: `skills/assets/subagents-files-project-assets/assets/python-starter/greet.py`, `skills/assets/subagents-files-project-assets/assets/python-starter/tests/test_greet.py`, `skills/assets/subagents-files-project-assets/assets/readme/README.md`.

Execution: `copy`, timeout 60 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Files and assets
description: Lists the run's assets, copies assets or template files into the output folder, and checks required files.
scripts: [scripts/assets.py]
timeout_s: 60
---
# Files and assets

## How it works
The run's assets are the files in the folder the user typed when the run started. Before each command,
Novous copies them into this skill's `input/` folder. The command works in `output/`, a copy of the run's
work, and Novous copies what it writes back to the output folder the user picked. File names are always
relative to these folders, with `/` between folder names.

- `list_assets()` lists every asset file with its size.
  - **BLOCKED:** the run has no assets (the user gave no assets path).
- `copy_assets(files="")` copies assets into the output folder at the same relative paths.
  - It copies all of them, or only the comma-separated names in `files`.
  - **BLOCKED:** a named asset does not exist, or a file in the output folder already has other content and
    `overwrite` is not "yes".
- `check_required(files)` checks that every comma-separated path in `files` exists in the output folder and
  is not empty.
  - **BLOCKED:** any of them is missing or empty; the missing ones are listed.
- `copy_templates(name)` copies the template set `assets/<name>/` from this skill into the output
  folder, with the same overwrite rule.
  - The sets are `python-starter` (a tiny Python module with two unit tests) and `readme` (a README
    outline).
  - **BLOCKED:** an unknown name; the line lists the sets.

Assets are never changed, and nothing is written outside the output folder.

## For the agent
Run list_assets first to see what the run's assets are. Copy what the task needs with copy_assets or
copy_templates. Use check_required with the files the task asks for before you report that the work is done.
Use the file names exactly as list_assets printed them.
