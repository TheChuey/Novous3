# pywebview web page

Legacy skill ID: `squad/apps/pywebview-webpage`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-apps-pywebview-webpage/scripts/webpage.py`.

Assets: `skills/assets/squad-apps-pywebview-webpage/assets/.gitkeep`, `skills/assets/squad-apps-pywebview-webpage/assets/example/README.md`, `skills/assets/squad-apps-pywebview-webpage/assets/example/app.py`, `skills/assets/squad-apps-pywebview-webpage/assets/example/index.html`.

Execution: `output-folder`, timeout 120 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: pywebview web page
description: Builds a desktop window that shows a web page with the given text, from a tested pywebview example, and checks the page really shows it.
scripts: [scripts/webpage.py]
timeout_s: 120
works_in: output-folder
---
# pywebview web page

## How it works
The skill holds a tested example in `assets/example/`:
- `index.html`: the page, with the text as its heading;
- `app.py`: opens `index.html` in a pywebview window;
- `README.md`: how to run it.

The agent writes no HTML or Python: it gives one value, the text the page must show. The commands work in
the run's project folder itself (`works_in: output-folder`). They need the project started
(`project.json`, the project-setup skill). `check_webpage` also needs pywebview in `.venv` (the
pywebview-install skill).

- `build_webpage(text, overwrite)` fills the example with the project name from `project.json` and the
  text, and writes `index.html`, `app.py` and `README.md` in the project folder. The text is HTML-escaped,
  so it always shows as written. It records the text as `page_text` in `project.json`.
  - **The text:** the exact words the page must show, 1 to 200 characters on one line, for example
    `Hello World`.
  - **Existing files:** a file that already holds the same content is left as it is. A file with other
    content is replaced only when `overwrite` is "yes".
  - **PASS:** the line names the files and the text.
  - **BLOCKED:** no `project.json`, an empty or too long text, or files with other content.
- `check_webpage()` checks the page in a real pywebview window, hidden from view:
  1. `app.py` compiles and imports with the project's own Python;
  2. the window opens the page `app.py` opens, which is `index.html`;
  3. the text the page shows contains `page_text` from `project.json`.
  - **PASS:** the line quotes the text the page shows.
  - **BLOCKED:** the first check that failed, with the reason.

To open the app, run `.venv\Scripts\python app.py` in the project folder on Windows, or
`.venv/bin/python app.py` on macOS and Linux.

## For the agent
Run build_webpage with the exact words your task says the page must show as text, and nothing else.
Report the RESULT line exactly as printed. If it is BLOCKED, reply BLOCKED with that line.
