"""The one module Novous imports from this component.

Pipeline steps:
    STEPS, get(id), ids_of_kind(kind), run_step(id, StepInput), source_files(id)
Tool checks and the micro agent bridge:
    tool_spec(name, doc, params), check_tool_call(spec, args, output, answer, quotes), run_micro_tool(...),
    check_expectations(expect, status, tool, args, answer)   a run against its test condition
Data and policy:
    StepInput, StepOutput, ToolResult, ToolSpec, Verdict, BridgeRun, POLICY

The host gives the component what it needs (a model call, a tool call, a tool's docstring and
signature, the run's tool results); the component never calls back into Novous.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import ModuleType
from typing import Any, Iterable

from . import bridge, checks
from .contract import POLICY, BridgeRun, StepInput, StepOutput, ToolCall, ToolResult, ToolSpec, Verdict
from .steps import build_references, check_citations
from .toolspec import spec_from

PACKAGE_DIR = Path(__file__).resolve().parent
STEPS: dict[str, ModuleType] = {module.STEP_ID: module for module in (build_references, check_citations)}

__all__ = ["POLICY", "STEPS", "BridgeRun", "StepInput", "StepOutput", "ToolCall", "ToolResult", "ToolSpec", "Verdict",
           "check_claims", "check_expectations", "citable_sources", "citation_problems", "check_tool_call", "evidence_text", "get", "new_facts", "normalise", "ids_of_kind", "run_micro_tool", "run_step", "source_files", "tool_spec"]


# --- Pipeline steps -----------------------------------------------------------------------------

def get(step_id: str) -> ModuleType | None:
    return STEPS.get(str(step_id or ""))


def ids_of_kind(kind: str) -> tuple[str, ...]:
    return tuple(step_id for step_id, module in STEPS.items() if module.KIND == kind)


def run_step(step_id: str, step_input: StepInput, policy: dict[str, Any] | None = None) -> StepOutput:
    """Run a pipeline step under the error policy (see contract.POLICY)."""
    step = get(step_id)
    if step is None:
        return StepOutput(False, f"There is no Novous step '{step_id}'.", error=True)
    return bridge.run_step(step, step_input, policy)


def _local_imports(path: Path) -> list[Path]:
    """The package files a module imports with relative imports, in order."""
    found: list[Path] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not (isinstance(node, ast.ImportFrom) and node.level):
            continue
        base = path.parent
        for _ in range(node.level - 1):
            base = base.parent
        names = [node.module] if node.module else [alias.name for alias in node.names]
        for name in names:
            target = base.joinpath(*name.split("."))
            found.append(target.with_suffix(".py") if not target.is_dir() else target / "__init__.py")
    return list(dict.fromkeys(found))


def source_files(step_id: str) -> list[Path]:
    """The step's module first, then every package module it relies on, each once."""
    module = get(step_id)
    if module is None:
        return []
    ordered: list[Path] = []
    pending = [Path(module.__file__).resolve()]
    while pending:
        path = pending.pop(0)
        if path in ordered or not path.is_file() or not path.is_relative_to(PACKAGE_DIR):
            continue
        ordered.append(path)
        pending.extend(_local_imports(path))
    return ordered


# --- Tool checks and the micro agent bridge -----------------------------------------------------

def tool_spec(name: str, doc: str, params: Iterable[tuple[str, bool]]) -> ToolSpec:
    """What a tool promises, from its docstring and its (parameter, required) pairs."""
    return spec_from(name, doc, params)


def check_tool_call(spec: ToolSpec, args: dict[str, Any], output: str, answer: str = "",
                    quotes: list[str] | None = None) -> Verdict:
    """All three checks on one tool call that already ran; the first failing check's problems."""
    for verdict in (checks.check_input(spec, args, spec.name), checks.check_output(spec, output)):
        if not verdict.ok:
            return verdict
    if answer or quotes:
        return checks.check_claims(answer, quotes or [], output)
    return Verdict()


run_micro_tool = bridge.run_micro_tool
check_expectations = checks.check_expectations
check_claims = checks.check_claims          # quotes, links and numbers against evidence text
check_input = checks.check_input
check_output = checks.check_output
new_facts = checks.new_facts                # links and numbers a text adds that its sources lack
normalise = checks.normalise                # case, accents, quotes and spacing folded, for comparing
evidence_text = checks.evidence_text        # a tool output as plain text (JSON values joined)


def citation_problems(text: str, tool_results: Iterable[ToolResult]) -> tuple[list[str], int]:
    """Check citations' rules on a text: (problems, references checked), against the tool results
    (squad notepad reads left out)."""
    from .steps import check_citations as step

    evidence = step.evidence_text(StepInput(tool_results=tuple(tool_results)))
    return step.citation_problems(text, evidence)


def citable_sources(tool_results: Iterable[ToolResult]) -> list[dict[str, str]]:
    """The sources the tools returned (factual_lookup and scrape_urls), each with the exact in-text
    citation to use and its APA 7 reference, as Build references makes them."""
    from .steps import citations

    return [{"citation": source.citation, "reference": citations.reference(source), "title": source.title,
             "url": getattr(source, "url", "")} for source in citations.collect_sources(tuple(tool_results))]
