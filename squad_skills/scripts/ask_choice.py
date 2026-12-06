"""Ask the user one question with a fixed set of answers, in a small window: one radio button per option,
then OK (or Cancel).

Run as its own process by the host, so the window never shares a thread with the server:

    python ask_choice.py --title "Web Style Selector asks" --question "What kind of page should the squad build?" \
        --option dashboard --option storybook --option landing

It prints one JSON line: {"status": "chosen", "answer": "<one of the options>"}, {"status": "cancelled"}
(the window was closed) or {"status": "error", "message": "..."}. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--title", default="A question for you")
    parser.add_argument("--question", default="Choose one:")
    parser.add_argument("--option", action="append", default=[])
    parser.add_argument("--initial", default="")
    args = parser.parse_args(argv)
    if len(args.option) < 2:
        print(json.dumps({"status": "error", "message": "A choice needs at least two options."}))
        return 1
    answer: dict = {"status": "cancelled"}
    try:
        import tkinter as tk

        root = tk.Tk()
        root.title(args.title)
        root.attributes("-topmost", True)
        root.resizable(False, False)
        frame = tk.Frame(root, padx=18, pady=14)
        frame.pack(fill=tk.BOTH, expand=True)
        tk.Label(frame, text=args.question, justify="left", wraplength=460, anchor="w",
                 font=("Segoe UI", 11, "bold")).pack(fill=tk.X, pady=(0, 8))
        picked = tk.StringVar(value=args.initial if args.initial in args.option else "")
        for option in args.option:
            tk.Radiobutton(frame, text=option, value=option, variable=picked, anchor="w",
                           font=("Segoe UI", 10)).pack(fill=tk.X)
        message = tk.Label(frame, text="", fg="#b00020", anchor="w")
        message.pack(fill=tk.X, pady=(6, 0))

        def ok() -> None:
            if picked.get() not in args.option:
                message.config(text="Choose one of the options first.")
                return
            answer.update(status="chosen", answer=picked.get())
            root.destroy()

        buttons = tk.Frame(frame)
        buttons.pack(fill=tk.X, pady=(10, 0))
        tk.Button(buttons, text="OK", default="active", width=10, command=ok).pack(side=tk.RIGHT)
        tk.Button(buttons, text="Cancel", command=root.destroy).pack(side=tk.RIGHT, padx=(0, 6))
        root.bind("<Return>", lambda _event: ok())
        root.bind("<Escape>", lambda _event: root.destroy())
        root.mainloop()
    except Exception as exc:  # no display, no Tk: the host reports it
        print(json.dumps({"status": "error", "message": f"The question window could not open: {exc}"}))
        return 1
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
