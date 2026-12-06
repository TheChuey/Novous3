"""Ask the user for a folder path in a small window: type it (or Browse…), then "Use this path" or "No assets"
(--none-label changes that button, for example to "No content").

Run as its own process by the host, so the window never shares a thread with the server:

    python ask_path.py --title "Assets for My squad" --prompt "Folder with the assets..." --initial "E:\\Projects\\site"

It prints one JSON line: {"status": "chosen", "path": "..."}, {"status": "none"} (the user chose to go
without), {"status": "cancelled"} (the window was closed) or {"status": "error", "message": "..."}.
A typed path must be an existing folder; the window says so and waits otherwise. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--title", default="Assets for this run")
    parser.add_argument("--prompt", default="Folder with the assets the agents can use (leave empty for none):")
    parser.add_argument("--initial", default="")
    parser.add_argument("--none-label", default="No assets", help="the button for going without a folder")
    args = parser.parse_args(argv)
    answer: dict[str, str] = {"status": "cancelled"}
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.title(args.title)
        root.attributes("-topmost", True)
        root.resizable(True, False)
        frame = tk.Frame(root, padx=16, pady=14)
        frame.pack(fill=tk.BOTH, expand=True)
        tk.Label(frame, text=args.prompt, justify="left", wraplength=560, anchor="w").pack(fill=tk.X)
        row = tk.Frame(frame)
        row.pack(fill=tk.X, pady=(8, 4))
        path = tk.StringVar(value=args.initial)
        entry = tk.Entry(row, textvariable=path, width=70)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        message = tk.Label(frame, text="", fg="#b00020", anchor="w", justify="left", wraplength=560)
        message.pack(fill=tk.X)

        def browse() -> None:
            start = path.get().strip()
            chosen = filedialog.askdirectory(parent=root, title=args.title,
                                             initialdir=start if start and Path(start).is_dir() else None)
            if chosen:
                path.set(str(Path(chosen)))

        def use() -> None:
            text = path.get().strip().strip('"')
            if not text:
                answer.update(status="none")
                root.destroy()
            elif not Path(text).is_dir():
                message.config(text=f"There is no folder {text!r}. Type an existing folder, Browse…, or choose {args.none_label}.")
            else:
                answer.update(status="chosen", path=str(Path(text).resolve()))
                root.destroy()

        def none() -> None:
            answer.update(status="none")
            root.destroy()

        tk.Button(row, text="Browse…", command=browse).pack(side=tk.LEFT, padx=(6, 0))
        buttons = tk.Frame(frame)
        buttons.pack(fill=tk.X, pady=(8, 0))
        tk.Button(buttons, text="Use this path", default="active", command=use).pack(side=tk.RIGHT)
        tk.Button(buttons, text=args.none_label, command=none).pack(side=tk.RIGHT, padx=(0, 6))
        root.bind("<Return>", lambda _event: use())
        root.bind("<Escape>", lambda _event: root.destroy())
        root.after(100, lambda: (entry.focus_set(), entry.icursor(tk.END)))
        root.mainloop()
    except Exception as exc:  # no display, no Tk: the host reports it
        print(json.dumps({"status": "error", "message": f"The path window could not open: {exc}"}))
        return 1
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
