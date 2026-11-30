"""The novous_steps component's tool checks and micro agent bridge: a micro agent picks a tool, Python
checks the call against the tool's docstring and the answer against the real result, under one
error policy (two attempts, then error)."""

import inspect
import json

import pytest

from novous_steps import interface
from novous_steps.checks import check_claims, check_input, check_output
from novous_steps.contract import POLICY, StepInput, StepOutput
from tools import web_tools


def real_spec(func):
    params = [(name, p.default is inspect.Parameter.empty) for name, p in inspect.signature(func).parameters.items()]
    return interface.tool_spec(func.__name__, inspect.getdoc(func), params)


LOOKUP = real_spec(web_tools.factual_lookup)
SCRAPE = real_spec(web_tools.scrape_urls)
SEARCH = real_spec(web_tools.internet_Search_URL_finder)
FOUND = json.dumps({"query": "transistor", "source": "wikipedia", "results": [
    {"title": "Transistor", "url": "https://en.wikipedia.org/wiki/Transistor",
     "text": "The first working transistor was a point-contact transistor invented in 1947 by John Bardeen."}]})
NOTHING = json.dumps({"query": "zzqx", "source": "wikipedia", "results": []})


# --- What the docstrings promise -----------------------------------------------------------------

def test_the_docstrings_give_the_choices_and_the_return_shape():
    assert LOOKUP.params["query"] == {"required": True, "choices": []}
    assert LOOKUP.params["source"]["choices"] == ["wikipedia", "wikidata", "scholar", "arxiv", "pubmed", "worldbank",
                                                  "books", "news"]
    assert SEARCH.params["search"]["choices"] == ["factual", "wikipedia", "reference", "news", "data", "science",
                                                  "general"]
    assert SCRAPE.params["urls"]["choices"] == [], "prose such as 'a JSON list, ...' is not a list of choices"
    assert list(LOOKUP.returns) == ["query", "source", "results", "error"] and LOOKUP.returns["error"].optional
    results = LOOKUP.returns["results"]
    assert results.is_list and list(results.items) == ["title", "url", "text", "data"] and results.items["data"].optional
    assert list(SCRAPE.returns) == ["pages", "failed"] and SCRAPE.returns["pages"].items["author"].optional
    assert interface.tool_spec("x", "Does a thing.", [("a", True)]).returns is None


def test_the_choices_match_what_the_tools_accept():
    assert LOOKUP.params["source"]["choices"] == list(web_tools._LOOKUPS)


# --- The three checks ----------------------------------------------------------------------------

def test_the_input_check():
    assert check_input(LOOKUP, {"query": "transistor", "source": "Scholar"}).ok, "choices ignore case"
    verdict = check_input(LOOKUP, {"source": "google", "limit": 3})
    assert verdict.status == "fail" and verdict.problems == [
        "factual_lookup needs the argument 'query'.",
        "'source' was 'google'; factual_lookup accepts only: wikipedia, wikidata, scholar, arxiv, pubmed, worldbank, "
        "books, news.",
        "factual_lookup has no argument 'limit'; its arguments are: query, source, max_results."]
    assert check_input(None, {}, "web_search").problems == ["There is no tool named 'web_search'. Use one of the listed tools."]
    assert not check_input(LOOKUP, "transistor").ok


def test_the_output_check():
    assert check_output(LOOKUP, FOUND).ok
    assert check_output(LOOKUP, NOTHING).problems == ["factual_lookup returned no results ('results' is empty)."]
    assert check_output(LOOKUP, "Error: timeout").problems[0].startswith("factual_lookup should return JSON")
    assert check_output(LOOKUP, json.dumps({"query": "x", "results": [], "error": "Unknown source"})).problems == [
        "factual_lookup returned an error: Unknown source"]
    missing = check_output(LOOKUP, json.dumps({"query": "x", "results": [{"title": "T"}]}))
    assert missing.problems == ["factual_lookup's output has no 'source', which its docstring promises.",
                                "factual_lookup's results[0] has no url, text."]
    assert check_output(interface.tool_spec("x", "No shape.", []), "anything").ok


def test_the_claims_check():
    assert check_claims("It was invented in 1947.", ["invented in 1947 by John Bardeen"], FOUND).ok
    assert check_claims("Invented in 1947", ["INVENTED  in 1947 by john bardeen"], FOUND).ok, "case and spacing"
    # Live run 2026-11-29: qwen2.5-coder wrapped a real quote in its own quotation marks.
    assert check_claims("1947", ['"a point-contact transistor invented in 1947"'], FOUND).ok
    assert check_claims("1947", ["The first working transistor … invented in 1947"], FOUND).ok
    assert not check_claims("1947", ["The first working transistor … invented in 1950"], FOUND).ok
    verdict = check_claims("Invented in 1948, see https://example.com/t", ["invented in 1948"], FOUND)
    assert verdict.problems == ['The quote "invented in 1948" is not in the tool result; quote its exact words.',
                                "The link https://example.com/t is not in the tool result.",
                                "The number 1948 is not in the tool result."]
    assert check_claims("It was 1947.", [], FOUND).problems == [
        "Give at least one quote: the exact words from the tool result your answer rests on."]
    assert check_claims("See https://en.wikipedia.org/wiki/Transistor", ["point-contact transistor"], FOUND).ok


def test_check_tool_call_reports_the_first_failing_check():
    assert interface.check_tool_call(LOOKUP, {"query": "t"}, FOUND, "1947", ["in 1947"]).ok
    assert interface.check_tool_call(LOOKUP, {}, FOUND).problems == ["factual_lookup needs the argument 'query'."]
    assert not interface.check_tool_call(LOOKUP, {"query": "t"}, FOUND, "1950", ["in 1950"]).ok


# --- The bridge ----------------------------------------------------------------------------------

def scripted(*replies):
    """An ask() that returns the given replies in order (a ValueError is raised, not returned)."""
    queue, seen = list(replies), []

    def ask(messages, schema):
        seen.append((list(messages), schema))
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    return ask, seen


def tools(outputs):
    calls = []

    def call_tool(name, args):
        calls.append((name, args))
        item = outputs.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    return call_tool, calls


CALL = {"tool": "factual_lookup", "args": {"query": "transistor invention"}}
ANSWER = {"answer": "In 1947.", "quotes": ["invented in 1947 by John Bardeen"]}


def test_a_clean_run_passes_with_a_trace_of_every_step():
    ask, seen = scripted(CALL, ANSWER)
    call_tool, calls = tools([FOUND])
    run = interface.run_micro_tool("When was the transistor invented?", {"factual_lookup": LOOKUP}, ask, call_tool)
    assert run.verdict.status == "pass" and run.answer == "In 1947." and calls == [("factual_lookup", CALL["args"])]
    assert [step["step"] for step in run.trace] == ["ask_call", "check_input", "call_tool", "check_output",
                                                    "ask_answer", "check_claims"]
    assert seen[0][1]["properties"]["tool"]["enum"] == ["factual_lookup"], "the tool call is forced by schema"
    assert "source (optional, one of: wikipedia, wikidata" in seen[0][0][1]["content"], "the micro agent sees the choices"
    answer_prompt = json.loads(seen[1][0][-1]["content"].split("\n\n")[0])
    assert answer_prompt["status"] == "pass" and "1947" in answer_prompt["result"]


def test_a_bad_argument_is_sent_back_and_fixed_on_the_second_attempt():
    ask, seen = scripted({"tool": "factual_lookup", "args": {"query": "t", "source": "google"}}, CALL, ANSWER)
    call_tool, calls = tools([FOUND])
    run = interface.run_micro_tool("When?", {"factual_lookup": LOOKUP}, ask, call_tool)
    assert run.verdict.ok and len(calls) == 1, "the bad call never reached the tool"
    sent_back = json.loads(seen[1][0][-1]["content"].split("\n\n")[0])
    assert sent_back["status"] == "fail" and "accepts only" in sent_back["problems"][0]


def test_two_bad_calls_end_in_error_by_the_policy():
    bad = {"tool": "web_search", "args": {"q": "t"}}
    ask, _ = scripted(bad, bad)
    call_tool, calls = tools([])
    run = interface.run_micro_tool("When?", {"factual_lookup": LOOKUP}, ask, call_tool)
    assert POLICY == {"attempts": 2, "on_exhausted": "error"}
    assert run.verdict.status == "error" and run.verdict.attempts == 2 and not calls
    assert run.verdict.problems == ["There is no tool named 'web_search'. Use one of the listed tools."]


def test_no_results_twice_ends_in_error():
    ask, _ = scripted(CALL, CALL)
    call_tool, calls = tools([NOTHING, NOTHING])
    run = interface.run_micro_tool("When?", {"factual_lookup": LOOKUP}, ask, call_tool)
    assert run.verdict.status == "error" and len(calls) == 2
    assert run.verdict.problems == ["factual_lookup returned no results ('results' is empty)."]


def test_an_invented_quote_twice_ends_in_error_and_a_policy_can_say_fail():
    invented = {"answer": "In 1950.", "quotes": ["invented in 1950"]}
    ask, _ = scripted(CALL, invented, invented)
    call_tool, _ = tools([FOUND])
    run = interface.run_micro_tool("When?", {"factual_lookup": LOOKUP}, ask, call_tool)
    assert run.verdict.status == "error" and run.verdict.problems[0].startswith('The quote "invented in 1950"')
    ask, _ = scripted(CALL, invented)
    call_tool, _ = tools([FOUND])
    run = interface.run_micro_tool("When?", {"factual_lookup": LOOKUP}, ask, call_tool,
                                   policy={"attempts": 1, "on_exhausted": "fail"})
    assert run.verdict.status == "fail" and run.verdict.attempts == 1


def test_a_tool_exception_and_bad_json_use_up_attempts():
    ask, _ = scripted(CALL, CALL)
    call_tool, _ = tools([RuntimeError("timeout"), RuntimeError("timeout")])
    run = interface.run_micro_tool("When?", {"factual_lookup": LOOKUP}, ask, call_tool)
    assert run.verdict.status == "error" and run.verdict.problems == ["factual_lookup failed: timeout"]
    assert run.call.error == "timeout"
    ask, _ = scripted(ValueError("Expecting value"), CALL, ANSWER)
    call_tool, _ = tools([FOUND])
    assert interface.run_micro_tool("When?", {"factual_lookup": LOOKUP}, ask, call_tool).verdict.ok


# --- Python steps under the same policy ----------------------------------------------------------

def test_a_step_that_raises_is_retried_then_reports_an_error(monkeypatch):
    attempts = []

    def flaky(step_input):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("busy")
        return StepOutput(True, "ok")
    step = interface.get("check-citations")
    monkeypatch.setattr(step, "run", flaky)
    assert interface.run_step("check-citations", StepInput()).ok and len(attempts) == 2
    monkeypatch.setattr(step, "run", lambda step_input: (_ for _ in ()).throw(RuntimeError("broken")))
    out = interface.run_step("check-citations", StepInput())
    assert not out.ok and out.error and out.message == ("The Check citations step stopped with an error after 2 "
                                                        "attempts: broken")
    assert interface.run_step("nope", StepInput()).error


def test_a_failed_step_result_is_not_retried(monkeypatch):
    calls = []
    monkeypatch.setattr(interface.get("check-citations"), "run",
                        lambda step_input: calls.append(1) or StepOutput(False, "2 problems"))
    out = interface.run_step("check-citations", StepInput())
    assert not out.ok and not out.error and len(calls) == 1, "the work failing goes back through the squad's loop"


# --- Novous's host and route ---------------------------------------------------------------------

def test_the_host_reads_specs_from_the_catalog_and_the_route_runs_the_bridge(monkeypatch):
    from fastapi.testclient import TestClient

    from orchestration import logic_orchestration
    from server import app

    host = logic_orchestration.steps_host
    assert host.spec("factual_lookup").params["source"]["choices"][0] == "wikipedia"
    assert host.spec("no_such_tool") is None
    ask, _ = scripted(CALL, ANSWER)
    monkeypatch.setattr(host, "ask_with", lambda model: ask)
    monkeypatch.setattr(host, "call_tool", lambda name, args: FOUND)
    client = TestClient(app)
    body = client.post("/api/orchestration/micro/tool-check",
                       json={"task": "When was the transistor invented?", "tools": ["factual_lookup"]}).json()
    assert body["status"] == "pass" and body["model"] == "qwen2.5-coder:14b" and body["answer"] == "In 1947."
    assert body["call"]["tool"] == "factual_lookup" and len(body["trace"]) == 6
    response = client.post("/api/orchestration/micro/tool-check", json={"task": "x", "tools": ["no_such_tool"]})
    assert response.status_code == 400 and "Unknown tool: no_such_tool" in response.json()["detail"]


# --- Test conditions, the flow's "sent" messages, and the docstring view -------------------------

def test_a_run_is_compared_with_its_test_condition():
    expect = {"tool": "factual_lookup", "args": {"query": "transistor"}, "answer_contains": ["1947"], "status": "pass"}
    assert interface.check_expectations(expect, "pass", "factual_lookup", {"query": "Transistor invention"}, "In 1947.").ok
    verdict = interface.check_expectations(expect, "error", "scrape_urls", {"urls": "x"}, "")
    assert verdict.problems == [
        "Expected the tool factual_lookup, but it called scrape_urls.",
        "Expected the argument 'query' to contain 'transistor', but it was not given.",
        "Expected the answer to contain '1947', but it was '(none)'.",
        "Expected the run to end with pass, but it ended with error."]
    assert interface.check_expectations({}, "error", "", None, "").ok, "an empty condition expects nothing"


def test_the_trace_shows_what_python_sent_before_each_reply():
    ask, _ = scripted({"tool": "factual_lookup", "args": {"query": "t", "source": "google"}}, CALL, ANSWER)
    call_tool, _ = tools([FOUND])
    run = interface.run_micro_tool("When?", {"factual_lookup": LOOKUP}, ask, call_tool)
    asks = [step for step in run.trace if step["step"].startswith("ask_")]
    assert [m["role"] for m in asks[0]["sent"]] == ["system", "user"] and "Task: When?" in asks[0]["sent"][1]["content"]
    assert [m["role"] for m in asks[1]["sent"]] == ["user"] and '"status": "fail"' in asks[1]["sent"][0]["content"], \
        "only what is new since the last reply: the send-back"
    assert '"status": "pass"' in asks[2]["sent"][0]["content"] and "1947" in asks[2]["sent"][0]["content"]


def test_the_routes_show_docstrings_and_keep_test_conditions(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from orchestration import logic_orchestration
    from server import app

    host = logic_orchestration.steps_host
    monkeypatch.setattr(type(host), "TESTS_DIR", tmp_path)
    client = TestClient(app)
    spec = client.get("/api/orchestration/micro/tool-spec/factual_lookup").json()
    assert spec["signature"].startswith("factual_lookup(query") and spec["docstring"].startswith("Look up facts")
    assert spec["returns"]["results"]["is_list"] and spec["params"]["source"]["choices"][0] == "wikipedia"
    assert client.get("/api/orchestration/micro/tool-spec/nope").status_code == 404
    case = {"name": "Transistor", "task": "When was the transistor invented?", "tools": ["factual_lookup"],
            "expect": {"tool": "factual_lookup", "answer_contains": ["1947"]}}
    assert client.get("/api/orchestration/micro/tests/factual_lookup").json()["cases"] == []
    saved = client.put("/api/orchestration/micro/tests/factual_lookup", json={"cases": [case]}).json()["cases"]
    assert saved[0]["expect"] == {"tool": "factual_lookup", "args": {}, "answer_contains": ["1947"]}
    assert json.loads((tmp_path / "factual_lookup.json").read_text(encoding="utf-8"))["cases"] == saved
    assert client.get("/api/orchestration/micro/tests/..%2Fx").status_code in (400, 404)
    ask, _ = scripted(CALL, ANSWER)
    monkeypatch.setattr(host, "ask_with", lambda model: ask)
    monkeypatch.setattr(host, "call_tool", lambda name, args: FOUND)
    body = client.post("/api/orchestration/micro/tool-check", json={**case, "expect": {"answer_contains": ["1950"]}}).json()
    assert body["status"] == "pass" and body["expectation"] == {
        "status": "fail", "problems": ["Expected the answer to contain '1950', but it was 'In 1947.'."]}
