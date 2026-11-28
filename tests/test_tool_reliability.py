"""Squad agents that use their tools reliably: a fake "report_success" reply gets one correction,
notes a member saves join its result, reminders reach squad turns, members with knowledge tools are
told the branches (and the squad's own branch is the default), and the Ask the user and Knowledge
search steps Novous runs itself in Lead squads. Models and the RAG daemon are stubbed."""

import json

import pytest


from core_engine import logic_core_engine
from core_engine.logic_core_engine import Agent
from core_engine.schemas_core_engine import AgentProfile
from orchestration import logic_orchestration
from orchestration.logic_orchestration import LeadPattern, subagent_runner
from ragMemory import interface_ragMemory as rag
from scratchpadMemory.logic_scratchpadMemory import squad_scratchpad
from squads.logic_squads import squad_architect
from squads.schemas_squad_folders import PipelineDraft, SquadFolderSave
from tests.test_lead_pattern import (  # noqa: F401  (pytest fixtures)
    FINAL, FakeModel, delegate, entries, finish, lead, library, members, run, save_squad,
)

FAKE = json.dumps({"name": "report_success", "arguments": {"message": "Saved to the scratchpad."}})


# --- Fake tool calls get one correction ------------------------------------------------------

def agent_with(monkeypatch, replies, with_tools=True):
    model = FakeModel(replies)
    monkeypatch.setattr(logic_core_engine, "serialized_ollama_chat", model)

    def read_file(path: str) -> str:
        """Read a file."""
        return "file text"

    profile = AgentProfile(id="worker", name="Worker", mode="agent", system_prompt="You work.",
                           tools=["read_file"] if with_tools else [])
    agent = Agent(model="any", tools=[read_file] if with_tools else [], profile=profile)
    agent.correct_fake_calls = True
    return agent, model


def test_a_reply_that_is_only_a_fake_call_gets_one_correction(monkeypatch):
    agent, model = agent_with(monkeypatch, [FAKE, "The plan:\n### Step one\nRead the sources."])
    assert agent.think("Make the plan.") == "The plan:\n### Step one\nRead the sources."
    assert len(model.calls) == 2
    # The fake model keeps a reference to the growing message list: find the correction in it.
    correction = next(m for m in model.calls[1]["messages"] if "There is no tool named" in str(m.get("content")))
    assert correction["role"] == "user"
    assert correction["content"].startswith("There is no tool named report_success. Your tools are: read_file.")
    assert "reply with the result itself" in correction["content"]
    assert agent.failures["unknown_tool"] == 1


def test_only_one_correction_and_only_for_whole_fake_replies(monkeypatch):
    agent, model = agent_with(monkeypatch, [FAKE, FAKE])
    assert agent.think("Go.") == FAKE, "a second fake is accepted: one correction per turn"
    assert len(model.calls) == 2

    prose = 'Done. The call looked like {"name": "x", "arguments": {}} in the log.'
    agent, model = agent_with(monkeypatch, [prose])
    assert agent.think("Go.") == prose and len(model.calls) == 1, "prose with a JSON example is a real answer"

    agent, model = agent_with(monkeypatch, [FAKE])
    agent.correct_fake_calls = False
    assert agent.think("Go.") == FAKE and len(model.calls) == 1, "outside squad runs nothing changes"

    fenced = "```json\n" + FAKE + "\n```"
    agent, model = agent_with(monkeypatch, [fenced, "Real text."], with_tools=False)
    assert agent.think("Go.") == "Real text.", "an agent without tools is corrected too"
    assert any("Your tools are: none." in str(m.get("content")) for m in model.calls[1]["messages"])


# --- Notes a member saves are part of its result ---------------------------------------------

def test_notes_a_member_saves_during_its_task_join_its_result(library, lead, monkeypatch):
    save_squad()
    lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"), finish(), FINAL])
    prompts = {}

    def turn(agent_id, prompt, parameters=None, trace_id=None, **hooks):
        prompts[agent_id] = prompt
        if agent_id == "researcher":
            squad_scratchpad.post(trace_id, "researcher", "note", "Detailed plan", "Step one: read the sources.")
            squad_scratchpad.post(trace_id, "researcher", "note", "Echo", "This text is already in the reply.")
            return f"{FAKE}\nThis text is already in the reply."
        return "writer done"

    monkeypatch.setattr(subagent_runner, "run_agent_turn", turn)
    trace_id = run().trace_id

    result = next(entry["content"] for entry in entries(trace_id, "result") if entry["title"] == "T1 result (done)")
    assert result.endswith("Notes saved during this task:\n### Detailed plan\nStep one: read the sources.")
    assert "### Echo" not in result, "a note the reply already holds is not repeated"
    assert "Step one: read the sources." in prompts["writer"], "the next step sees the saved work"


# --- Reminders reach squad member turns ------------------------------------------------------

def test_an_agents_reminder_reaches_its_squad_turns(library, monkeypatch):
    save_squad()
    path = library / "squads" / "research" / "researcher.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "type: subagent", "type: subagent\nremind_every_turn: true\ntool_reminder: Search the knowledge base first.", 1),
        encoding="utf-8")
    seen = []
    monkeypatch.setattr(logic_orchestration.Agent, "think", lambda self, message: seen.append(message) or "ok")
    subagent_runner.run_agent_turn("researcher", "Find sources.")
    assert seen == ["Find sources.\n\n[Reminder] Search the knowledge base first."]


# --- Knowledge: members are told the branches; the squad's branch is the default -------------

BASES = [
    {"id": "b1", "name": "Jesus", "active": True, "selected": True, "documents": 61},
    {"id": "b2", "name": "Bus410", "active": True, "selected": False, "documents": 87},
    {"id": "b3", "name": "Old", "active": False, "selected": False, "documents": 3},
]


def test_members_with_knowledge_tools_are_told_the_branches(library, lead, members, monkeypatch):
    monkeypatch.setattr(logic_orchestration.rag, "list_knowledge_sources", lambda: BASES)
    save_squad(tools={"researcher": ["search_knowledge_branch"]})
    lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"), finish(), FINAL])
    run()

    researcher, writer = (prompt for _, prompt in members.calls)
    assert "Knowledge you can search:\nBranches (name, id, indexed documents):" in researcher
    assert '- "Jesus" (id b1, 61 documents) - used when knowledge_branch_id is empty' in researcher
    assert '- "Bus410" (id b2, 87 documents)\n' in researcher
    assert "Old" not in researcher, "archived branches are left out"
    assert 'call search_knowledge_branch with a short query' in researcher
    assert "Knowledge you can search" not in writer, "a member without knowledge tools is not told"
    assert "Reply with your result itself, the full content, not a function call" in writer


def test_the_squads_own_branch_is_the_default(monkeypatch):
    assert '"Bus410" (id b2, 87 documents) - used when' in (
        monkeypatch.setattr(logic_orchestration.rag, "list_knowledge_sources", lambda: BASES)
        or LeadPattern.knowledge_text("b2"))
    calls = []
    monkeypatch.setattr(rag, "_request", lambda method, path, **kwargs: calls.append((path, kwargs)) or {"documents": []})
    rag.search_knowledge("career change")
    with rag.default_branch("b2"):
        assert rag.default_branch_id() == "b2"
        rag.search_knowledge("career change")
        rag.list_documents()
        rag.search_knowledge("explicit", source_id="b1")
    assert rag.default_branch_id() == ""
    assert [kwargs.get("json", {}).get("base_id") for path, kwargs in calls if path == "/api/rag/search"] == ["", "b2", "b1"]
    assert calls[2][1]["params"] == {"base_id": "b2"}


# --- Novous steps in Lead squads -------------------------------------------------------------

def save_with_steps(*steps, knowledge_branch=""):
    members = [{"agent_id": step, "name": step, "tools": [], "prompt": None} for step in steps]
    members.append({"agent_id": "writer", "name": "Writer", "description": "writes the report",
                    "prompt": "# Writer\n\n## Role\nWrite the report."})
    ids = [*steps, "writer"]
    edges = [["START", ids[0]], *[[a, b] for a, b in zip(ids, ids[1:])], ["writer", "FINISH"]]
    squad_architect.save_folder("research", SquadFolderSave(
        name="Research", objective="Answer research questions.", knowledge_branch=knowledge_branch,
        lead={"agent_id": "research-lead", "name": "Research Lead", "prompt": "# Research Lead\n\n## Role\nYou lead."},
        members=members, pipeline=PipelineDraft(nodes=[{"agent": agent} for agent in ids], edges=edges),
    ))


def test_the_lead_asks_the_user_through_the_ask_the_user_step(library, lead, members, monkeypatch):
    save_with_steps("questionnaire")
    asked = []

    def window(questions):
        asked.append(json.loads(questions))
        return json.dumps({"status": "success", "answers": {"q1": "Long term", "q2": "Retail store manager"}})

    monkeypatch.setattr(LeadPattern, "questionnaire_window", staticmethod(window))
    model = lead([delegate("questionnaire", "1. Is your goal short-term or long-term?\n2. What is your current job?"),
                  delegate("writer", "Write the plan"), finish(), FINAL])
    response = run()

    assert asked == [{"q1": "Is your goal short-term or long-term?", "q2": "What is your current job?"}]
    result = next(entry["content"] for entry in entries(response.trace_id, "result"))
    assert result == ("The user answered these questions:\n\nQ: Is your goal short-term or long-term?\nA: Long term"
                      "\n\nQ: What is your current job?\nA: Retail store manager")
    assert "A: Retail store manager" in members.calls[0][1], "the writer gets the answers"
    lead_view = model.calls[0]["messages"][1]["content"]
    assert "| questionnaire | Novous step: asks the user the questions you write in the task" in lead_view


def test_ask_the_user_without_questions_fails_the_task(library, lead, members, monkeypatch):
    save_with_steps("questionnaire")
    monkeypatch.setattr(LeadPattern, "questionnaire_window", staticmethod(lambda questions: pytest.fail("no pop-up without questions")))
    lead([delegate("questionnaire", "Find out what they want"), finish("blocked"), FINAL])
    response = run()
    result = next(entry["content"] for entry in entries(response.trace_id, "result"))
    assert result.startswith("Failed: There are no questions to ask")


def test_the_knowledge_search_step_returns_readable_passages(library, lead, members, monkeypatch):
    save_with_steps("rag-retriever", knowledge_branch="b2")
    seen = []

    def search(query, parameters):
        seen.append((query, rag.default_branch_id()))
        return json.dumps({"subagent_id": "rag-retriever", "status": "success", "payload": {
            "query": query, "knowledge_branch_id": "b2", "knowledge_branch_name": "Bus410",
            "results": [{"path": "C:/docs/resume.md", "score": 0.82, "content": "Retail manager,\n12 years."},
                        {"path": "C:/docs/goals.md", "score": 0.61, "content": "Wants AI consulting."}]}})

    monkeypatch.setattr(logic_orchestration.rag_retriever, "run", search)
    model = lead([delegate("rag-retriever", "career change retail to AI consulting"),
                  delegate("writer", "Write the plan"), finish(), FINAL])
    response = run()

    assert seen == [("career change retail to AI consulting", "b2")], "the squad's branch is searched"
    result = next(entry["content"] for entry in entries(response.trace_id, "result"))
    assert result.startswith('Found 2 passages in "Bus410" for "career change retail to AI consulting":\n'
                             "1. C:/docs/resume.md (score 0.82)\n   Retail manager, 12 years.")
    assert "Wants AI consulting." in members.calls[0][1]
    assert "| rag-retriever | Novous step: searches the knowledge base" in model.calls[0]["messages"][1]["content"]


@pytest.mark.parametrize("text, expected", [
    ("1. Is it short-term?\n2) What is your job?", ["Is it short-term?", "What is your job?"]),
    ("- Goal horizon? Budget?", ["Goal horizon?", "Budget?"]),
    ('{"q1": "One?", "q2": "Two?"}', ["One?", "Two?"]),
    ('["Alpha?", "Beta?"]', ["Alpha?", "Beta?"]),
    ("Question: Section [Monitoring]\nQuestion: What metrics?", ["Section [Monitoring]", "What metrics?"]),
    ("Find out what they want.", []),
])
def test_questions_are_read_from_a_task_or_a_result(text, expected):
    assert list(LeadPattern.parse_questions(text).values()) == expected


def test_the_save_keeps_the_knowledge_branch_and_accepts_novous_steps(library):
    save_with_steps("questionnaire", "rag-retriever", knowledge_branch="b2")
    folder = library / "squads" / "research"
    definition = json.loads((folder / "squad.json").read_text(encoding="utf-8"))
    assert definition["knowledge_branch"] == "b2"
    assert definition["members"] == ["questionnaire", "rag-retriever", "writer"]
    assert not (folder / "questionnaire.yaml").exists() and not (folder / "rag-retriever.yaml").exists()
    detail = squad_architect.folder_detail("research")
    assert detail["nodes"]["rag-retriever"]["kind"] == "programmatic"
    assert (detail["nodes"]["questionnaire"]["name"], detail["squad"]["knowledge_branch"]) == ("Ask the user", "b2")
