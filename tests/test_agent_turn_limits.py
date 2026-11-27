"""Agent turn limits used by Lead runs: a stop check and a deadline between rounds, per-round
context reports, and serialized_ollama_chat's timeout. Chat turns set none of these and must
behave exactly as before."""

import sys
import threading
import time

import httpx
import pytest

from core_engine import logic_core_engine
from core_engine.logic_core_engine import MODEL_INFERENCE_LOCK, Agent, AgentTurnStopped, serialized_ollama_chat
from core_engine.schemas_core_engine import AgentProfile


def echo(text: str) -> str:
    """Echo the text back."""
    return text


TOOL_ROUND = {"message": {"role": "assistant", "content": "Looking it up",
                          "tool_calls": [{"function": {"name": "echo", "arguments": {"text": "hi"}}}]},
              "prompt_eval_count": 500, "eval_count": 10}
FINAL = {"message": {"role": "assistant", "content": "done"}, "prompt_eval_count": 650, "eval_count": 5}


class ScriptedModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


@pytest.fixture
def model(monkeypatch):
    def install(replies):
        scripted = ScriptedModel(replies)
        monkeypatch.setattr(logic_core_engine, "serialized_ollama_chat", scripted)
        return scripted
    return install


def make_agent() -> Agent:
    return Agent(model="test-model", tools=[echo], profile=AgentProfile(id="worker", mode="agent"))


# --- Agent.think ---------------------------------------------------------------------------

def test_chat_turns_are_unchanged_without_the_hooks(model):
    scripted = model([TOOL_ROUND, FINAL])
    assert make_agent().think("go") == "done"
    assert all("timeout" not in call for call in scripted.calls)


def test_should_stop_ends_the_turn_before_the_next_round(model):
    scripted = model([TOOL_ROUND, FINAL])
    agent = make_agent()
    agent.should_stop = lambda: len(scripted.calls) >= 1

    with pytest.raises(AgentTurnStopped) as stopped:
        agent.think("go")
    assert stopped.value.reason == "cancelled"
    assert stopped.value.partial == "Looking it up"
    assert len(scripted.calls) == 1


def test_the_deadline_bounds_each_call_and_a_timeout_becomes_timed_out(model):
    scripted = model([TOOL_ROUND, TimeoutError("The model did not answer within 5 s.")])
    agent = make_agent()
    agent.deadline = time.monotonic() + 50

    with pytest.raises(AgentTurnStopped) as stopped:
        agent.think("go")
    assert stopped.value.reason == "timed_out"
    assert "did not answer" in str(stopped.value)
    assert 0 < scripted.calls[1]["timeout"] <= scripted.calls[0]["timeout"] <= 50


def test_an_expired_deadline_stops_before_calling_the_model(model):
    scripted = model([FINAL])
    agent = make_agent()
    agent.deadline = time.monotonic() - 1
    with pytest.raises(AgentTurnStopped, match="ran out of time"):
        agent.think("go")
    assert scripted.calls == []


def test_on_round_reports_every_model_call(model):
    model([TOOL_ROUND, FINAL])
    agent = make_agent()
    agent.num_ctx = 8192
    rounds = []
    agent.on_round = rounds.append
    agent.think("go")
    assert [(r["round"], r["estimated_tokens"], r["measured"], r["num_ctx"]) for r in rounds] == \
        [(1, 500, True, 8192), (2, 650, True, 8192)]


def test_a_failing_report_never_breaks_the_turn(model):
    model([FINAL])
    agent = make_agent()
    agent.on_round = lambda info: 1 / 0
    assert agent.think("go") == "done"


# --- serialized_ollama_chat timeout -------------------------------------------------------

class FakeOllama:
    def __init__(self, error=None):
        self.error = error
        self.timeouts = []

    def chat(self, **kwargs):
        return {"plain": True}

    def Client(self, timeout=None):
        outer = self
        outer.timeouts.append(timeout)

        class Client:
            def chat(self, **kwargs):
                if outer.error:
                    raise outer.error
                return {"timeout": timeout}
        return Client()


def test_without_a_timeout_the_module_chat_is_used(monkeypatch):
    monkeypatch.setitem(sys.modules, "ollama", FakeOllama())
    assert serialized_ollama_chat(model="m", messages=[]) == {"plain": True}


def test_a_timeout_bounds_the_request_and_maps_http_timeouts(monkeypatch):
    fake = FakeOllama(error=httpx.ReadTimeout("slow"))
    monkeypatch.setitem(sys.modules, "ollama", fake)
    with pytest.raises(TimeoutError, match=r"did not answer within 5\.0 s"):
        serialized_ollama_chat(model="m", messages=[], timeout=5)
    assert 1 <= fake.timeouts[0] <= 5
    assert MODEL_INFERENCE_LOCK.acquire(timeout=1), "the lock is released after a timeout"
    MODEL_INFERENCE_LOCK.release()


def test_waiting_for_a_busy_model_times_out(monkeypatch):
    monkeypatch.setitem(sys.modules, "ollama", FakeOllama())
    holding, release = threading.Event(), threading.Event()

    def hold():
        with MODEL_INFERENCE_LOCK:
            holding.set()
            release.wait(5)

    worker = threading.Thread(target=hold)
    worker.start()
    holding.wait(5)
    try:
        with pytest.raises(TimeoutError, match="Waited"):
            serialized_ollama_chat(model="m", messages=[], timeout=0.2)
    finally:
        release.set()
        worker.join()
