"""Ask the user where a run's output should be saved: a folder window on top of other windows.

Run as its own process by the host, so the window never shares a thread with the server:

    python pick_folder.py --title "Where should My squad save this run's output?" --initial "E:\\Projects"

It prints one JSON line: {"status": "chosen", "folder": "..."}, {"status": "cancelled"} or
{"status": "error", "message": "..."}. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--title", default="Where should this run's output be saved?")
    parser.add_argument("--initial", default="")
    args = parser.parse_args(argv)
    initial = args.initial if args.initial and Path(args.initial).is_dir() else None
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        root.update()
        folder = filedialog.askdirectory(parent=root, title=args.title, initialdir=initial, mustexist=False)
        root.destroy()
    except Exception as exc:  # no display, no Tk: the host reports it
        print(json.dumps({"status": "error", "message": f"The folder window could not open: {exc}"}))
        return 1
    if not folder:
        print(json.dumps({"status": "cancelled"}))
        return 0
    print(json.dumps({"status": "chosen", "folder": str(Path(folder).resolve())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
