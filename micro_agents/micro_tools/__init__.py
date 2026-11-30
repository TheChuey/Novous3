"""Micro tools: deterministic Python checks that only micro agents get, one module per category.

Every tool is a self-contained function shaped like any Novous tool: string arguments, a docstring
with its summary, argument choices and "Returns JSON: {...}" shape, and JSON text back. Its first
argument, ``ctx`` (contract.ToolContext: the run's evidence), is given by the host and never shown
to the model. Each module lists its tools in ``TOOLS`` as (function, auto_args), where auto_args(item)
gives the arguments Python fills when the tool runs by itself (``always_run``), or None when it
cannot.
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from novous_steps import interface as steps

from . import citations, code_checks, evidence, text, tool_calls

MODULES = (tool_calls, evidence, citations, code_checks, text)
CATEGORIES = tuple(module.CATEGORY for module in MODULES)


@dataclass(frozen=True)
class MicroTool:
    name: str
    category: str
    function: Callable[..., str]
    params: tuple[tuple[str, bool], ...]          # (name, required) the model passes; ctx left out
    auto_args: Callable[[Any], dict | None] | None  # None: it cannot run by itself
    module: Any

    @property
    def can_auto_run(self) -> bool:
        return self.auto_args is not None


def _params(function: Callable[..., str]) -> tuple[tuple[str, bool], ...]:
    found = list(inspect.signature(function).parameters.items())[1:]  # without ctx
    return tuple((name, param.default is inspect.Parameter.empty) for name, param in found)


TOOLS: dict[str, MicroTool] = {
    function.__name__: MicroTool(function.__name__, module.CATEGORY, function, _params(function), auto, module)
    for module in MODULES for function, auto in module.TOOLS
}


def spec_of(name: str) -> Any:
    """A micro tool's ToolSpec, read from its docstring like any tool's."""
    tool = TOOLS.get(name)
    return steps.tool_spec(name, inspect.getdoc(tool.function) or "", tool.params) if tool else None


def call(name: str, args: dict[str, Any], ctx: Any) -> str:
    """Run a micro tool with the run's evidence (``ctx``) and the model's (or Python's) arguments."""
    tool = TOOLS[name]
    allowed = {param for param, _ in tool.params}
    return tool.function(ctx, **{key: value for key, value in dict(args or {}).items() if key in allowed})


def signature(name: str) -> str:
    tool = TOOLS[name]
    return f"{name}({', '.join(p if required else f'{p}=…' for p, required in tool.params)})"


def source(name: str) -> list[dict[str, str]]:
    """For "View Python code": the tool's own function first, then its whole category module."""
    tool = TOOLS[name]
    lines, start = inspect.getsourcelines(tool.function)
    path = Path(inspect.getsourcefile(tool.function))
    return [{"path": f"{path.name} · {name} (line {start})", "code": "".join(lines)},
            {"path": path.name, "code": path.read_text(encoding="utf-8")}]
