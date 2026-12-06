# pywebview-install

Legacy skill ID: `squad/python-env/pywebview-install`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-python-env-pywebview-install/scripts/pywebview_check.py`.

Assets: `skills/assets/squad-python-env-pywebview-install/assets/.gitkeep`.

Execution: `output-folder`, timeout 120 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: pywebview-install
description: Install pywebview cleanly in a Python environment and verify that the platform webview backend imports properly.
scripts: [scripts/pywebview_check.py]
timeout_s: 120
works_in: output-folder
---
# Installing pywebview

## When to use
Use this skill whenever you set up a new Python environment for a `pywebview` project, or when GUI or
webview dependencies seem to be missing.

## Golden rules
- Always install inside a dedicated virtual environment (the project's `.venv`), never into the global
  Python.
- Install the base `pywebview` package first. Add OS-specific extras only when you target a specific
  platform or backend.
- Verify `import webview` and window creation before writing application features.

## How it works
Installing is not this skill's job. pywebview is one line, `pywebview`, in the project's
`requirements.txt`, and the generic `install_requirements` command (the requirements skill) installs it
together with everything else the file lists. This skill holds the check that pywebview really works.

The command works in the run's project folder itself (`works_in: output-folder`) and uses the project's
own Python in `.venv`.

- `verify_pywebview()` checks, in this order:
  1. `requirements.txt` lists `pywebview`;
  2. `import webview` works in `.venv`, and which version is installed;
  3. on Windows, the backend imports: `clr` (from pythonnet) and `webview.platforms.winforms`;
  4. a **hidden** test window can be created and closed again, within 60 seconds.
  - **PASS:** the line gives the pywebview version and says the window opened and closed.
  - **BLOCKED:** the first check that failed, with the reason, for example
    "pywebview is not installed in .venv; run install_requirements".

## For the agent
Make sure `requirements.txt` lists `pywebview` (start_project or add_requirements), run
install_requirements, then run verify_pywebview. Report the RESULT line exactly as printed. If it is
BLOCKED, reply BLOCKED with that line.
