# Novous

Novous is a local-first workspace for building and running AI agents and squads.
It combines a FastAPI backend with a browser-based interface, agent and tool
management, knowledge retrieval, scratchpad memory, and a CodeBuilder workflow.

## Run locally

```bash
python -m pip install -r requirements.txt
python server.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The default host and port
can be changed with `PROJECT_MANAGER_HOST` and `PROJECT_MANAGER_PORT`.

Agent inference uses the configured Ollama models. Start Ollama and make sure
the models selected in Novous are available before running agents. The web
interface and non-inference features can be explored without running a squad.

## What’s included

- **Agents and tools:** Configure primary agents, sub-agents, prompts, and tools.
  The tool catalog and selectors group tools by purpose; unknown or newly promoted
  tools appear under Other tools. Categories do not change tool permissions.
- **Squads:** Build an ordered workflow with one lead and sequential sub-agent
  steps. Each step receives the task and the preceding step’s result, rather
  than the full conversation history. The lead synthesizes the final result.
- **Squad Development:** Create squad-local agents, edit generic prompts and tools,
  design outcome-based handoffs and callbacks, and run saved flows with a three-step limit.
  Skill ideas in the lab are notes, not executable skills.
- **Skills for agents:** Fixed Python scripts in
  `library/skills-for-agents/<kind>/<category>/<skill>/` (kinds: `squad`, `agents`,
  `subagents`, `micro-agents`) that an agent runs with the `run_skill` tool instead of
  writing code. Each run asks in two windows where its output goes and which folder
  holds the assets the agents build with (see `library/skills-for-agents/readme-skills.md`).
- **CodeBuilder:** Plan, build, test, and troubleshoot code through a controlled
  pipeline.
- **Knowledge and memory:** Search indexed knowledge sources and use scratchpads
  for agent notes and run-scoped handoffs.
- **Workspace utilities:** Edit files, manage sandboxed files, and use the test
  environment and tool workbench.

Squad runs are serialized to reduce local model contention. Ollama chat and
embedding requests also share a process-local inference lock. These controls
do not coordinate with other Novous processes or external Ollama clients.

## Project layout

| Path | Purpose |
| --- | --- |
| `core_engine/` | Agent runtime, tools, model integration, and core APIs |
| `orchestration/` | Ordered squad execution, CodeBuilder pipeline, and run telemetry |
| `squads/` | Squad definitions and squad-folder management |
| `squad_developement/` | Squad Development API, design modules, and local squad files |
| `library/` | Agent (`.md`) and sub-agent (`.yaml`) definitions in `squads/`, `agents/` and `uncategorized/` subfolders |
| `ragMemory/` | Doorway to the standalone RAG-Memory app (`C:\Rag-memory`): same knowledge functions and `/api/rag/*` routes, served by its daemon |
| `mcpServers/` | MCP client: connects to independent MCP servers and adds their tools to the tool library |
| `scratchpadMemory/` | Agent, coding, and squad-run scratchpads |
| `codebuilder/` | Code execution and sandbox terminal |
| `test_environment/` | Test environment and tool workbench |
| `frontend/` | Browser interface |
| `tests/` | Automated tests |
| `app_documentation/` | Application overview and generated snapshots |

## Tests

Run the automated test suite with:

```bash
python -m pytest
```

The orchestration component has additional design and API notes in
[orchestration/README_orchestration.md](orchestration/README_orchestration.md).
The Squad Development workflow is described in
[squad_developement/README.md](squad_developement/README.md).
The maintained application overview is in
[app_documentation/README.md](app_documentation/README.md).
