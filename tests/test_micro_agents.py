"""The micro agents component (micro_agents/): definitions in YAML, the generic prompt, checkers,
editors and finders checked by Python, groups run in parallel for a sub-agent, and pairs for the Lead."""

import ast
import json
import sys
import threading
import time
from pathlib import Path

import pytest

import micro_agents
from micro_agents import interface as micro
from novous_steps import interface as steps

LIBRARY = Path(__file__).resolve().parent.parent / "library" / "micro_agents"
KNOWN = {"factual_lookup", "scrape_urls"} | set(micro.MICRO_TOOLS)
FOUND = json.dumps({"query": "transistor", "source": "wikipedia", "results": [
    {"title": "Transistor", "url": "https://en.wikipedia.org/wiki/Transistor",
     "text": "The first working transistor was a point-contact transistor invented in 1947 by John Bardeen."}]})
WORK = ("TITLE: Transistors\n\nINTRODUCTION\nThe transistor was invented in 1950 by John Bardeen at Bell Labs. "
        "it changed electronics.\nfactual_lookup returned one article about the Transistor.\n\nREFERENCES\nX. (n.d.).")


class Host:
    """A scripted host: each model gets replies from its own queue."""

    default_model = "scripted"

    def __init__(self, replies=None, outputs=None, delay=0.0):
        self.replies = {key: list(value) for key, value in (replies or {}).items()}
        self.outputs = list(outputs or [])
        self.delay = delay
        self.asked = []
        self.lock = threading.Lock()

    def ask_for(self, model):
        def ask(messages, schema):
            time.sleep(self.delay)
            with self.lock:
                self.asked.append((model, [dict(m) for m in messages], schema))
                item = self.replies[model].pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return ask

    def call_tool(self, name, args):
        return self.outputs.pop(0)

    def tool_spec(self, name):
        if name in micro.MICRO_TOOLS:
            return micro.micro_tool_spec(name)
        from tools import web_tools
        import inspect
        func = getattr(web_tools, name)
        params = [(n, p.default is inspect.Parameter.empty) for n, p in inspect.signature(func).parameters.items()]
        return steps.tool_spec(name, inspect.getdoc(func), params)

    def tool_exists(self, name):
        return name in KNOWN


def defn(**fields):
    base = {"id": "t", "name": "Tester", "role": "checker", "focus": "Check one thing.", "tools": [], "input": "work",
            "model": "m"}
    base.update(fields)
    result = micro.validate_text(json.dumps(base), lambda t: t in KNOWN)
    assert result["ok"], result["problems"]
    return result["definition"]


# --- The component's rules -----------------------------------------------------------------------

def test_the_component_imports_only_the_stdlib_yaml_and_novous_steps():
    allowed = set(sys.stdlib_module_names) | {"__future__", "yaml", "novous_steps"}
    for path in Path(micro_agents.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
            outside = [n for n in names if n.split(".")[0] not in allowed]
            assert not outside, f"{path.name} imports {outside}"


def test_the_built_ins_and_the_template_are_valid():
    defs = micro.load([LIBRARY], lambda t: t in KNOWN)
    assert set(defs) >= {"tool-call-tester", "fact-checker", "code-reviewer", "editor"}
    assert "my-micro-agent" not in defs, "the _template file is not a definition"
    template = micro.validate_text(micro.template_text(LIBRARY), lambda t: t in KNOWN)
    assert template["ok"] and template["definition"].tools == ["factual_lookup", "verify_numbers", "check_links"]
    assert template["definition"].always_run == ["verify_numbers", "check_links"]


def test_validation_names_each_problem():
    result = micro.validate_text("id: Bad Id\nrole: boss\ntools: [a, b, c, d, e, f]\ninput: everything\nmax_items: 50\n",
                                 lambda t: False)
    assert not result["ok"]
    problems = "\n".join(result["problems"])
    for part in ("id:", "name:", "role:", "focus:", "tools: at most 5", "unknown tools a, b, c, d, e, f", "input:",
                 "max_items:"):
        assert part in problems
    assert micro.validate_text("- not\n- a mapping")["problems"] == [
        "A micro agent definition is a YAML mapping (key: value lines)."]
    finder = micro.validate_text("id: f\nname: F\nrole: finder\nfocus: Find.\n")
    assert "tools: a finder needs at least one tool." in finder["problems"]


def test_save_load_and_delete(tmp_path):
    text = "id: brief-checker\nname: Brief checker\nrole: checker\nfocus: Check it is short.\nexample: x\n"
    saved, warnings = micro.save_text(text, tmp_path)
    assert saved.id == "brief-checker" and (tmp_path / "brief-checker.yaml").read_text(encoding="utf-8") == text
    assert micro.get("brief-checker", [tmp_path]).focus == "Check it is short."
    with pytest.raises(ValueError):
        micro.save_text("id: x\n", tmp_path)
    assert micro.delete("brief-checker", tmp_path) and not micro.delete("brief-checker", tmp_path)
    assert not micro.delete("../x", tmp_path)


def test_the_generic_prompt_is_filled_from_the_definition():
    fact = micro.load([LIBRARY], lambda t: t in KNOWN)["fact-checker"]
    text = micro.build_prompt(fact)
    assert text.startswith("# Fact checker\n\n## Your one job\nCheck that this one claim is supported")
    assert "One item at a time: one sentence from the sub-agent's result that states a fact" in text
    assert ("Python already ran verify_numbers, check_links, search_evidence for you; their results are in the Evidence. "
            "You may call factual_lookup once to find more evidence.") in text
    assert '"verdict": "pass" | "fail" | "unclear"' in text and "{" + "focus}" not in text
    own = defn(prompt="Only {focus} Answer {answer_shape}. Keep {braces}.")
    assert micro.build_prompt(own) == ('Only Check one thing. Answer {"verdict": "pass" | "fail" | "unclear", "reason": '
                                       '"one sentence", "quotes": ["exact words from the item or evidence"]}. Keep {braces}.')


# --- Items ----------------------------------------------------------------------------------------

def test_items_by_input_kind():
    claims = micro.items_for(defn(input="claims"), WORK)
    assert [i.text for i in claims] == ["The transistor was invented in 1950 by John Bardeen at Bell Labs.",
                                        "factual_lookup returned one article about the Transistor."], \
        "headings, the REFERENCES list and sentences stating no fact are left out"
    split = micro.items_for(defn(input="claims"), "Leslie et al. (2022) found 12 particles. J. Smith agreed with them in 2023.")
    assert [i.text for i in split] == ["Leslie et al. (2022) found 12 particles.", "J. Smith agreed with them in 2023."], \
        "a sentence does not end after 'et al.' or an initial"
    calls = micro.items_for(defn(input="tool_calls"), WORK.replace("factual_lookup", "scrape_urls"),
                            tool_results=[("factual_lookup", FOUND), ("read_squad_scratchpad", "notes")],
                            known_tools=KNOWN)
    assert [(i.label, i.verdict) for i in calls] == [("claimed scrape_urls", "fail"), ("factual_lookup result 1", "")]
    assert calls[1].evidence == FOUND, "notepad reads are not tool evidence"
    code = micro.items_for(defn(input="code"), "Here:\n```python\ndef f(x):\n    return 1 / x\n```\nand\n```\nprint(1)\n```")
    assert [i.text for i in code] == ["def f(x):\n    return 1 / x", "print(1)"]
    assert micro.items_for(defn(input="task"), "w", task="Find X")[0].text == "Find X"


# --- One micro agent ------------------------------------------------------------------------------

def test_a_checker_must_quote_its_evidence_and_is_sent_back_once():
    host = Host({"m": [{"verdict": "fail", "reason": "wrong year", "quotes": ["invented in 1951"]},
                       {"verdict": "fail", "reason": "the evidence says 1947", "quotes": ["invented in 1947"]}]})
    item = micro.MicroItem("claim 1", "The transistor was invented in 1950.", evidence=FOUND)
    result = micro.run_micro(defn(), [item], host)
    assert result.status == "fail" and result.items[0]["reason"] == "the evidence says 1947"
    assert result.items[0]["attempts"] == 2
    sent_back = host.asked[1][1][-1]["content"]
    assert '"status": "fail"' in sent_back and "invented in 1951" in sent_back
    steps_seen = [(s["step"], s["attempt"]) for s in result.trace]
    assert steps_seen == [("ask_answer", 1), ("check_answer", 1), ("ask_answer", 2), ("check_answer", 2)]
    assert result.trace[0]["sent"][0]["role"] == "system" and result.trace[0]["sent"][0]["content"].startswith("# Tester")


def test_unclear_needs_no_quote_and_two_bad_answers_end_in_error():
    assert micro.run_micro(defn(), [micro.MicroItem("i", "x")],
                           Host({"m": [{"verdict": "unclear", "reason": "no evidence", "quotes": []}]})).status == "unclear"
    bad = {"verdict": "pass", "reason": "fine", "quotes": []}
    result = micro.run_micro(defn(), [micro.MicroItem("i", "x")], Host({"m": [bad, ValueError("x")]}))
    assert result.status == "error" and result.items[0]["problems"] == ["Your reply was not valid JSON."]
    lenient = micro.run_micro(defn(policy={"attempts": 1, "on_exhausted": "fail"}), [micro.MicroItem("i", "x")],
                              Host({"m": [bad]}))
    assert lenient.status == "fail"


def test_a_checker_with_a_tool_finds_evidence_first():
    host = Host({"m": [{"tool": "factual_lookup", "args": {"query": "transistor", "source": "google"}},
                       {"tool": "factual_lookup", "args": {"query": "transistor"}},
                       {"verdict": "fail", "reason": "it says 1947", "quotes": ["invented in 1947"]}]}, outputs=[FOUND])
    result = micro.run_micro(defn(tools=["factual_lookup"], input="claims"),
                             [micro.MicroItem("claim 1", "The transistor was invented in 1950.")], host)
    assert result.status == "fail"
    assert [s["step"] for s in result.trace] == ["ask_tool", "check_input", "ask_tool", "check_input", "call_tool",
                                                 "check_output", "ask_answer", "check_answer"]
    assert "Tool result (evidence)" in host.asked[2][1][-1]["content"]


def test_an_editor_may_not_add_facts():
    original = micro.MicroItem("the result", "A study found plastic in blood (Leslie, 2022).")
    host = Host({"m": [{"text": "A 2023 study found plastic in blood (Leslie, 2022).", "changes": ["added year"]},
                       {"text": "A study found plastic in blood (Leslie, 2022).", "changes": []}]})
    result = micro.run_micro(defn(role="editor"), [original], host)
    assert result.status == "pass" and result.text == "A study found plastic in blood (Leslie, 2022)."
    assert "The number 2023 is not in the original or its evidence. Do not add facts while editing." in \
        host.asked[1][1][-1]["content"]


def test_python_decides_an_invented_tool_call_without_the_model():
    host = Host({"m": [{"verdict": "pass", "reason": "reported faithfully", "quotes": ["Transistor"]}]})
    items = micro.items_for(defn(input="tool_calls"), WORK.replace("factual_lookup", "scrape_urls") + " Transistor",
                            tool_results=[("factual_lookup", FOUND)], known_tools=KNOWN)
    result = micro.run_micro(defn(input="tool_calls"), items, host)
    assert result.status == "fail" and len(host.asked) == 1
    assert result.items[0] == {"label": "claimed scrape_urls", "status": "fail", "decided_by": "python",
                               "reason": "the result names this tool, but it was not called in this turn",
                               "quotes": [], "problems": [], "attempts": 0}


def test_a_finder_runs_through_the_bridge_with_its_own_prompt():
    host = Host({"m": [{"tool": "factual_lookup", "args": {"query": "transistor"}},
                       {"answer": "1947", "quotes": ["invented in 1947"]}]}, outputs=[FOUND])
    finder = defn(role="finder", tools=["factual_lookup"], input="task", focus="Find the year.")
    result = micro.run_micro(finder, micro.items_for(finder, "", task="When was the transistor invented?"), host)
    assert result.status == "pass" and result.answer == "1947"
    assert host.asked[0][1][0]["content"].startswith("# Tester\n\n## Your one job\nFind the year.")


# --- Groups and pairs -----------------------------------------------------------------------------

def test_a_group_runs_in_parallel_and_any_checker_fail_fails_it():
    host = Host({"a": [{"verdict": "fail", "reason": "it says 1947", "quotes": ["invented in 1947"]}],
                 "b": [{"verdict": "unclear", "reason": "cannot tell", "quotes": []}],
                 "c": [{"text": "Shorter.", "changes": ["cut"]}]}, delay=0.3)
    defs = [defn(id="a", name="Year check", model="a", input="tool_calls"), defn(id="b", name="Other", model="b"),
            defn(id="c", name="Editor", model="c", role="editor")]
    started = time.perf_counter()
    group = micro.run_group(defs, host, "It was invented in 1950.", tool_results=[("factual_lookup", FOUND)])
    assert time.perf_counter() - started < 0.8, "three 0.3 s micro agents ran at the same time"
    assert group.status == "fail" and group.problems == [
        '[Year check] factual_lookup result 1: it says 1947 (quote: "invented in 1947")']
    assert group.notes == ["[Other] unclear: it could not decide from the evidence"]
    assert group.text == "Shorter."
    assert [r.micro_id for r in group.results] == ["a", "b", "c"], "results keep the attached order"


def test_a_pair_reports_agreement_to_the_lead():
    finder = dict(role="finder", tools=["factual_lookup"], input="task", focus="Find the year.")
    host = Host({"x": [{"tool": "factual_lookup", "args": {"query": "t"}}, {"answer": "1947", "quotes": ["in 1947"]}],
                 "y": [{"tool": "factual_lookup", "args": {"query": "t"}}, {"answer": "In 1947.", "quotes": ["1947"]}]},
                outputs=[FOUND, FOUND])
    pair = micro.run_pair([defn(id="x", name="Finder A", model="x", **finder), defn(id="y", name="Finder B", model="y", **finder)],
                          host, "When was the transistor invented?")
    assert pair.agree and pair.summary.startswith("Micro pair Finder A + Finder B: they AGREE.")
    host = Host({"x": [{"verdict": "pass", "reason": "ok", "quotes": ["x"]}],
                 "y": [{"verdict": "fail", "reason": "no", "quotes": ["x"]}]})
    pair = micro.run_pair([defn(id="x", model="x"), defn(id="y", model="y")], host, "task", work="x")
    assert not pair.agree and "DISAGREE" in pair.summary
    with pytest.raises(ValueError):
        micro.run_pair([defn()], host, "t")


# --- Squad folders: pipeline.micro is saved and validated ---------------------------------------

def test_the_pipeline_validator_checks_micro_attachments():
    from squads.logic_squad_folders import normalize_pipeline, validate_micro

    known = {"fact-checker", "tool-call-tester", "editor"}
    ok = {"writer": ["fact-checker", "tool-call-tester"], "lead": [["fact-checker", "editor"]]}
    assert validate_micro(ok, "lead", ["writer", "save-file"], known, {"save-file"}) == []
    assert normalize_pipeline({"nodes": [], "edges": [], "micro": ok})["micro"] == ok
    assert "micro" not in normalize_pipeline({"nodes": [], "edges": []}), "squads without micro agents stay as they are"
    errors = validate_micro({
        "writer": ["fact-checker", "fact-checker", "nope", "editor", "tool-call-tester"],
        "lead": [["fact-checker"], ["a", "b"], ["c", "d"], ["e", "f"]],
        "save-file": ["editor"],
        "stranger": ["editor"],
    }, "lead", ["writer", "save-file"], known, {"save-file"})
    assert errors == [
        "'writer' can have at most 4 micro agents.",
        "'writer' has the same micro agent twice.",
        "Unknown micro agent on 'writer': nope.",
        "The Lead can have at most 3 micro pairs.",
        "Each of the Lead's micro agents is a pair: exactly two micro agent ids.",
        "Unknown micro agents on 'lead': a, b, c, d, e, f.",
        "'save-file' is a Novous step and takes no micro agents.",
        "Micro agents are attached to 'stranger', which is not the Lead or a sub-agent of this squad.",
    ]
    assert validate_micro({"writer": ["anything"]}, "lead", ["writer"]) == [], "without known ids, ids are not checked"


def test_micro_agent_yaml_is_not_mistaken_for_sub_agents():
    """Regression 2026-11-29: library/micro_agents/*.yaml were read as sub-agents and every squad
    save failed with "Sub-agent id 'my-micro-agent' does not match definition filename"."""
    from core_engine.logic_core_engine import agent_library
    from orchestration.logic_orchestration import squad_registry

    files = agent_library.subagent_files()
    assert not any(part in {"micro_agents", "micro"} for path in files.values() for part in path.parts)
    assert "fact-checker" not in files and "_template" not in files
    squad_registry.list_agent_catalog()  # raised before the fix


# --- In a Lead squad: a sub-agent's micro agents and the Lead's pairs, with scripted models -------

from orchestration import logic_orchestration  # noqa: E402
from orchestration.logic_orchestration import MicroAgentsHost, micro_host, record_tool_evidence, subagent_runner  # noqa: E402
from squads.logic_squads import squad_architect  # noqa: E402
from squads.schemas_squad_folders import PipelineDraft, SquadFolderSave  # noqa: E402
from tests.test_lead_pattern import FINAL, delegate, entries, finish, lead, library, run  # noqa: E402,F401


@pytest.fixture
def micro_library(tmp_path, monkeypatch):
    root = tmp_path / "micro_lib"
    root.mkdir()
    for micro_id, model, kind in (("tool-test", "t", "tool_calls"), ("judge-a", "a", "work"), ("judge-b", "b", "work")):
        (root / f"{micro_id}.yaml").write_text(
            f"id: {micro_id}\nname: {micro_id.title()}\nrole: checker\nfocus: Check the result.\nmodel: {model}\n"
            f"tools: []\ninput: {kind}\nexample: x\n", encoding="utf-8")
    monkeypatch.setattr(MicroAgentsHost, "LIBRARY", root)
    return root


def scripted_micro(monkeypatch, replies):
    queues = {key: list(value) for key, value in replies.items()}
    asked = []

    def ask_for(model):
        def ask(messages, schema):
            asked.append((model, messages))
            return queues[model].pop(0)
        return ask
    monkeypatch.setattr(micro_host, "ask_for", ask_for)
    return asked


def scripted_writer(monkeypatch, replies):
    prompts, queue = [], list(replies)

    def run_agent_turn(agent_id, prompt, parameters=None, trace_id=None, **hooks):
        prompts.append(prompt)
        record_tool_evidence(trace_id, [("factual_lookup", FOUND)])  # the tool it "called" this turn
        return queue.pop(0)
    monkeypatch.setattr(subagent_runner, "run_agent_turn", run_agent_turn)
    return prompts


def save_writer_squad(micro):
    squad_architect.save_folder("research", SquadFolderSave(
        name="Research", objective="Answer.",
        lead={"agent_id": "research-lead", "name": "Research Lead", "prompt": "# Research Lead\n\n## Role\nYou lead."},
        members=[{"agent_id": "writer", "name": "Writer", "prompt": "# Writer"}],
        pipeline=PipelineDraft(nodes=[{"agent": "writer"}], edges=[["START", "writer"], ["writer", "FINISH"]], micro=micro)))


def test_a_sub_agent_is_sent_back_by_its_micro_agents_then_passes(library, lead, micro_library, monkeypatch):
    save_writer_squad({"writer": ["tool-test"]})
    prompts = scripted_writer(monkeypatch, ["scrape_urls read the Transistor article for us.",
                                            "factual_lookup found the Transistor article."])
    asked = scripted_micro(monkeypatch, {"t": [{"verdict": "pass", "reason": "faithful", "quotes": ["Transistor"]},
                                               {"verdict": "pass", "reason": "faithful", "quotes": ["Transistor"]}]})
    lead([delegate("writer", "Write it"), delegate("writer", "Fix what the micro agents found"), finish(), FINAL])
    trace_id = run().trace_id
    results = [entry["content"] for entry in entries(trace_id, "result")]
    assert results[0].startswith("Failed: The micro agents found 1 problem in the result:\n- [Tool-Test] claimed "
                                 "scrape_urls: the result names this tool, but it was not called in this turn")
    assert "Problems your micro agents found in your last result (T1)" in prompts[1]
    assert "claimed scrape_urls" in prompts[1]
    assert results[1] == "factual_lookup found the Transistor article."
    checks = [entry["title"] for entry in entries(trace_id, "check")]
    assert checks == ["T1 Tool-Test: fail (0.0s)", "T2 Tool-Test: pass (0.0s)"]
    assert len(asked) == 2, "the invented scrape_urls call was decided by Python, without the model"


def test_the_lead_receives_both_answers_of_its_micro_pair(library, lead, micro_library, monkeypatch):
    save_writer_squad({"research-lead": [["judge-a", "judge-b"]]})
    scripted_writer(monkeypatch, ["factual_lookup found the Transistor article."])
    scripted_micro(monkeypatch, {"a": [{"verdict": "pass", "reason": "cites its tool", "quotes": ["Transistor"]}],
                                 "b": [{"verdict": "fail", "reason": "too short", "quotes": ["Transistor article"]}]})
    model = lead([delegate("writer", "Write it"), finish(), FINAL])
    trace_id = run().trace_id
    check = entries(trace_id, "check")[0]
    assert check["title"] == "T1 micro pair judge-a + judge-b" and "they DISAGREE" in check["content"]
    assert "Judge-A (pass" in check["content"] and "Judge-B (fail" in check["content"]
    decision_prompt = json.dumps(model.calls[1]["messages"])
    assert "Micro pair Judge-A + Judge-B: they DISAGREE" in decision_prompt, "the pair's work is in the Lead's notes"


def test_saving_a_squad_rejects_unknown_micro_agents(library, micro_library):
    with pytest.raises(ValueError, match="Unknown micro agent on 'writer': nope"):
        save_writer_squad({"writer": ["nope"]})


def test_a_blocked_or_out_of_rounds_reply_fails_the_task_and_skips_the_micro_agents(library, lead, micro_library,
                                                                                   monkeypatch):
    save_writer_squad({"writer": ["tool-test", "judge-a"]})
    scripted_writer(monkeypatch, ["**BLOCKED:** factual_lookup returned no article about the Transistor.",
                                  logic_orchestration.ROUNDS_EXHAUSTED_REPLY])
    asked = scripted_micro(monkeypatch, {})
    lead([delegate("writer", "Write it"), delegate("writer", "Try again"), finish("blocked"), FINAL])
    trace_id = run().trace_id
    results = [entry["content"] for entry in entries(trace_id, "result")]
    assert results[0].startswith("Failed: **BLOCKED:** factual_lookup returned no article about the Transistor.")
    assert results[1].startswith("Failed: writer used all of its tool rounds (1 tool calls) without writing a result")
    assert asked == [] and entries(trace_id, "check") == [], "no success claim, so no micro agent ran"
    titles = [entry["title"] for entry in entries(trace_id, "result")]
    assert titles[:2] == ["T1 result (failed)", "T2 result (failed)"]


def test_the_lead_sees_what_an_evidence_only_checker_quoted_but_the_work_does_not(library, lead, micro_library,
                                                                                 monkeypatch):
    (micro_library / "proof.yaml").write_text(
        "id: proof\nname: Proof\nrole: checker\nfocus: Check the claim against the tool result.\nmodel: p\n"
        "tools: [audit_tool_calls]\nalways_run: [audit_tool_calls]\nquotes_from: evidence\ninput: work\nexample: x\n",
        encoding="utf-8")
    save_writer_squad({"writer": ["proof"]})
    scripted_writer(monkeypatch, ["DONE: the lookup worked."])
    scripted_micro(monkeypatch, {"p": [{"verdict": "pass", "reason": "the lookup returned it",
                                        "quotes": ["The first working transistor was a point-contact transistor"]}]})
    outputs = {}
    real_consolidate = logic_orchestration.LeadPattern._consolidate

    def consolidate(self, state):
        outputs.update(state.outputs)
        return real_consolidate(self, state)
    monkeypatch.setattr(logic_orchestration.LeadPattern, "_consolidate", consolidate)
    lead([delegate("writer", "Write it"), finish(), FINAL])
    trace_id = run().trace_id
    result = entries(trace_id, "result")[0]["content"]
    assert result.startswith("DONE: the lookup worked.\n\nVerified by micro agents (quoted from the tool results):\n"
                             '- [Proof] "The first working transistor was a point-contact transistor"')
    assert outputs == {"T1": "DONE: the lookup worked."}, "the work itself (what save-file writes) stays clean"


def test_only_a_reply_that_opens_with_blocked_counts_as_blocked():
    match = logic_orchestration.MEMBER_BLOCKED_RE.match
    assert all(match(text) for text in ("BLOCKED: x", "  **BLOCKED** x", "# BLOCKED\nx", "`BLOCKED`: x"))
    assert not any(match(text) for text in ("DONE: nothing BLOCKED", "Blocked: x", "BLOCKEDNESS", '{"status": "BLOCKED"}'))


# --- Connecting a sub-agent and its micro agents: live evidence, micro tools, ask_micro_agent ------

from core_engine.logic_core_engine import Agent  # noqa: E402
from core_engine.schemas_core_engine import AgentProfile  # noqa: E402
from novous_steps.contract import StepInput, ToolResult  # noqa: E402
from orchestration.logic_orchestration import (  # noqa: E402
    ACTIVE_MICRO, TOOL_EVIDENCE, ask_micro_agent, record_live_tool_result, telemetry_bus, tool_results)


def factual_lookup_stub(query: str, source: str = "wikipedia") -> str:
    """Look up facts. Returns JSON: {query, source, results: [{title, url, text}], error?}."""
    return FOUND


def test_every_tool_call_is_kept_live_with_its_arguments():
    trace = "tr_live_evidence"
    TOOL_EVIDENCE.pop(trace, None)
    agent = Agent(model="m", tools=[factual_lookup_stub], profile=AgentProfile(id="writer", mode="agent", system_prompt="x"))
    with telemetry_bus.agent_context(trace, "writer"):
        agent.act({"function": {"name": "factual_lookup_stub", "arguments": {"query": "transistor"}}}, "test")
    kept = tool_results(trace)
    assert kept == (ToolResult("factual_lookup_stub", FOUND, '{"query": "transistor"}', "writer"),)
    record_live_tool_result(trace, "writer", "ask_micro_agent", {}, '{"status": "pass"}')
    assert len(tool_results(trace)) == 1, "a micro agent's verdict is not evidence about the world"


TURN = [ToolResult("factual_lookup", FOUND, '{"query": "transistor", "source": "google"}', "writer")]
RUN = TURN + [ToolResult("scrape_urls", json.dumps({"pages": [{"url": "u", "source": "s", "title": "Bell Labs",
              "chars": 9, "truncated": False, "text": "Bell Labs built it."}], "failed": []}), "", "page_reader")]


def ctx(turn=None, run=None, known=("factual_lookup", "scrape_urls", "internet_Search_URL_finder")):
    return micro.ToolContext(turn=list(turn or []), run=list(run if run is not None else (turn or [])),
                             tool_spec=Host().tool_spec, known_tools=list(known))


def call(name, turn=None, run=None, **args):
    return json.loads(micro.call_micro_tool(name, args, ctx(turn, run)))


def test_every_micro_tool_is_categorised_documented_and_self_contained():
    import inspect as _inspect

    allowed = set(sys.stdlib_module_names) | {"__future__", "novous_steps"}
    for name, tool in micro.MICRO_TOOLS.items():
        assert tool.category in micro.MICRO_TOOL_CATEGORIES
        spec = micro.micro_tool_spec(name)
        assert spec.summary and spec.returns, f"{name}: a summary and a Returns JSON shape"
        assert list(_inspect.signature(tool.function).parameters)[0] == "ctx", "ctx comes first, the host gives it"
        source = Path(_inspect.getsourcefile(tool.function))
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
            assert all(n.split(".")[0] in allowed for n in names), f"{source.name} imports {names}"
    assert micro.MICRO_TOOL_CATEGORIES == ("Tool calls", "Evidence", "Citations", "Code", "Text and editing")
    assert micro.micro_tool_spec("search_evidence").params["scope"]["choices"] == ["turn", "run"]


def test_the_tool_call_tools_catch_invented_tool_use():
    said = "I used scrape_urls and factual_lookup, which returned 5 papers about the Transistor."
    claimed = call("check_claimed_tools", TURN, text=said)
    assert claimed == {"claimed": ["factual_lookup", "scrape_urls"], "called": ["factual_lookup"], "invented": ["scrape_urls"]}
    counts = call("check_result_counts", TURN, text=said)
    assert counts["claims"] == [{"phrase": "5 papers", "count": 5, "actual": [1], "ok": False}]
    assert call("check_result_counts", TURN, text="It found one result.")["claims"][0]["ok"] is True
    audit = call("audit_tool_calls", TURN)
    assert audit["calls"][0]["input_ok"] is False and "accepts only" in audit["calls"][0]["problems"][0]
    assert audit["calls"][0]["output"].startswith("query: transistor; source: wikipedia; results: Transistor")
    run_output = json.dumps({"status": "SUCCESS", "stdout": "RESULT: PASS run_tests: 3 tests ran\nproject: E:\\OLD\\x"})
    shown = call("audit_tool_calls", [ToolResult("factual_lookup", run_output, "", "w")])["calls"][0]["output"]
    assert shown == "status: SUCCESS; stdout: RESULT: PASS run_tests: 3 tests ran project: E:\\OLD\\x", \
        "decoded: one backslash, no escaped newline"
    assert steps.normalise('E:\\\\OLD\\\\x said \\"hi\\"') == steps.normalise('E:\\OLD\\x said "hi"')
    assert call("audit_tool_calls", [])["error"] == "The sub-agent called no tools in this turn."
    long_write = ToolResult("factual_lookup", FOUND, json.dumps({"query": "x" * 900}), "writer")
    shown = call("audit_tool_calls", [long_write])["calls"][0]
    assert shown["args"]["query"].endswith("… (900 characters)") and len(shown["args"]["query"]) < 240, \
        "a long argument such as a file's content is shortened, so later calls still fit in the evidence"


def test_the_evidence_tools_catch_invented_facts():
    found = call("search_evidence", TURN, phrase="invented in 1947")
    assert found["matches"][0]["tool"] == "factual_lookup"
    assert call("search_evidence", TURN, RUN, phrase="Bell Labs built")["matches"] == [], "turn only by default"
    assert call("search_evidence", TURN, RUN, phrase="Bell Labs built", scope="run")["matches"][0]["tool"] == "scrape_urls"
    quotes = call("verify_quotes", TURN, quotes='["\\"invented in 1947\\"", "invented in 1950"]')
    assert [(r["found"], r["tool"]) for r in quotes["results"]] == [(True, "factual_lookup"), (False, "")]
    numbers = call("verify_numbers", TURN, text="Invented in 1950, not 1947; 12.5% of https://x.org/2000 sales.")
    assert [(n["number"], n["found"]) for n in numbers["numbers"]] == [("1950", False), ("1947", True), ("12.5%", False)]
    links = call("check_links", TURN, text="See https://en.wikipedia.org/wiki/Transistor/ and doi 10.1234/fake.")
    assert [(l["link"], l["found"]) for l in links["links"]] == [
        ("https://en.wikipedia.org/wiki/Transistor/", True), ("10.1234/fake.", False)]


def test_the_citation_tools_reuse_the_squad_citation_checks():
    from tests.test_novous_steps import RESULTS, REVIEW
    from novous_steps.steps import check_citations as step

    result = call("check_citations", list(RESULTS), text=REVIEW)
    problems, checked = step.citation_problems(REVIEW, step.evidence_text(StepInput(tool_results=RESULTS)))
    assert result == {"references_checked": checked, "problems": problems} and problems
    sources = call("list_citable_sources", list(RESULTS))["sources"]
    assert sources[0]["citation"] == "(Blackburn & Green, 2021)" and sources[0]["reference"].startswith("Blackburn, K. J.")
    assert call("list_citable_sources", [])["error"]


def test_the_code_tools_catch_broken_and_imaginary_code():
    assert call("check_python_syntax", code="def f(:\n  pass")["errors"][0]["line"] == 1
    assert call("check_python_syntax", code="x = 1")["ok"] is True
    imports = call("check_imports", code="import json\nfrom totally_made_up_pkg import thing\n")
    assert imports["imports"] == [{"module": "json", "found": True}, {"module": "totally_made_up_pkg", "found": False}]
    undefined = call("list_undefined_names", code="import os\ndef f(a):\n    return a + os.sep + helper(b)\n")
    assert undefined["undefined"] == [{"name": "helper", "line": 3}, {"name": "b", "line": 3}]


def test_the_text_tools_catch_edits_that_add_facts_and_missing_sections():
    assert call("diff_facts", original="Found in 2022.", edited="Found in 2023.") == {
        "ok": False, "added": ["The number 2023 is not in the original."]}
    assert call("diff_facts", original="Found in 2022.", edited="It was found in 2022.")["ok"] is True
    sections = call("check_required_sections", text="TITLE: X\n\nINTRODUCTION\nText.\n\nCONCLUSION\n",
                    headings='["INTRODUCTION", "CONCLUSION", "REFERENCES"]')
    assert sections == {"missing": ["REFERENCES"], "empty": ["CONCLUSION"], "found": ["INTRODUCTION", "CONCLUSION"]}
    stats = call("text_stats", text="INTRODUCTION\nOne two three. Four five.\n\nSix.")
    assert stats == {"words": 6, "sentences": 3, "paragraphs": 2, "headings": ["INTRODUCTION"]}


def test_the_built_ins_use_their_category_tools_and_always_run_them():
    defs = micro_host.definitions()
    assert defs["tool-call-tester"].always_run == ["audit_tool_calls", "check_claimed_tools", "check_result_counts",
                                                   "verify_quotes"]
    assert defs["fact-checker"].tools[0] == "factual_lookup" and "factual_lookup" not in defs["fact-checker"].always_run
    assert set(defs) >= {"citation-checker", "code-reviewer", "editor"}
    bad = micro.validate_text("id: x\nname: X\nfocus: y\ntools: [factual_lookup, diff_facts]\n"
                              "always_run: [factual_lookup, diff_facts, verify_quotes]\n", micro_host.tool_exists)
    assert bad["problems"] == [
        "always_run: factual_lookup is not a micro tool; only micro tools can run by themselves.",
        "always_run: diff_facts needs arguments only the micro agent can give; keep it in tools only.",
        "always_run: verify_quotes must also be in tools."]


def test_always_run_tools_run_in_python_before_the_answer():
    host = Host({"m": [{"verdict": "fail", "reason": "1950 is not in the evidence", "quotes": ["invented in 1947"]}]})
    host.call_tool = lambda name, args: micro.call_micro_tool(name, args, ctx(TURN))
    checker = defn(tools=["verify_numbers", "check_links", "factual_lookup"], always_run=["verify_numbers", "check_links"])
    host.outputs = [FOUND]
    host.replies["m"].insert(0, {"tool": "factual_lookup", "args": {"query": "transistor"}})
    real_call = host.call_tool
    host.call_tool = lambda name, args: FOUND if name == "factual_lookup" else real_call(name, args)
    result = micro.run_micro(checker, [micro.MicroItem("claim 1", "The transistor was invented in 1950.")], host)
    steps_seen = [s["step"] for s in result.trace]
    assert steps_seen[:2] == ["python_runs_tool", "python_runs_tool"] and "ask_tool" in steps_seen
    assert result.items[0]["tools_used"] == [{"tool": "verify_numbers", "by": "python", "ok": True},
                                             {"tool": "factual_lookup", "by": "model", "ok": True}]
    assert result.trace[1]["skipped"] == "nothing in this item for it to check", "no link in the item: check_links skips"
    first_message = host.asked[0][1][1]["content"]
    assert "Tool result (verify_numbers, run by Python)" in first_message and '"found": false' in first_message
    assert host.asked[0][2]["properties"]["tool"]["enum"] == ["factual_lookup"], "the model picks only from the rest"
    assert "Python already ran verify_numbers, check_links for you" in host.asked[0][1][0]["content"]
    skipped = micro.run_micro(defn(tools=["verify_quotes"], always_run=["verify_quotes"]),
                              [micro.MicroItem("i", "no quotes here")],
                              Host({"m": [{"verdict": "unclear", "reason": "x", "quotes": []}]}))
    assert skipped.trace[0] == {"item": "i", "step": "python_runs_tool", "attempt": 0, "tool": "verify_quotes",
                                "skipped": "nothing in this item for it to check"}


def test_fail_when_lets_python_fail_an_item_without_asking_the_model():
    checker = defn(tools=["audit_tool_calls", "check_claimed_tools"], always_run=["audit_tool_calls", "check_claimed_tools"],
                   fail_when=["check_claimed_tools.invented", "audit_tool_calls.error"])
    host = Host({"m": [{"verdict": "pass", "reason": "the claim matches", "quotes": ["factual_lookup"]}]})
    host.call_tool = lambda name, args: micro.call_micro_tool(name, args, ctx(TURN))
    invented = micro.run_micro(checker, [micro.MicroItem("the result", "DONE: scrape_urls printed the article.")], host)
    assert invented.status == "fail" and host.asked == [], "decided by Python: the model was not asked"
    assert invented.items[0]["reason"] == "check_claimed_tools found invented: scrape_urls"
    assert invented.items[0]["decided_by"] == "python" and invented.trace[-1]["step"] == "python_decides"
    host.call_tool = lambda name, args: micro.call_micro_tool(name, args, ctx([]))
    nothing = micro.run_micro(checker, [micro.MicroItem("the result", "DONE: wrote run.py")], host)
    assert nothing.items[0]["reason"] == "audit_tool_calls found error: The sub-agent called no tools in this turn."
    host.call_tool = lambda name, args: micro.call_micro_tool(name, args, ctx(TURN))
    honest = micro.run_micro(checker, [micro.MicroItem("the result", "DONE: factual_lookup found the article.")], host)
    assert honest.status == "pass" and len(host.asked) == 1, "nothing conclusive: the model answers"
    assert micro.to_yaml(checker).count("fail_when") == 1


def test_quotes_from_evidence_rejects_a_verdict_that_quotes_only_the_sub_agents_words():
    checker = defn(tools=["audit_tool_calls"], always_run=["audit_tool_calls"], quotes_from="evidence",
                   policy={"attempts": 2, "on_exhausted": "error"})
    host = Host({"m": [{"verdict": "pass", "reason": "the report says it passed", "quotes": ["DONE: all tests passed"]},
                       {"verdict": "pass", "reason": "the lookup ran", "quotes": ["factual_lookup"]}]})
    host.call_tool = lambda name, args: micro.call_micro_tool(name, args, ctx(TURN))
    result = micro.run_micro(checker, [micro.MicroItem("the result", "DONE: all tests passed")], host)
    assert result.status == "pass" and result.items[0]["attempts"] == 2
    retry = host.asked[1][1][-1]["content"]
    assert 'The quote \\"DONE: all tests passed\\" is not in the tool result' in retry, "the item is not evidence"
    assert "exact words from the Evidence, not from the item" in host.asked[0][1][0]["content"]
    assert micro.to_yaml(checker).count("quotes_from: evidence") == 1
    bad = micro.validate_text(json.dumps({"id": "e", "name": "E", "focus": "x", "role": "editor", "quotes_from": "evidence"}))
    assert bad["problems"] == ["quotes_from: evidence applies to checkers only."]


def test_fail_when_rules_must_name_an_always_run_tool_and_a_documented_field():
    result = micro.validate_text(json.dumps({
        "id": "t", "name": "T", "focus": "x", "tools": ["check_claimed_tools", "verify_quotes"],
        "always_run": ["check_claimed_tools"],
        "fail_when": ["check_claimed_tools.nope", "verify_quotes.results", "invented"]}), lambda t: t in KNOWN)
    assert result["problems"] == [
        "fail_when: check_claimed_tools's docstring returns no field 'nope'.",
        "fail_when: verify_quotes must be in always_run, so Python has its output before the model answers.",
        "fail_when: 'invented' is not tool.field, for example check_claimed_tools.invented."]


def test_view_python_code_shows_the_tool_function_first():
    from fastapi.testclient import TestClient
    from server import app

    client = TestClient(app)
    body = client.get("/api/orchestration/micro/tools/check_links/code").json()
    assert body["category"] == "Evidence" and body["files"][0]["code"].startswith("def check_links(ctx, text: str)")
    assert body["files"][1]["path"] == "evidence.py" and "def verify_numbers" in body["files"][1]["code"]
    assert client.get("/api/orchestration/micro/tools/nope/code").status_code == 404
    inventory = client.get("/api/orchestration/micro/inventory").json()
    assert inventory["categories"][0] == "Tool calls"
    tool = next(t for t in inventory["micro_tools"] if t["name"] == "audit_tool_calls")
    assert tool["category"] == "Tool calls" and tool["can_auto_run"] and "tool-call-tester" in tool["always_run_by"]


def test_ask_micro_agent_rules():
    assert "only inside a squad run" in json.loads(ask_micro_agent("fact-checker", "x"))["error"]
    trace = "tr_ask_rules"
    ACTIVE_MICRO[trace] = {"squad_id": "", "micro": {"writer": ["tool-test"]}, "asked": {}, "task": {"writer": "T1"},
                           "evidence_at": {"writer": 0}}
    try:
        with telemetry_bus.agent_context(trace, "writer"):
            assert "not one of your micro agents; yours are: tool-test" in json.loads(ask_micro_agent("editor", "x"))["error"]
            first = json.loads(ask_micro_agent("tool-test", "DONE: I wrote it."))
        assert "not called any of your own tools" in first["error"] and ACTIVE_MICRO[trace]["asked"] == {}, \
            "asking before doing the work is refused and not counted"
        record_live_tool_result(trace, "writer", "factual_lookup", {"query": "transistor"}, FOUND)
        ACTIVE_MICRO[trace]["asked"]["T1"] = 2
        with telemetry_bus.agent_context(trace, "writer"):
            assert "already asked 2 times" in json.loads(ask_micro_agent("tool-test", "x"))["error"]
    finally:
        ACTIVE_MICRO.pop(trace, None)
        TOOL_EVIDENCE.pop(trace, None)


def test_a_writer_asks_its_micro_agent_mid_turn_and_is_still_checked_after(library, lead, micro_library, monkeypatch):
    save_writer_squad({"writer": ["judge-a"]})
    asked = scripted_micro(monkeypatch, {"a": [{"verdict": "fail", "reason": "names no tool", "quotes": ["The transistor"]},
                                               {"verdict": "pass", "reason": "names its tool", "quotes": ["factual_lookup"]}]})
    answers = []

    def run_agent_turn(agent_id, prompt, parameters=None, trace_id=None, **hooks):
        record_live_tool_result(trace_id, agent_id, "factual_lookup", {"query": "transistor"}, FOUND)
        with telemetry_bus.agent_context(trace_id, agent_id):
            answers.append(json.loads(ask_micro_agent("judge-a", "The transistor was invented in 1947.")))
        return "factual_lookup says the transistor was invented in 1947."
    monkeypatch.setattr(subagent_runner, "run_agent_turn", run_agent_turn)
    lead([delegate("writer", "Write it"), finish(), FINAL])
    trace_id = run().trace_id
    assert answers[0]["status"] == "fail" and answers[0]["findings"][0]["reason"] == "names no tool"
    checks = [entry["title"] for entry in entries(trace_id, "check")]
    assert checks[0].startswith("T1 writer asked Judge-A: fail") and checks[1].startswith("T1 Judge-A: pass")
    assert len(asked) == 2 and trace_id not in ACTIVE_MICRO, "the registry is cleared when the run ends"


# --- Workers and testers: micro agents that run skill commands ----------------------------------------

class SkillHost(Host):
    """A scripted host that also runs skill commands: each command gives its scripted run_skill result."""

    def __init__(self, replies=None, results=None, delay=0.0):
        super().__init__(replies, delay=delay)
        self.results = {key: list(value) for key, value in (results or {}).items()}
        self.ran = []

    def skill_prompt(self, skills, commands):
        return "## Skills\n" + "\n".join(f'run_skill {{"script": "squad/x/y/scripts/y.py", "command": "{c}", "args": {{}}}}'
                                         for c in commands)

    def run_skill(self, micro_id, skills, commands, script, command, args):
        with self.lock:
            self.ran.append((micro_id, command))
            return json.dumps(self.results[command].pop(0))


def ran(command, status="PASS", line=""):
    line = line or f"RESULT: {status} {command}: done"
    return {"status": status, "result": line, "command": command, "output": line + "\nmore lines", "seconds": 0.1}


def refused(problem):
    return {"status": "ERROR", "problem": problem}


def asks(command):
    return {"script": "squad/x/y/scripts/y.py", "command": command, "args": {}}


WORKER = {"role": "worker", "skills": ["squad/python-env/requirements"], "commands": ["install_requirements"],
          "input": "work"}
TESTER = {"role": "checker", "skills": ["squad/python-env/requirements"], "commands": ["verify_requirements"]}


def test_a_worker_needs_skills_and_commands_and_only_checkers_become_testers():
    def problems(**fields):
        base = {"id": "t", "name": "T", "role": "checker", "focus": "Do one thing.", "tools": [], "input": "work", **fields}
        return micro.validate_text(json.dumps(base), lambda t: t in KNOWN,
                                   lambda skills, commands: [f"no command {c}" for c in commands if c == "nope"])["problems"]
    assert "A worker needs skills and the commands it runs (skills: [...], commands: [...])." in problems(role="worker")
    assert any("only a worker or a checker" in p for p in problems(role="editor", **{k: WORKER[k] for k in ("skills", "commands")}))
    assert any("go together" in p for p in problems(skills=["squad/python-env/requirements"]))
    assert any("at most 2" in p for p in problems(role="worker", skills=["s"], commands=["a", "b", "c"]))
    assert problems(role="worker", skills=["s"], commands=["nope"]) == ["no command nope"], "the host checks the commands"
    assert problems(**TESTER) == [] and problems(**WORKER) == []
    tester = defn(**TESTER)
    assert (tester.skills, tester.commands) == (["squad/python-env/requirements"], ["verify_requirements"])


def test_a_worker_passes_only_when_its_command_printed_pass():
    worker = defn(id="w", name="Installer", **WORKER)
    host = SkillHost({"m": [asks("install_requirements")]}, {"install_requirements": [ran("install_requirements")]})
    done = micro.run_micro(worker, [micro.MicroItem("work", "DONE")], host, "Set up the environment")
    assert done.status == "pass" and done.items[0]["reason"] == "RESULT: PASS install_requirements: done"
    assert done.items[0]["decided_by"] == "python" and host.ran == [("w", "install_requirements")]
    assert done.tool_results == [("run_skill", json.dumps(ran("install_requirements")))]
    assert "## Skills" in host.asked[0][1][0]["content"], "the model is shown the exact calls"
    line = "RESULT: BLOCKED install_requirements: No matching distribution found for nope-zz9"
    host = SkillHost({"m": [asks("install_requirements")]}, {"install_requirements": [ran("install_requirements", "BLOCKED", line)]})
    blocked = micro.run_micro(worker, [micro.MicroItem("work", "DONE")], host)
    assert blocked.status == "fail" and blocked.items[0]["reason"] == line, "the skill's status, not the model's"


def test_a_wrong_or_refused_call_is_sent_back_then_fails_the_item():
    worker = defn(id="w", name="Installer", **WORKER)
    host = SkillHost({"m": [asks("verify_requirements"), asks("install_requirements")]},
                     {"install_requirements": [refused("No project folder has been chosen in this run yet."),
                                               ran("install_requirements")]})
    done = micro.run_micro(worker, [micro.MicroItem("work", "DONE")], host)
    assert done.status == "fail" and done.items[0]["reason"].startswith("it did not run install_requirements")
    assert "No project folder has been chosen" in done.items[0]["reason"]
    sent_back = json.loads(host.asked[1][1][-1]["content"].split("\n\n")[0])
    assert sent_back["problems"] == ['Run your command "install_requirements" now, not "verify_requirements".']
    assert done.tool_results == [], "a refused call is no evidence"


def test_workers_run_first_and_their_results_reach_the_testers():
    worker = defn(id="w", name="Installer", model="mw", **WORKER)
    tester = defn(id="t", name="Dependency tester", model="mt", **TESTER)
    host = SkillHost({"mw": [asks("install_requirements")],
                      "mt": [asks("verify_requirements"),
                             {"verdict": "pass", "reason": "verified", "quotes": ["RESULT: PASS verify_requirements: done"]}]},
                     {"install_requirements": [ran("install_requirements")],
                      "verify_requirements": [ran("verify_requirements")]})
    group = micro.run_group([tester, worker], host, "DONE: RESULT: PASS create_venv: made", "Set up the environment")
    assert group.status == "pass" and [r.micro_id for r in group.results] == ["w", "t"]
    assert host.ran == [("w", "install_requirements"), ("t", "verify_requirements")], "the worker ran first"
    verdict_prompt = json.dumps(host.asked[2][1])
    assert "Tool result (run_skill verify_requirements, run by Novous)" in verdict_prompt


def test_a_failed_worker_fails_the_group_and_skips_the_testers():
    worker = defn(id="w", name="Installer", model="mw", **WORKER)
    tester = defn(id="t", name="Dependency tester", model="mt", **TESTER)
    line = "RESULT: BLOCKED install_requirements: there is no .venv in the project folder; run create_venv first"
    host = SkillHost({"mw": [asks("install_requirements")], "mt": []},
                     {"install_requirements": [ran("install_requirements", "BLOCKED", line)]})
    group = micro.run_group([worker, tester], host, "DONE")
    assert group.status == "fail" and group.problems == [f"[Installer] its commands: {line} (quote: \"{line}\")"]
    assert group.notes == ["[Dependency tester] skipped: Installer did not pass."]
    assert [r.micro_id for r in group.results] == ["w"] and host.ran == [("w", "install_requirements")]


def test_a_tester_whose_command_is_blocked_fails_without_a_verdict():
    tester = defn(id="t", name="Dependency tester", **TESTER)
    line = "RESULT: BLOCKED verify_requirements: not installed as listed: pywebview; run install_requirements"
    host = SkillHost({"m": [asks("verify_requirements")]}, {"verify_requirements": [ran("verify_requirements", "BLOCKED", line)]})
    group = micro.run_group([tester], host, "DONE: it is installed")
    assert group.status == "fail" and line in group.problems[0]
    assert len(host.asked) == 1, "no model is asked to judge once the skill said BLOCKED"
