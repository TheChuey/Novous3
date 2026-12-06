# Project requirements

Legacy skill ID: `squad/python-env/requirements`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-python-env-requirements/scripts/requirements.py`.

Assets: `skills/assets/squad-python-env-requirements/assets/.gitkeep`.

Execution: `output-folder`, timeout 420 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Project requirements
description: Installs and verifies whatever the project's requirements.txt lists, in the project's .venv, and adds checked packages to that list.
scripts: [scripts/requirements.py]
timeout_s: 420
works_in: output-folder
---
# Project requirements

## How it works
`requirements.txt` in the project folder is the project's single list of dependencies. These commands
never decide which packages a project needs: they install and check whatever the file lists. To add a
dependency, add a line to `requirements.txt` by hand, or run `add_requirements`; no code changes.

Every line must be a plain requirement: a package name with optional extras and versions, such as
`pywebview`, `flask>=3` or `requests[socks]==2.32.3`. Blank lines and `#` comments are kept. Option lines
(`-e`, `-r`, `--index-url`), URLs and paths are refused, so the list can never point pip somewhere unsafe.

The commands work in the run's project folder itself (`works_in: output-folder`), and use the project's own
Python in `.venv` (see the python-venv skill).

- `add_requirements(packages)` adds comma-separated packages to `requirements.txt`. It keeps every line
  already there and adds no package twice. **BLOCKED:** a package that is not a plain requirement.
- `install_requirements()` runs `pip install --upgrade pip`, then `pip install -r requirements.txt`, with
  the project's own Python. It prints each requirement with the version installed.
  **BLOCKED:** no `.venv`, no requirement in `requirements.txt`, a line that is not allowed, or pip failed.
  The last lines of pip's output give pip's reason, for example a package that does not exist.
- `verify_requirements()` checks, with the project's own Python, that every requirement is installed in a
  version its line allows. It then runs `pip check`, which finds broken dependencies.
  **BLOCKED:** a requirement is missing or in the wrong version, or `pip check` found a problem.

## For the agent
Run install_requirements to install what requirements.txt lists, and verify_requirements to check it.
Run add_requirements only when your task names a package to add. Report each RESULT line exactly as
printed; if one is BLOCKED, reply BLOCKED with that line.
