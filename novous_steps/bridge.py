"""The bridge between a micro agent (a small LLM) and Python.

The micro agent only ever sends one of two JSON messages, each forced by a JSON schema:

    {"tool": "<name>", "args": {...}}          run this tool with these arguments
    {"answer": "...", "quotes": ["...", ...]}  my answer, and the exact words of the result it rests on

Python answers with one message shape:

    {"status": "pass" | "fail", "problems": [...], "result": "<the tool output, capped>"}

run_micro_tool() runs the whole exchange: ask for a tool call, check the input against the tool's
docstring, call the tool, check the output against the documented shape, ask for the answer, check
its quotes against the real output. A failed check sends its problems back and the micro agent tries
again, up to the policy's attempts; then the run ends with the policy's on_exhausted status.
"""
from __future__ import annotations

import json
from typing import Any

from . import checks
from .contract import ERROR, PASS, POLICY, Ask, BridgeRun, CallTool, StepInput, StepOutput, ToolCall, ToolSpec, Verdict

RESULT_CHARS = 6000

SYSTEM = ("You are a micro agent: you do one small task with one tool call and answer from the tool's result only. "
          "Reply with JSON only, in exactly the shape asked for.")


def call_schema(specs: dict[str, ToolSpec]) -> dict[str, Any]:
    return {"type": "object", "required": ["tool", "args"], "properties": {
        "tool": {"type": "string", "enum": sorted(specs)},
        "args": {"type": "object"}}}


ANSWER_SCHEMA = {"type": "object", "required": ["answer", "quotes"], "properties": {
    "answer": {"type": "string"},
    "quotes": {"type": "array", "items": {"type": "string"}}}}


def tool_lines(specs: dict[str, ToolSpec]) -> str:
    lines = []
    for spec in specs.values():
        args = []
        for name, info in spec.params.items():
            note = "required" if info.get("required") else "optional"
            if info.get("choices"):
                note += f", one of: {', '.join(info['choices'])}"
            args.append(f"{name} ({note})")
        lines.append(f"- {spec.name}: {spec.summary} Arguments: {'; '.join(args) or 'none'}.")
    return "\n".join(lines)


def reply(status: str, problems: list[str], result: str = "") -> str:
    """Python's one message shape back to the micro agent."""
    capped = result[:RESULT_CHARS] + ("…" if len(result) > RESULT_CHARS else "")
    return json.dumps({"status": status, "problems": problems, "result": capped}, ensure_ascii=False)


def run_micro_tool(task: str, specs: dict[str, ToolSpec], ask: Ask, call_tool: CallTool,
                   policy: dict[str, Any] | None = None, system: str = SYSTEM) -> BridgeRun:
    """``system``: the micro agent's own prompt (the micro_agents component passes a definition's)."""
    policy = {**POLICY, **(policy or {})}
    attempts = max(1, int(policy["attempts"]))
    run = BridgeRun(Verdict())
    messages = [{"role": "system", "content": system or SYSTEM},
                {"role": "user", "content": f"Task: {task}\n\nTools:\n{tool_lines(specs)}\n\n"
                                            'Reply with {"tool": "<name>", "args": {...}} to run one tool.'}]

    def note(step: str, attempt: int, **data: Any) -> None:
        run.trace.append({"step": step, "attempt": attempt, **data})

    shown = 0  # messages already shown in the trace: each ask shows only what is new since the last reply

    def ask_json(step: str, attempt: int, schema: dict[str, Any]) -> dict[str, Any] | None:
        nonlocal shown
        sent = [dict(message) for message in messages[shown:]]
        try:
            data = ask(messages, schema)
        except ValueError as exc:
            note(step, attempt, sent=sent, error=f"not valid JSON: {exc}")
            shown = len(messages)
            return None
        messages.append({"role": "assistant", "content": json.dumps(data, ensure_ascii=False)})
        shown = len(messages)
        note(step, attempt, sent=sent, reply=data)
        return data

    def send_back(problems: list[str], result: str = "", then: str = "") -> None:
        messages.append({"role": "user", "content": reply("fail", problems, result) + (f"\n\n{then}" if then else "")})

    def give_up(problems: list[str], attempt: int) -> BridgeRun:
        run.verdict = Verdict(policy["on_exhausted"], problems, attempt)
        return run

    # 1-4: the tool call, its input and its output.
    problems: list[str] = []
    output = ""
    for attempt in range(1, attempts + 1):
        data = ask_json("ask_call", attempt, call_schema(specs))
        if data is None:
            problems = ["Your reply was not valid JSON."]
            send_back(problems, then='Reply with {"tool": "<name>", "args": {...}}.')
            continue
        tool, args = str(data.get("tool") or ""), data.get("args")
        verdict = checks.check_input(specs.get(tool), args, tool)
        note("check_input", attempt, status=verdict.status, problems=verdict.problems)
        if not verdict.ok:
            problems = verdict.problems
            send_back(problems, then="Fix the tool call.")
            continue
        try:
            output = str(call_tool(tool, args))
            run.call = ToolCall(tool, args, output)
            note("call_tool", attempt, tool=tool, args=args, output=output[:RESULT_CHARS])
        except Exception as exc:
            run.call = ToolCall(tool, args, error=str(exc))
            note("call_tool", attempt, tool=tool, args=args, error=str(exc))
            problems = [f"{tool} failed: {exc}"]
            send_back(problems, then="Try the call again, with other arguments if they caused it.")
            continue
        verdict = checks.check_output(specs[tool], output)
        note("check_output", attempt, status=verdict.status, problems=verdict.problems)
        if not verdict.ok:
            problems = verdict.problems
            send_back(problems, output, then="Try the call again with other arguments, such as a broader query.")
            continue
        break
    else:
        return give_up(problems, attempts)

    # 5-6: the answer and its quotes against the real output.
    messages.append({"role": "user", "content": reply(PASS, [], output) + "\n\nAnswer the task from this result only. "
                     'Reply with {"answer": "...", "quotes": ["exact words from the result your answer rests on"]}.'})
    for attempt in range(1, attempts + 1):
        data = ask_json("ask_answer", attempt, ANSWER_SCHEMA)
        if data is None:
            problems = ["Your reply was not valid JSON."]
            send_back(problems, then='Reply with {"answer": "...", "quotes": [...]}.')
            continue
        run.answer = str(data.get("answer") or "")
        run.quotes = [str(q) for q in data.get("quotes") or []] if isinstance(data.get("quotes"), list) else []
        verdict = checks.check_claims(run.answer, run.quotes, output)
        note("check_claims", attempt, status=verdict.status, problems=verdict.problems)
        if not verdict.ok:
            problems = verdict.problems
            send_back(problems, then="Answer again, quoting only exact words from the result.")
            continue
        run.verdict = Verdict(PASS, [], attempt)
        return run
    return give_up(problems, attempts)


def run_step(step: Any, step_input: StepInput, policy: dict[str, Any] | None = None) -> StepOutput:
    """A Python pipeline step under the policy: an exception is retried; after the last attempt the
    step reports an error instead of raising. A failed result (ok False) is not retried: that is the
    work failing, and the squad's own loop sends it back."""
    policy = {**POLICY, **(policy or {})}
    attempts = max(1, int(policy["attempts"]))
    last: Exception | None = None
    for _ in range(attempts):
        try:
            return step.run(step_input)
        except Exception as exc:
            last = exc
    return StepOutput(False, f"The {step.NAME} step stopped with an error after {attempts} attempt"
                             f"{'s' if attempts != 1 else ''}: {last}", error=policy["on_exhausted"] == ERROR)
