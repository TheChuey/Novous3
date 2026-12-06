# Python project checks

Legacy skill ID: `subagents/code-checks/python-project`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/subagents-code-checks-python-project/scripts/python_checks.py`.

Assets: `skills/assets/subagents-code-checks-python-project/assets/.gitkeep`.

Execution: `copy`, timeout 90 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Python project checks
description: Compiles every Python file in the output folder and runs the project's unit tests.
scripts: [scripts/python_checks.py]
timeout_s: 90
---
# Python project checks

## How it works
Both commands work on the Python project in the run's output folder: before each command, Novous copies
it into this skill's `output/` working folder, and the command runs there. They skip `venv`, `.venv`,
`__pycache__` and other tool folders.

- `compile_all()` compiles every `.py` file without running it.
  - **PASS:** every file compiles; the line gives the number of files.
  - **BLOCKED:** a file has a syntax error (each one is listed with its line), or there is no `.py` file.
- `run_tests()` runs `python -m unittest discover -v` in the output folder, from `tests/` when that folder
  exists, otherwise from the folder itself. It uses CodeBuilder's interpreter, and the test files are
  named `test*.py`.
  - **PASS:** at least one test ran, and all passed.
  - **BLOCKED:** zero tests ran, a test failed or errored, or the run took longer than 60 seconds. The
    lines below give the test count, the exit code and the end of unittest's output.

Neither command changes a file.

## For the agent
Run compile_all first. When it passes, run run_tests. A BLOCKED result is an honest answer, not a mistake
of yours: report its RESULT line and the problem lines under it, exactly as printed. Never write or run
test code of your own.
