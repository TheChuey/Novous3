# {{name}}: opens index.html in a pywebview window.
# Run it with the project's own Python, in this folder:
#   Windows:          .venv\Scripts\python app.py
#   macOS and Linux:  .venv/bin/python app.py
from pathlib import Path

import webview

PAGE = Path(__file__).resolve().with_name("index.html")


def main():
    webview.create_window("{{name}}", PAGE.as_uri(), width=800, height=600)
    webview.start()


if __name__ == "__main__":
    main()
