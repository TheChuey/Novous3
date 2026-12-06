"""Running micro agents: split the input into items, ask the model one item at a time, check every
answer in Python, and combine a group (a sub-agent's micro agents) or a pair (for the Lead) run in
parallel.

Every answer is checked before it counts:
- checker: a pass or fail must quote exact words of the item or its evidence; links and numbers in
  its reason must be there too;
- editor: the new text may not add links or numbers that the item and its evidence lack;
- finder: runs through the novous_steps bridge (tool input, output and claims checks).
A failed check is sent back to the micro agent; after the policy's attempts the item ends in error
(or fail, if the policy says so).

A micro agent with skill commands (a worker, or a checker that is a tester) first runs them: the model
writes each run_skill call, Python checks it is that command and has the host run it, and the command's
own RESULT line decides. In a group, workers run first, one at a time, and the others see what they ran.
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable

from novous_steps import interface as steps

from .contract import ERROR, FAIL, PASS, UNCLEAR, GroupResult, MicroAgentDef, MicroHost, MicroItem, MicroResult, PairResult
from .micro_tools import TOOLS as MICRO_TOOLS
from .micro_tools import spec_of as micro_tool_spec
from .prompt import ANSWER_SCHEMAS, answer_shape, build_prompt, command_message, command_prompt, item_message

ITEM_CHARS = 4000
WORK_CHARS = 6000
REFERENCES_RE = re.compile(r"(?im)^[ \t#*]*(references|reference list|works cited|bibliography)[ \t*:]*$")
# A sentence ends at . ! or ? and a space, but not after "et al." or an initial ("J. Smith").
SENTENCE_RE = re.compile(r"(?<!\bal\.)(?<!\b[A-Z]\.)(?<=[.!?])\s+")
FENCE_RE = re.compile(r"```[\w+-]*\n(.*?)```", re.DOTALL)
WORKER_FLAT_TOOLS = frozenset({"read_skill_toc", "read_skill_doc", "list_skill_assets", "write_python_file"})


def _cap(text: str, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "…"


def _states_a_fact(sentence: str) -> bool:
    words = sentence.split()
    return (bool(re.search(r"\d", sentence)) or '"' in sentence or "“" in sentence
            or any(word[:1].isupper() for word in words[1:]))


# --- Items ----------------------------------------------------------------------------------------

def split_items(defn: MicroAgentDef, work: str, task: str = "", tool_results: Iterable[tuple[str, str]] = (),
                known_tools: Iterable[str] = ()) -> list[MicroItem]:
    """What a micro agent looks at, one item at a time, by its ``input`` kind."""
    work = str(work or "")
    limit = defn.max_items
    if defn.input == "task":
        return [MicroItem("the task", _cap(task or work, ITEM_CHARS))]
    if defn.input == "work":
        return [MicroItem("the result", _cap(work, WORK_CHARS))]
    if defn.input == "code":
        blocks = [block.strip() for block in FENCE_RE.findall(work) if block.strip()]
        if not blocks and re.search(r"^\s*(def |class |function |import |const |let |#include)", work, re.M):
            blocks = [work.strip()]
        return [MicroItem(f"code block {n}", _cap(block, ITEM_CHARS)) for n, block in enumerate(blocks[:limit], 1)]
    if defn.input == "claims":
        body = REFERENCES_RE.split(work, maxsplit=1)[0]
        sentences = []
        for line in body.splitlines():
            line = line.strip()
            if not line or (line.isupper() and len(line) < 80):  # empty lines and headings
                continue
            sentences.extend(part.strip() for part in SENTENCE_RE.split(line))
        claims = [s for s in sentences if len(s) >= 25 and _states_a_fact(s)]
        return [MicroItem(f"claim {n}", _cap(claim, 600)) for n, claim in enumerate(claims[:limit], 1)]
    if defn.input == "tool_calls":
        results = [(tool, content) for tool, content in tool_results if "scratchpad" not in str(tool)]
        called = {tool for tool, _ in results}
        items = []
        # Decided by Python without the model: a tool the result names but that never ran this turn.
        for tool in sorted(set(known_tools)):
            if tool not in called and re.search(rf"\b{re.escape(tool)}\b", work):
                items.append(MicroItem(f"claimed {tool}", _cap(work, ITEM_CHARS), verdict=FAIL))
        for n, (tool, content) in enumerate(results, 1):
            items.append(MicroItem(f"{tool} result {n}", _cap(work, ITEM_CHARS), evidence=_cap(content, ITEM_CHARS)))
        return items[:limit]
    return []


# --- One micro agent ------------------------------------------------------------------------------

def _tool_schema(tools: list[str]) -> dict[str, Any]:
    return {"type": "object", "required": ["tool", "args"],
            "properties": {"tool": {"type": "string", "enum": tools}, "args": {"type": "object"}}}


def _micro_output_check(tool: str, spec: Any, output: str) -> Any:
    """The docstring output check; for a micro tool an empty list is a finding ("no links"), not a failure."""
    verdict = steps.check_output(spec, output)
    if tool in MICRO_TOOLS and verdict.problems:
        kept = [problem for problem in verdict.problems if "returned no results" not in problem]
        verdict = type(verdict)("pass" if not kept else verdict.status, kept, verdict.attempts)
    return verdict


def _fail_when_findings(defn: MicroAgentDef, tool: str, output: str) -> list[str]:
    """The definition's fail_when rules for this tool that its output meets: a field set to a non-empty
    list, text or true, e.g. 'check_claimed_tools found invented: run_python_code'."""
    rules = [rule.partition(".")[2] for rule in defn.fail_when if rule.partition(".")[0] == tool]
    if not rules:
        return []
    try:
        data = json.loads(output)
    except (json.JSONDecodeError, TypeError):
        return []
    found = []
    for key in rules:
        value = data.get(key) if isinstance(data, dict) else None
        if value:
            shown = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
            found.append(f"{tool} found {key}: {_cap(shown, 200)}")
    return found


def _reply(status: str, problems: list[str], then: str) -> str:
    return json.dumps({"status": status, "problems": problems}, ensure_ascii=False) + f"\n\n{then}"


def _answer_problems(defn: MicroAgentDef, data: dict[str, Any], item: MicroItem, sources: str) -> list[str]:
    if defn.role == "checker":
        verdict = data.get("verdict")
        if verdict not in (PASS, FAIL, UNCLEAR):
            return ['"verdict" must be pass, fail or unclear.']
        if verdict == UNCLEAR:
            return []
        quotes = [str(q) for q in data.get("quotes") or [] if str(q).strip()]
        if not quotes:
            where = "the Evidence (not the item)" if defn.quotes_from == "evidence" else "the item or evidence"
            return [f"Give at least one quote: the exact words of {where} your verdict rests on."]
        return steps.check_claims(str(data.get("reason") or ""), quotes, sources).problems
    if defn.role == "editor":
        text = str(data.get("text") or "").strip()
        if not text:
            return ['"text" is empty: return the whole item, edited.']
        return [f"{problem} Do not add facts while editing." for problem in steps.new_facts(text, sources, "the original or its evidence")]
    return []


def _run_item(defn: MicroAgentDef, item: MicroItem, host: MicroHost, system: str, specs: dict[str, Any],
              policy: dict[str, Any], task: str, trace: list[dict[str, Any]]) -> dict[str, Any]:
    """One item: an optional tool call for evidence, then the answer, each checked and retried."""
    attempts = max(1, int(policy["attempts"]))
    record: dict[str, Any] = {"label": item.label, "status": PASS, "reason": "", "quotes": [], "problems": [], "attempts": 0}

    def note(step: str, attempt: int, **data: Any) -> None:
        trace.append({"item": item.label, "step": step, "attempt": attempt, **data})

    if item.verdict:  # decided in Python
        record.update(status=item.verdict, reason="the result names this tool, but it was not called in this turn",
                      decided_by="python")
        note("python_decides", 0, status=item.verdict, reason=record["reason"])
        return record
    ask = host.ask_for(defn.model or host.default_model)
    evidence = item.evidence
    record["tools_used"] = []
    found: list[str] = []  # fail_when findings: Python fails the item, the model is not asked
    # 1. The micro tools that serve its job run every time, in Python, before it answers.
    for tool in defn.always_run:
        entry = MICRO_TOOLS.get(tool)
        args = entry.auto_args(item) if entry and entry.auto_args else None
        if args is None:
            note("python_runs_tool", 0, tool=tool, skipped="nothing in this item for it to check")
            continue
        try:
            output = str(host.call_tool(tool, args))
            verdict = _micro_output_check(tool, specs.get(tool) or micro_tool_spec(tool), output)
        except Exception as exc:
            note("python_runs_tool", 0, tool=tool, args=args, error=str(exc))
            record["tools_used"].append({"tool": tool, "by": "python", "ok": False})
            continue
        note("python_runs_tool", 0, tool=tool, args=args, output=_cap(output, ITEM_CHARS),
             status=verdict.status, problems=verdict.problems)
        record["tools_used"].append({"tool": tool, "by": "python", "ok": verdict.ok})
        evidence = "\n\n".join(part for part in (evidence, f"Tool result ({tool}, run by Python):\n{_cap(output, ITEM_CHARS)}") if part)
        found += _fail_when_findings(defn, tool, output)
    if found:
        record.update(status=FAIL, reason="; ".join(found), decided_by="python")
        note("python_decides", 0, status=FAIL, reason=record["reason"])
        return record
    model_tools = [tool for tool in defn.tools if tool not in defn.always_run]
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": item_message(defn, item.label, item.text, evidence, task)}]
    shown = 0

    def ask_json(step: str, attempt: int, schema: dict[str, Any]) -> dict[str, Any] | None:
        nonlocal shown
        sent = [dict(m) for m in messages[shown:]]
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

    problems: list[str] = []
    if model_tools:  # 2. one more piece of evidence with a tool it chooses
        messages[-1]["content"] = item_message(defn, item.label, item.text, evidence, task, then=(
            'First find evidence: reply with {"tool": "<name>", "args": {...}}.'))
        found = False
        for attempt in range(1, attempts + 1):
            data = ask_json("ask_tool", attempt, _tool_schema(model_tools))
            if data is None:
                problems = ["Your reply was not valid JSON."]
            else:
                tool, args = str(data.get("tool") or ""), data.get("args")
                spec = specs.get(tool)
                verdict = steps.check_input(spec, args, tool)
                note("check_input", attempt, status=verdict.status, problems=verdict.problems)
                problems = verdict.problems
                if verdict.ok:
                    try:
                        output = str(host.call_tool(tool, args))
                        note("call_tool", attempt, tool=tool, args=args, output=_cap(output, ITEM_CHARS))
                        verdict = _micro_output_check(tool, spec, output)
                        note("check_output", attempt, status=verdict.status, problems=verdict.problems)
                        problems = verdict.problems
                        record["tools_used"].append({"tool": tool, "by": "model", "ok": verdict.ok})
                        if verdict.ok:
                            evidence = "\n".join(part for part in (evidence, _cap(output, ITEM_CHARS)) if part)
                            found = True
                            break
                    except Exception as exc:
                        problems = [f"{tool} failed: {exc}"]
                        note("call_tool", attempt, tool=tool, args=args, error=str(exc))
            messages.append({"role": "user", "content": _reply(FAIL, problems, "Fix the tool call.")})
        if not found:
            record.update(status=policy["on_exhausted"], problems=problems, attempts=attempts,
                          reason="could not get evidence from its tool")
            return record
        messages.append({"role": "user", "content": f"Tool result (evidence):\n{_cap(evidence, ITEM_CHARS)}\n\n"
                                                    f"Now answer for the item. Reply with JSON only: {answer_shape(defn)}"})
    # Where quotes, links and numbers must come from: by default the item, its evidence and the task; with
    # quotes_from: evidence, only the evidence, so a checker's pass cannot rest on the sub-agent's own words.
    sources = (evidence if defn.role == "checker" and defn.quotes_from == "evidence"
               else "\n".join((item.text, evidence, task)))
    for attempt in range(1, attempts + 1):  # 3. the answer, checked
        data = ask_json("ask_answer", attempt, ANSWER_SCHEMAS[defn.role])
        problems = ["Your reply was not valid JSON."] if data is None else _answer_problems(defn, data, item, sources)
        note("check_answer", attempt, status=PASS if not problems else FAIL, problems=problems)
        record["attempts"] = attempt
        if not problems:
            if defn.role == "checker":
                record.update(status=data["verdict"], reason=str(data.get("reason") or ""),
                              quotes=[str(q) for q in data.get("quotes") or []])
            else:
                record.update(status=PASS, text=str(data["text"]).strip(),
                              changes=[str(c) for c in data.get("changes") or []])
            return record
        messages.append({"role": "user", "content": _reply(FAIL, problems, "Answer again, fixing exactly these problems.")})
    record.update(status=policy["on_exhausted"], problems=problems)
    return record


# --- Skill commands (a worker, or a checker that is a tester) ---------------------------------------------

def _skill_result(output: str) -> dict[str, Any]:
    try:
        data = json.loads(output)
    except (TypeError, json.JSONDecodeError):
        return {"status": "ERROR", "problem": "the skill call returned no JSON"}
    return data if isinstance(data, dict) else {"status": "ERROR", "problem": "the skill call returned no JSON object"}


def _ran(data: dict[str, Any]) -> bool:
    """The command ran: PASS, BLOCKED, or it started and then failed (a refused call did not run)."""
    return data.get("status") in ("PASS", "BLOCKED") or data.get("seconds") is not None


def _run_commands(defn: MicroAgentDef, host: MicroHost, task: str, work: str, policy: dict[str, Any],
                  result: MicroResult) -> tuple[dict[str, Any], str]:
    """Its commands, in order: the model writes each run_skill call, Python checks it is that command and has
    the host run it; a refused call is sent back (up to the policy's attempts). The status is decided in
    Python: pass only when every command printed PASS; it stops at the first one that did not.
    Returns (the item record, the commands' output as evidence)."""
    attempts = max(1, int(policy["attempts"]))
    record: dict[str, Any] = {"label": "its commands", "status": PASS, "reason": "", "quotes": [], "problems": [],
                              "attempts": 0, "decided_by": "python", "tools_used": []}
    lines: list[str] = []
    evidence: list[str] = []

    def note(step: str, attempt: int, **data: Any) -> None:
        result.trace.append({"item": record["label"], "step": step, "attempt": attempt, **data})

    try:
        ask = host.ask_for(defn.model or host.default_model)
        system = command_prompt(defn, host.skill_prompt(defn.skills, defn.commands))
    except Exception as exc:  # a host without skills
        record.update(status=ERROR, reason=f"its skills could not be loaded: {exc}")
        return record, ""
    for name in defn.commands:
        command = name.rpartition(":")[2].strip().removesuffix("()")
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": command_message(command, task, _cap(work, ITEM_CHARS), lines)}]
        data: dict[str, Any] | None = None
        problems: list[str] = []
        for attempt in range(1, attempts + 1):
            record["attempts"] += 1
            try:
                answer = ask(messages, ANSWER_SCHEMAS["worker"])
            except ValueError as exc:
                problems = [f"Your reply was not valid JSON: {exc}"]
                note("ask_call", attempt, error=problems[0])
                messages.append({"role": "user", "content": _reply(FAIL, problems, "Reply with JSON only.")})
                continue
            messages.append({"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)})
            asked = str(answer.get("command") or "").strip().removesuffix("()")
            if asked != command:
                problems = [f'Run your command "{command}" now, not "{asked or "nothing"}".']
                note("check_call", attempt, call=answer, problems=problems)
            else:
                try:
                    output = str(host.run_skill(defn.id, defn.skills, defn.commands, str(answer.get("script") or ""),
                                                command, answer.get("args") or {}))
                except Exception as exc:
                    output = json.dumps({"status": "ERROR", "problem": f"the host could not run it: {exc}"})
                found = _skill_result(output)
                note("run_skill", attempt, call=answer, output=_cap(output, ITEM_CHARS), status=found.get("status"))
                if _ran(found):
                    data = found
                    result.tool_results.append(("run_skill", output))
                    break
                problems = [str(found.get("problem") or "Novous refused the call.")]
            messages.append({"role": "user", "content": _reply(FAIL, problems, "Fix the call; reply with JSON only.")})
        record["tools_used"].append({"tool": f"run_skill {command}", "by": "model",
                                     "ok": bool(data) and data.get("status") == "PASS"})
        if data is None:
            record.update(status=FAIL, reason=f"it did not run {command}: {'; '.join(problems)}", problems=problems)
            return record, "\n\n".join(evidence)
        line = str(data.get("result") or "")
        shown = line or f"{command} -> {data.get('status')}: {data.get('problem') or 'no RESULT line'}"
        lines.append(shown)
        record["quotes"].append(shown)
        evidence.append(f"Tool result (run_skill {command}, run by Novous):\n{_cap(str(data.get('output') or shown), ITEM_CHARS)}")
        if data.get("status") != "PASS":
            record.update(status=FAIL, reason=shown)
            return record, "\n\n".join(evidence)
    record["reason"] = "; ".join(lines)
    return record, "\n\n".join(evidence)


def _run_worker_flat_tool(defn: MicroAgentDef, host: MicroHost, task: str, work: str, policy: dict[str, Any],
                          result: MicroResult) -> dict[str, Any]:
    tools = [name for name in defn.tools if name in WORKER_FLAT_TOOLS]
    record: dict[str, Any] = {"label": "its flat tool", "status": FAIL, "reason": "", "problems": [],
                              "attempts": 0, "decided_by": "python", "tools_used": []}
    specs = {name: host.tool_spec(name) for name in tools}
    messages = [{"role": "system", "content": build_prompt(defn, specs)},
                {"role": "user", "content": f"Task: {task}\nWork: {_cap(work, WORK_CHARS)}\n"
                 'Choose one of your flat tools and reply with {"tool": "<name>", "args": {...}}.'}]
    ask = host.ask_for(defn.model or host.default_model)
    for attempt in range(1, max(1, int(policy["attempts"])) + 1):
        record["attempts"] = attempt
        try:
            answer = ask(messages, _tool_schema(tools))
        except ValueError as exc:
            problems = [f"Your reply was not valid JSON: {exc}"]
        else:
            name, args = str(answer.get("tool") or ""), answer.get("args")
            if name not in tools:
                problems = [f"{name!r} is not one of your assigned flat tools."]
            else:
                verdict = steps.check_input(specs.get(name), args, name)
                problems = verdict.problems
                if verdict.ok:
                    try:
                        output = str(host.call_tool(name, args))
                        data = json.loads(output)
                    except (ValueError, TypeError, OSError) as exc:
                        problems = [f"{name} failed: {exc}"]
                    else:
                        result.tool_results.append((name, output))
                        result.trace.append({"item": record["label"], "step": "call_tool",
                                             "attempt": attempt, "tool": name, "args": args,
                                             "output": _cap(output, ITEM_CHARS)})
                        if isinstance(data, dict) and data.get("status") == "PASS":
                            verdict = _micro_output_check(name, specs.get(name), output)
                            problems = verdict.problems
                            if verdict.ok:
                                record.update(status=PASS, reason=f"{name} passed.",
                                              tools_used=[{"tool": name, "by": "model", "ok": True}])
                                return record
                        else:
                            problems = [str(data.get("problem") or f"{name} did not pass.")
                                        if isinstance(data, dict) else f"{name} returned no result object."]
        record["problems"] = problems
        messages.append({"role": "user", "content": _reply(FAIL, problems, "Fix the tool call.")})
    record["reason"] = "; ".join(record["problems"])
    return record


def run_micro(defn: MicroAgentDef, items: list[MicroItem], host: MicroHost, task: str = "",
              policy: dict[str, Any] | None = None) -> MicroResult:
    bind = getattr(host, "for_micro", None)
    if bind is not None:
        host = bind(defn)
    policy = {**steps.POLICY, **defn.policy, **(policy or {})}
    started = time.perf_counter()
    specs = {tool: host.tool_spec(tool) for tool in defn.tools}
    system = build_prompt(defn, specs)
    result = MicroResult(defn.id, defn.name, defn.role)
    if defn.commands:  # 0. a worker or a tester runs its skill commands first; Python reads their status
        record, ran = _run_commands(defn, host, task, items[0].text if items else "", policy, result)
        result.items.append(record)
        if defn.role == "worker" or record["status"] != PASS:
            if defn.role == "worker" and record["status"] == PASS and WORKER_FLAT_TOOLS.intersection(defn.tools):
                record = _run_worker_flat_tool(defn, host, task, items[0].text if items else "", policy, result)
                result.items.append(record)
            result.status = record["status"]
            result.seconds = round(time.perf_counter() - started, 1)
            return result
        items = [MicroItem(item.label, item.text, "\n\n".join(part for part in (ran, item.evidence) if part), item.verdict)
                 for item in items]
    if defn.role == "finder":
        ask = host.ask_for(defn.model or host.default_model)
        for item in items:
            run = steps.run_micro_tool(item.text, {t: s for t, s in specs.items() if s is not None}, ask,
                                       host.call_tool, policy, system=system)
            result.trace.extend({"item": item.label, **step} for step in run.trace)
            result.items.append({"label": item.label, "status": run.verdict.status, "reason": run.answer,
                                 "quotes": run.quotes, "problems": run.verdict.problems, "attempts": run.verdict.attempts})
            result.answer = run.answer
    else:
        for item in items:
            result.items.append(_run_item(defn, item, host, system, specs, policy, task, result.trace))
    statuses = [item["status"] for item in result.items]
    result.status = (FAIL if FAIL in statuses else ERROR if ERROR in statuses
                     else UNCLEAR if UNCLEAR in statuses else PASS)
    if defn.role == "editor" and defn.input == "work" and result.status == PASS and result.items:
        result.text = result.items[0].get("text")
    result.seconds = round(time.perf_counter() - started, 1)
    return result


# --- Groups (a sub-agent's micro agents) and pairs (for the Lead) ---------------------------------

def _parallel(defns: list[MicroAgentDef], work, host: MicroHost) -> list[MicroResult]:
    if not defns:
        return []
    with ThreadPoolExecutor(max_workers=min(4, len(defns))) as pool:
        return list(pool.map(work, defns))


def run_group(defns: list[MicroAgentDef], host: MicroHost, work: str, task: str = "",
              tool_results: Iterable[tuple[str, str]] = (), known_tools: Iterable[str] = ()) -> GroupResult:
    """A sub-agent's micro agents on its result: its workers first, one at a time in their order (each
    sees what the ones before it ran), then the others in parallel, seeing the workers' commands too. A
    worker's or a checker's fail fails the group; after a failed worker the others do not run."""
    tool_results, known_tools = list(tool_results), list(known_tools)
    results: list[MicroResult] = []
    stopped: MicroResult | None = None
    for defn in [d for d in defns if d.role == "worker"]:
        done = run_micro(defn, split_items(defn, work, task, tool_results, known_tools), host, task)
        results.append(done)
        tool_results.extend(done.tool_results)
        if done.status != PASS:
            stopped = done
            break
    others = [d for d in defns if d.role != "worker"]
    if stopped is None:
        results += _parallel(others, lambda d: run_micro(d, split_items(d, work, task, tool_results, known_tools),
                                                         host, task), host)
    group = GroupResult(results=results)
    if stopped is not None and others:
        group.notes.append(f"[{', '.join(d.name for d in others)}] skipped: {stopped.name} did not pass.")
    for result in results:
        # A worker that did not pass did not do its job, whatever the reason: that fails the group too.
        if (result.role == "checker" and result.status == FAIL) or (result.role == "worker" and result.status != PASS):
            group.problems.extend(f"[{result.name}] {item['label']}: {item.get('reason') or '; '.join(item['problems'])}"
                                  + (f" (quote: \"{item['quotes'][0]}\")" if item.get("quotes") else "")
                                  for item in result.items
                                  if item["status"] == FAIL or (result.role == "worker" and item["status"] != PASS))
        elif result.status in (UNCLEAR, ERROR):
            group.notes.append(f"[{result.name}] {result.status}: "
                               + ("; ".join(result.reasons()) or "it could not decide from the evidence"))
        if result.role == "editor" and result.text and group.text is None:
            group.text = result.text
    group.status = FAIL if group.problems else PASS
    return group


def _same(a: MicroResult, b: MicroResult) -> bool:
    if a.status != b.status:
        return False
    if a.role == "finder" and b.role == "finder":
        x, y = " ".join(a.answer.lower().split()), " ".join(b.answer.lower().split())
        return bool(x and y) and (x in y or y in x)
    return True


def run_pair(defns: list[MicroAgentDef], host: MicroHost, task: str, work: str = "",
             tool_results: Iterable[tuple[str, str]] = (), known_tools: Iterable[str] = ()) -> PairResult:
    """Two micro agents in parallel on one task; Python compares them for the Lead."""
    if len(defns) != 2:
        raise ValueError("A micro pair has exactly two micro agents.")
    tool_results, known_tools = list(tool_results), list(known_tools)
    first, second = _parallel(defns, lambda d: run_micro(
        d, split_items(d, work or task, task, tool_results, known_tools), host, task), host)
    agree = _same(first, second)

    def line(result: MicroResult) -> str:
        said = result.answer or "; ".join(f"{i['label']}: {i['status']} — {i.get('reason') or '; '.join(i['problems'])}"
                                          for i in result.items) or "(nothing)"
        return f"{result.name} ({result.status}, {result.seconds}s): {said}"

    summary = (f"Micro pair {first.name} + {second.name}: they {'AGREE' if agree else 'DISAGREE'}.\n"
               f"- {line(first)}\n- {line(second)}")
    return PairResult(first, second, agree, summary)
