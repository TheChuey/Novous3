# {{name}}

A desktop window, made with pywebview, that shows the page `index.html`. The page says:

> {{text}}

## Run it
In this folder, with the project's own Python:
- Windows: `.venv\Scripts\python app.py`
- macOS and Linux: `.venv/bin/python app.py`

## Files
- `index.html`: the page.
- `app.py`: opens `index.html` in a pywebview window.
- `requirements.txt`: the packages the project needs. Install them into `.venv` with
  `.venv\Scripts\python -m pip install -r requirements.txt`.
- `project.json`: the project's name and the text the page shows.
