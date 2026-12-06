# Project setup

Legacy skill ID: `squad/project/project-setup`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-project-project-setup/scripts/project.py`.

Assets: `skills/assets/squad-project-project-setup/assets/.gitkeep`.

Execution: `output-folder`, timeout 30 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Project setup
description: Starts a project in the run's project folder, with project.json for its name and requirements.txt for the Python packages it needs.
scripts: [scripts/project.py]
timeout_s: 30
works_in: output-folder
---
# Project setup

## How it works
The commands work in the run's project folder itself (`works_in: output-folder`): the folder the user
picked, usually through `choose_project_folder`. Nothing is copied.

- `start_project(name, packages)` saves the project's values once:
  - `project.json` gets the project's `name`, its `folder` and when it was `created`;
  - `requirements.txt` gets the packages, one per line, merged with any lines already there (nothing is
    removed, and a package already listed is not added twice).
  - The name must be 1 to 40 lower-case letters, digits and hyphens, for example `hello-world`, so a whole
    request sentence is refused.
  - `packages` is comma-separated, for example `pywebview, requests`, or `none`. Each one must be a plain
    requirement: a name with optional extras and version, such as `pywebview`, `flask>=3` or
    `requests[socks]==2.32.3`. Option lines (`-e`, `-r`, `--index-url`), URLs and paths are refused, so the
    list can never point pip somewhere unsafe.
  - Starting the same project again is allowed and changes only `requirements.txt`.
  - **BLOCKED:** a bad name, a bad package, or a folder that already holds a different project.
- `check_project()` checks that `project.json` names a project and that every line of `requirements.txt` is
  a plain requirement. It lists both.
  - **BLOCKED:** no `project.json`, a broken one, or a bad requirement line.

`requirements.txt` is the project's single list of dependencies. People may edit it by hand at any time;
the next install uses whatever it lists.

## For the agent
Run start_project once with the project's short name and the packages your task names, for example
name "hello-world" and packages "pywebview". Use lower-case words joined by hyphens for the name. Report the
RESULT line exactly as printed; if it is BLOCKED, reply BLOCKED with that line.
