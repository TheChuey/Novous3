"""Ask the user where to save a project, check the folder, and confirm: type it (or Browse…), Check, then
"Create here" (a new folder) or "Use this folder" (one that exists). Nothing is created by this window.

Run as its own process by the host, so the window never shares a thread with the server:

    python choose_destination.py --title "Where should the squad save this project?" \
        --prompt "..." --initial "E:\\Projects\\MyWebApp" --forbidden "E:\\NovousV3_claude"

It prints one JSON line: {"status": "chosen", "folder": "...", "exists": true|false} (the checks passed and the
user confirmed), {"status": "cancelled"} (the window was closed) or {"status": "error", "message": "..."}.
The checks are squad_skills/destination.py, loaded by its path, so the host repeats exactly the same ones.
Standard library only.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

DESTINATION = Path(__file__).resolve().parents[1] / "destination.py"


def _checker():
    spec = importlib.util.spec_from_file_location("novous_destination", DESTINATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check_destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--title", default="Where should this project be saved?")
    parser.add_argument("--prompt", default="The folder for this project. Check it, then create it here or use it.")
    parser.add_argument("--initial", default="")
    parser.add_argument("--forbidden", action="append", default=[])
    args = parser.parse_args(argv)
    answer: dict = {"status": "cancelled"}
    try:
        check_destination = _checker()
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.title(args.title)
        root.attributes("-topmost", True)
        root.resizable(True, False)
        frame = tk.Frame(root, padx=16, pady=14)
        frame.pack(fill=tk.BOTH, expand=True)
        tk.Label(frame, text=args.prompt, justify="left", wraplength=600, anchor="w").pack(fill=tk.X)
        row = tk.Frame(frame)
        row.pack(fill=tk.X, pady=(8, 4))
        path = tk.StringVar(value=args.initial)
        entry = tk.Entry(row, textvariable=path, width=72)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        report = tk.Label(frame, text="Choose Check to test this folder.", justify="left", anchor="w",
                          wraplength=600, font=("Segoe UI", 10))
        report.pack(fill=tk.X, pady=(6, 0))
        state: dict = {"checked": None}

        def browse() -> None:
            start = path.get().strip()
            chosen = filedialog.askdirectory(parent=root, title=args.title,
                                             initialdir=start if start and Path(start).is_dir() else None)
            if chosen:
                path.set(str(Path(chosen)))
                check()

        def check() -> None:
            result = check_destination(path.get(), args.forbidden)
            state["checked"] = result if result["ok"] else None
            report.config(text="\n".join(result["lines"]), fg="#1b5e20" if result["ok"] else "#b00020")
            confirm.config(state=tk.NORMAL if result["ok"] else tk.DISABLED,
                           text="Use this folder" if result["exists"] else "Create here")

        def changed(*_args) -> None:
            if state["checked"] is not None:
                state["checked"] = None
                confirm.config(state=tk.DISABLED)
                report.config(text="Choose Check to test this folder.", fg="black")

        def use() -> None:
            result = state["checked"]
            if result is None:
                check()
                return
            answer.update(status="chosen", folder=result["folder"], exists=bool(result["exists"]))
            root.destroy()

        path.trace_add("write", changed)
        tk.Button(row, text="Browse…", command=browse).pack(side=tk.LEFT, padx=(6, 0))
        buttons = tk.Frame(frame)
        buttons.pack(fill=tk.X, pady=(10, 0))
        confirm = tk.Button(buttons, text="Create here", default="active", state=tk.DISABLED, command=use)
        confirm.pack(side=tk.RIGHT)
        tk.Button(buttons, text="Check", command=check).pack(side=tk.RIGHT, padx=(0, 6))
        tk.Button(buttons, text="Cancel", command=root.destroy).pack(side=tk.LEFT)
        root.bind("<Return>", lambda _event: use())
        root.bind("<Escape>", lambda _event: root.destroy())
        root.after(100, lambda: (entry.focus_set(), entry.icursor(tk.END)))
        if args.initial.strip():
            root.after(150, check)
        root.mainloop()
    except Exception as exc:  # no display, no Tk: the host reports it
        print(json.dumps({"status": "error", "message": f"The project folder window could not open: {exc}"}))
        return 1
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
