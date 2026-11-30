"""Code: catch Python that does not parse, imports modules that do not exist, or uses names that
were never defined.

Each tool is one self-contained function: ``ctx`` (the run's evidence, given by the host and never
shown to the model) plus string arguments, returning JSON text. Standard library only; the code is
read, never run.
"""
from __future__ import annotations

import ast
import builtins
import importlib.util
import json

CATEGORY = "Code"


def check_python_syntax(ctx, code: str) -> str:
    """Check that Python code parses, and say where it does not.

    code: the Python source. It is parsed, never run. Returns JSON:
    {ok, errors: [{line, column, message}], error?}.
    """
    code = str(code or "")
    out = {"ok": False, "errors": []}
    if not code.strip():
        out["error"] = "Give the code to check."
        return json.dumps(out, ensure_ascii=False)
    try:
        ast.parse(code)
        out["ok"] = True
    except SyntaxError as exc:
        out["errors"].append({"line": exc.lineno or 0, "column": exc.offset or 0, "message": exc.msg})
    return json.dumps(out, ensure_ascii=False)


def check_imports(ctx, code: str) -> str:
    """Check that every module Python code imports can be found in this environment.

    code: the Python source. Only top-level module names are looked up (nothing is imported or run).
    Returns JSON: {imports: [{module, found}], error?}.
    """
    code = str(code or "")
    out = {"imports": []}
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        out["error"] = f"The code does not parse (line {exc.lineno}): {exc.msg}"
        return json.dumps(out, ensure_ascii=False)
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.append(node.module.split(".")[0])
    for name in dict.fromkeys(names):
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        out["imports"].append({"module": name, "found": found})
    return json.dumps(out, ensure_ascii=False)


def list_undefined_names(ctx, code: str) -> str:
    """List names Python code uses but never defines, imports or gets from builtins.

    code: the Python source. Read with the ast module; names defined anywhere in the code count as
    defined (a simple, whole-file check). Returns JSON: {undefined: [{name, line}], error?}.
    """
    code = str(code or "")
    out = {"undefined": []}
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        out["error"] = f"The code does not parse (line {exc.lineno}): {exc.msg}"
        return json.dumps(out, ensure_ascii=False)
    defined = set(dir(builtins)) | {"__name__", "__file__", "__doc__"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            defined.add(node.id)
        elif isinstance(node, ast.arg):
            defined.add(node.arg)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            defined.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            defined.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            defined.update(node.names)
    seen = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in defined and node.id not in seen:
            seen.add(node.id)
            out["undefined"].append({"name": node.id, "line": node.lineno})
    out["undefined"].sort(key=lambda entry: entry["line"])
    return json.dumps(out, ensure_ascii=False)


TOOLS = [
    (check_python_syntax, lambda item: {"code": item.text} if item.text.strip() else None),
    (check_imports, lambda item: {"code": item.text} if item.text.strip() else None),
    (list_undefined_names, lambda item: {"code": item.text} if item.text.strip() else None),
]
