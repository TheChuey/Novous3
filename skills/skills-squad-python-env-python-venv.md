# Python virtual environment

Legacy skill ID: `squad/python-env/python-venv`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-python-env-python-venv/scripts/venv.py`.

Assets: `skills/assets/squad-python-env-python-venv/assets/.gitkeep`.

Execution: `output-folder`, timeout 180 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Python virtual environment
description: Creates the project's own Python virtual environment, .venv, inside the run's project folder.
scripts: [scripts/venv.py]
timeout_s: 180
works_in: output-folder
---
# Python virtual environment

## How it works
The command works in the run's project folder itself (`works_in: output-folder`), because a virtual
environment holds absolute paths and cannot be copied.

- `create_venv(project_folder)` makes `.venv` in the project folder, with the Python that runs Novous's
  skills (`python -m venv .venv`).
  - **The project_folder check:** `project_folder` is the path the agent read from the squad notepad (the
    note "Project folder"). The command first checks that it is this run's project folder; slashes and
    letter case do not matter. If it is not, the command does nothing.
  - **An existing `.venv`:** if it already works, the command reports its Python version and changes
    nothing. If it is broken, the command refuses to touch it unless `overwrite` is "yes".
  - **PASS:** the line gives the Python version and where `.venv` is.
  - **BLOCKED:** the folder is not this run's project folder, or `.venv` could not be made.

On Windows the project's Python is `.venv\Scripts\python.exe`. On macOS and Linux it is `.venv/bin/python`.

## For the agent
First read the squad notepad note "Project folder" with read_squad_scratchpad. Then run create_venv
with that exact path as project_folder. Report the RESULT line exactly as printed. If it is BLOCKED, reply
BLOCKED with that line.
