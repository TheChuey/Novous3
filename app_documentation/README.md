# Novous application guide

Novous is a local-first agent workspace. A FastAPI application serves the
browser interface and mounts component APIs; the components separate request
interfaces, schemas, and service logic.

## Main components

| Component | Responsibility |
| --- | --- |
| `core_engine/` | Agent runtime, tools, model integration, and core APIs |
| `orchestration/` | Squad runs (ordered and Lead-driven), the CodeBuilder pipeline, and telemetry |
| `squads/` | Squad definitions, squad folders (`library/squads/<id>/squad.json`) and the builder's save |
| `novous_steps/` | Python checks on what models produce: tool specs read from docstrings, input/output/claims checks, the micro agent ↔ Python bridge, and the built-in pipeline steps (Check citations, Build references). Standard library only; Novous imports `novous_steps.interface` |
| `micro_agents/` | Micro agents: small one-job LLM helpers (YAML definitions in `library/micro_agents/`) attached to sub-agents and the Lead, and the micro tools in `micro_agents/micro_tools/`. Novous imports `micro_agents.interface` |
| `library/` | The agent library: agents (`.md`) and sub-agents (`.yaml`) in subfolders, plus extra source folders |
| `ragMemory/` | Doorway to the standalone RAG-Memory app (`C:\Rag-memory`): knowledge functions and `/api/rag/*` forwarded to its daemon |
| `mcpServers/` | MCP client: tools found on MCP servers (such as RAG-Memory's) join the tool catalog |
| `scratchpadMemory/` | General, coding, and run-scoped scratchpad data |
| `codebuilder/` | Code editing, execution, and sandbox terminal |
| `test_environment/` | Test environment and tool workbench |
| `frontend/` | Static browser UI |
| `tests/` | Automated tests |

## Squad execution

A squad runs in one of two patterns.

**Ordered squads** (`sequential`): the orchestrator runs the sub-agent steps in a fixed order.
- Fanout and router pattern names received through older API configurations are normalized to this
  workflow.
- Each sub-agent receives the task and only the immediately preceding sub-agent's `result` handoff.
- If a sub-agent returns text without writing that handoff, the orchestrator records the text under
  that sub-agent's name with the title `result`.
- The lead receives the final handoff for synthesis, not the full run transcript.

**Lead-driven squads** (`lead`): the Lead decides the work and Novous runs the mechanics.
- **The pipeline:** each squad has a graph of allowed moves, START → sub-agents → FINISH, drawn in the
  Squad folders builder.
- **The cycle:** each cycle the Lead reviews the latest result and returns a JSON decision, either
  delegate (agent, task, expected output) or finish (complete or blocked). Ollama's `format`
  enforces that JSON.
- **What Novous does:**
  - validates the decision against the graph and the limits;
  - starts the chosen sub-agent with the objective, its task and the previous result;
  - saves every reply to the run's squad scratchpad and keeps a task ledger;
  - repeats the cycle;
  - after Finish, runs a separate turn in which the Lead writes the final answer.
- **Unfinished work:** a member reply that starts with `BLOCKED`, or a turn that exhausts its tool
  rounds, fails the task before micro agents run. The Lead receives the failure and the pipeline
  position does not advance.
- **Prompts:** the Lead's prompt names its sub-agents but never says how to call them. A sub-agent's
  prompt only describes its job: Novous gives it its input and saves its reply.
- **Limits:** max cycles, calls per agent, retries for invalid decisions, timeouts for the Lead, each
  agent and the whole run, and cancel. All have defaults and can be set per squad.
- **Micro agents:** after a sub-agent's turn, the micro agents attached to it check its result in
  parallel.
  - A checker's fail fails the task with the exact reasons. The Lead can send the sub-agent back, and
    the sub-agent is shown the reasons.
  - An editor's checked edit becomes the work.
  - The Lead's micro pairs run on every result, and both answers go into the Lead's notes.
  - Every result is posted to the squad scratchpad as kind `check`, with the tools that ran.
  - See [Micro agents](#micro-agents) below.
- **Live evidence:** every tool call's result is kept as it happens, with its arguments and the agent,
  in `TOOL_EVIDENCE`. The Novous steps and micro agents check against it, never against what a model
  says it found.
- **The spec:** [../orchestration/LEAD_ORCHESTRATION.md](../orchestration/LEAD_ORCHESTRATION.md)
  covers the decision format, the controls and the builder.

Prompts remain editable for experimentation.

Squad runs use a single background worker, and Ollama chat and embedding
requests share a process-local lock. This reduces simultaneous local model work
but does not serialize requests from other application processes or external
Ollama clients.

The Code Development Squad uses its dedicated plan → build → test → fix
pipeline. Its steps are orchestrated by Novous rather than delegated dynamically
between agents.

## Squad folders (the squad builder)

Each squad lives in `library/squads/<id>/`. Its `squad.json`, with `"pattern": "lead"`, is the
definition and the registration, next to the Lead (`.md`) and its sub-agents (`.yaml`). The
**Squad folders** page is where squads are built. The Squads page's **+ New squad** opens it.

- **Canvas:**
  - The Lead sits on top, with START → sub-agents → FINISH below. Dashed arcs are rework edges.
  - Drag from a step's ● handle to connect it to the next step. Drop a new agent onto an arrow to
    insert it there.
  - Use the **×** on a selected agent, or **Delete**, to remove the Lead or a sub-agent. A deleted
    agent's file moves to `library/.trash` on save.
- **Order of execution:** a strip under the canvas shows the numbered steps. Drag them, or use ‹ ›, to
  reorder; the pipeline follows. Each sub-agent also has a "Step n of m" choice.
- **Inspector:** per agent, the name, description, model, call limit, timeout, tools and prompt. The
  tools come from every category except `call_subagent`. **New tool…** builds a tool in the Tool
  Builder and gives it to that agent.
  - **ID:** any agent stored in the squad's folder can get a new id, in the inspector or in the Squad
    Prompt Starter's Setup. The canvas tags it *renamed* until you save.
  - The save renames its file and keeps every setting in it. The old file moves to `library/.trash`.
  - Agents whose files live outside the folder, built-in squads, and agents another squad also uses
    keep their id.
- **Squad Prompt Starter:** clicking an agent (or the toolbar's **Squad Starter**) opens a pop-up for
  designing the Lead and its sub-agents, with the prompt in the Monaco editor.
  - **Roster:** the Lead, then the sub-agents that report to it. Clicking one switches to it.
    - **Micro agents are nested** under the agent they belong to, each on a branch line in its own
      colour. The Lead's pairs appear under the Lead, shown as "A ∥ B".
    - Clicking a micro agent puts its **YAML** in the editor. The panel shows what it is attached to,
      its job and tools, whether it is valid (re-checked as you type), and **the exact prompt it gets**.
    - **Save micro agent** writes the YAML; it is separate from Save squad. **Test…** opens the maker.
  - **Setup** follows the squad pattern: name, role, description, the squad objective and
    responsibilities (the Lead) or reports to (a sub-agent), and tools. Role and Responsibilities are the prompt's own sections.
    **Draft with AI** suggests text for them and for the description.
  - **Tools in the prompt:** choosing or removing tools, in Setup or in the inspector, updates the
    prompt's `## Available Tools` section at once. Each tool is listed with its description and
    parameters, exactly as saving writes it. Ctrl+Z undoes it.
    - A `## Tools` section is that same section: saving replaces it.
    - With no tools, the section goes.
  - **Build** writes the prompt's remaining sections one at a time, in order.
    - Each section is written with the sections before it as context and the rule not to repeat
      them.
    - A reply that still repeats earlier lines is flagged.
    - **+ Section** injects a new section into the build, and it can be saved for reuse.
    - Replies use `###` sub-headings and plain text: no numbered lists, bold, italics or backticks.
  - **Output format** puts a standard format into `## Output Format`: Text, Markdown or HTML,
    optionally with a structure such as the built-in Universal Agent Handoff or one you saved.
  - **Tidy format** converts sections written earlier into that style.
  - **Making agents use their tools:** see [AGENT_TOOLS_GUIDE.md](AGENT_TOOLS_GUIDE.md). It covers the Checks
    (builder and Squad Starter), **+ Novous step** (Ask the user, Knowledge search, Save to file), the squad's
    **Knowledge branch**, the **Tool use** settings (Remind every turn, Require a tool call), tool-aware
    Build, and what Novous fixes at run time.
  - Names and descriptions turn straight quotes into “ ” and line breaks into spaces as you type,
    because the save refuses them.
  - **What it remembers:** every edit goes into the squad's draft as you type. It reopens on the agent,
    tab and step you left.
  - **Save squad** saves from the pop-up.
- **Prompt Starter:** the inspector's **Open in Prompt Starter** opens the general Prompt Starter in
  its pop-out window.
  - The agent's name, role and tools show as frontmatter, so **+ Add tools** works for sub-agents.
  - Edits come back to the builder by themselves.
  - **Save squad** saves from the window.
  - The **Lead** and **Lead squad sub-agent** templates are in its template list.
- **Saving:** **Save squad** writes the Lead, the sub-agents with their tools, and `squad.json` in one
  call, and rolls everything back if a step fails.
  - Until then, unsaved work is kept as a draft (`.builder-draft.json`, gitignored).
  - The draft is restored when the squad is reopened, even while the squad is still incomplete.
- **Test run:** saves if needed, starts the run and opens the live squad scratchpad.
- **Scratchpad** (under the squad list): the Chat Console's **View scratchpad**, **Save scratchpad**
  and **Clear scratchpad** buttons for the agent scratchpad, built from the same shared module
  (`agent_scratchpad.js`).
  - **Squad Entries** and **Context Window** open the squad scratchpad on the open squad's newest run,
    in its Entries or Context window view. A squad with no runs yet gets a note, and the newest run
    is shown instead.
- **Micro agents:** **+ Micro agent…** in the toolbar, or the **Micro agents** section of a sub-agent's
  inspector, attaches one (see [Micro agents](#micro-agents)).
- **Test micro agent** (toolbar): runs one micro agent on one tool and shows each step. Python checks the
  call against the tool's docstring and the answer against the real result.
  - **Test conditions:** saved tasks with an expected tool, arguments, answer and verdict, in
    `library/micro_tests/<tool>.json`. **Run all** compares every run with its condition.
  - **Flow:** what Python sent the micro agent, what it replied, and each check. **Compare runs:** every
    run in one table. **Docstrings:** each tool's docstring next to what Python reads from it.
- **Layout:** the page uses the whole window. Drag the bars between the squad list, the canvas and the
  inspector to resize them.

Squad members that have `read_squad_scratchpad` or `write_squad_scratchpad` get a **Squad notepad**
section in each task. It lists the entries they can read, with the exact agent and title, and says
that their reply is already saved, so their prompts never have to explain the notepad.

## Micro agents

A micro agent is a small LLM helper with **one job** and up to five tools of its own. It looks at one
item at a time and replies in a fixed JSON shape, and **Python checks every answer** before it counts.
The code is the `micro_agents/` component; its README covers the details.

- **Definitions** are YAML files: shared ones in `library/micro_agents/<id>.yaml`, a squad's own in
  `library/squads/<id>/micro/`. New ones start from `_template.yaml`, the generic micro agent prompt.
  - **Roles:** `checker` (pass, fail or unclear, with exact quotes), `editor` (a rewrite that may not
    add facts) and `finder` (finds something with a tool).
  - **Built-ins:** tool-call tester, fact checker, citation checker, code reviewer, editor.
  - A failed check is sent back once; after two tries the item ends in error.
- **In a squad:**
  - Attached to a **sub-agent**, up to 4 run in parallel on its result after every turn. They show as
    coloured chips under it on the canvas, joined by straight lines, each in its own colour.
  - Attached to the **Lead**, they come in **pairs** (up to 3). Both run on every sub-agent result, and
    the Lead receives both answers and whether they agree.
  - Saved in `squad.json` as `pipeline.micro`; `validate_pipeline` checks the targets and ids.
  - **Parallel, honestly:** tool calls run in parallel, but local model calls take turns behind the
    model lock.
- **The sub-agent knows about them:**
  - the builder keeps a **`## Micro Agents`** section in its prompt: who checks its result, how to pass,
    and how to ask first;
  - it gets the **`ask_micro_agent`** tool, to have one of its micro agents check a draft mid-turn, at
    most twice per task. Small models often skip this optional call.
- **Micro tools** (`micro_agents/micro_tools/`): self-contained Python checks over what the run's tools
  really returned, shaped like any Novous tool, in five categories:

  | Category | Tools |
  | --- | --- |
  | Tool calls | `audit_tool_calls`, `check_claimed_tools`, `check_result_counts` |
  | Evidence | `search_evidence`, `verify_quotes`, `verify_numbers`, `check_links` |
  | Citations | `check_citations`, `list_citable_sources` |
  | Code | `check_python_syntax`, `check_imports`, `list_undefined_names` |
  | Text and editing | `diff_facts`, `check_required_sections`, `text_stats` |

  - A micro agent's **`always_run`** list names the micro tools Python runs on every item before it
    answers; their outputs are part of its evidence. The model may pick one of its other tools.
  - **`fail_when`** names `tool.field` findings from those automatic tools that cause an immediate
    failure without a model call. **`quotes_from: evidence`** requires checker quotes and factual
    references in the reason to come from evidence rather than the member's own result. Passing
    evidence quotes are shown to the Lead but are not added to the work saved by Save to file.
  - Novous gives each micro tool the run's evidence (`ctx`); the model passes only the other arguments.
- **Maker:** **New micro agent…** (canvas menu or Inventory) opens a YAML editor with **Validate**, the
  prompt it gets, its tools with **View Python code**, **Test** on pasted text, and **Save** to the
  shared library or to the squad.

The Python Flask squad in `library/squads/python-flask-squad/` uses an external local Flask skills
script and a shared interpreter with Flask and Ruff. Its definitions therefore need that local
script and environment to be available before the squad can run on another machine.

## Memory and context

Scratchpads have separate purposes: general agent recall, coding notes, and
run-scoped squad handoffs. Squad handoffs carry the agent identity, a title, and
content; run-scoped entries remain available in the scratchpad viewer. The
orchestrator passes only the relevant preceding result to each step to keep
model context focused.

The **squad scratchpad** viewer fills the browser window. It has two views:
- **Entries** lists everything a run recorded.
- **Context window** applies to Lead runs. For each model call it shows a token gauge, every part of
  what the call was given (changes since the last cycle are marked), and the decision or result.

While a run is going, the viewer follows it live, and it opens by itself when a Lead run starts. A−
and A+ change the text size in both views.

Clearing is per run or per squad:
- **Clear notepad**, and the **Clear** in the header, delete the selected run's notepad.
- **Clear all <squad> notepads** deletes every saved notepad of the selected run's squad
  (`DELETE /api/agent-memory/squad-scratchpads?squad_id=<id>`). Other squads keep theirs.
- Runs that are still going are kept.

Every scratchpad write tool (`write_chat_scratchpad`, `write_coding_scratchpad`,
`write_squad_scratchpad`) is paired with its matching read tool
(`read_chat_scratchpad`, `read_coding_scratchpad`, `read_squad_scratchpad`).
Both halves' docstrings name the pairing, state the write's exact return shape,
and require the caller to read its own entry back with the same `agent`/`title`
to verify the save before reporting success. Every agent whose prompt lists a
write tool now also lists its matching read tool, and each agent's instructions
spell out the required write-then-read-back-then-verify sequence. Custom tools
added through the Tool Workbench are steered toward the same convention — see
[the tool library guide](../docs/tool-library.md).

Repeated tool-call detection is not currently part of the squad workflow.

A system prompt's instructions lose influence as a chat session's message
history grows, and small local models can stop following a tool-use rule
after a few turns even though the rule is still present in the (now distant)
system message. An agent definition can set `remind_every_turn: true` plus a
`tool_reminder: "..."` string in its frontmatter (plain top-level keys, next
to `max_tool_rounds`) to have that reminder text appended to the outgoing
message on every turn, not just read once at session start.
`ChatService.prepare_agent_message` (`core_engine/logic_core_engine.py`)
applies this for any agent whose profile sets it, generalizing the
hardcoded RAG-retrieval handoff that already worked the same way for
`rag-presenter`/`knowledge`. Both chat entry points (`/api/chat` and
`/api/chat/stream`) call this before every turn, and the agent definition is
re-read from disk on every turn, so toggling the field in an agent's `.md`
file takes effect on the next message with no restart. The Prompt Starter's
*Remind every turn* checkbox sets it, and squad members get it in the Squad
Starter's *Tool use* settings; squad runs append it to each member's message
themselves. `require_tool_call: true` adds a backup check: a reply without a
tool call gets one correction ending with the reminder (and in squads, one
fresh turn, then a failed task). See AGENT_TOOLS_GUIDE.md.

## Knowledge

Indexing, the vector database and search run in the standalone **RAG-Memory**
app (`C:\Rag-memory`, with its own README). Novous starts it when needed and
registers as its owner, so it stops about 20 seconds after Novous stops. See
[the ragMemory guide](../ragMemory/README_ragMemory.md) for how Novous finds and
starts it.

The **Knowledge** tab has three parts:

- **Indexing:** the one scan job that runs at a time, with Pause, Stop and
  Resume, **Schedule resume** for a paused scan, and the Retry / Skip / Skip all
  choices when a file fails.
- **Sources** (the knowledge TOC): every source with its document and chunk
  counts. Badges show the default source and a scan in progress, and ⚠ marks a
  missing folder or warnings. Archived sources are grouped at the bottom.
- **The viewed source:** clicking a source shows its folder, Branch ID,
  warnings and file types. It has buttons for Make default, Index this source,
  Open folder, Rename, Archive or Restore, Clear index and Delete branch, plus
  the folder tree and **Add text to this source**.

Viewing a source never changes the **default** source, which is the one
searches use when no branch is named. RAG-Memory itself moves the default when a
source is added or restored, and when the default source is deleted; the status
line says when that happens. **Archive** keeps the folder and the index, but the
source is no longer scanned and can't be the default. Agents can still search it
by its ID. The Knowledge tab treats archived sources as read-only.

The **folder tree**, shared by the Knowledge tab and the Chat Console's
**Knowledge TOC** (`frontend/static/js/knowledge_tree.js`), shows every file in
the source folder grouped by subfolder. It comes from RAG-Memory's folder report
(`GET /api/rag/coverage?base_id=`). Each file is either indexed (type and chunk
count) or not indexed, with a reason: not indexed yet, changed, failed or
skipped in the last scan, no text, unsupported type, too large, or a Google Docs
link. Pasted text is grouped under "Added text", and indexed files that left the
folder are marked. A filter switches between All, Indexed and Not indexed, and
folders with missed files start open. The Chat Console's copy is read-only. With
an older RAG-Memory that has no folder report, the tree shows indexed documents
only.

RAG-Memory reads text and code files, `.pdf`, `.docx`, `.pptx`, `.odt` and
`.xlsx` through Docling, and old `.doc` files by converting them to `.docx`
with Microsoft Word when Word is installed. Other types are listed in the tree
as not indexed, with what to do (for example, save an `.xls` as `.xlsx`).

## Agent library

All prompts live in one `library/` folder (the former `subAgentLibrary/` was
merged into it). Primary agents are Markdown files with YAML frontmatter;
sub-agents are pure-YAML files. The folder is scanned recursively and organised
by purpose:

| Folder | Holds |
| --- | --- |
| `library/squads/<squad>/` | A squad's `squad.json`, its lead agent and its member sub-agents |
| `library/agents/<name>/` | A standalone agent plus the sub-agents it calls |
| `library/uncategorized/` | New prompts that are not filed yet (the default save location) |

Agent and sub-agent ids are global, so a file can be moved between folders
without breaking any squad or `call_subagent` reference. A sub-agent used in
several places may be **copied** into each folder that uses it, with a comment
at the top naming who uses it (for example `rag-retriever.yaml` in both
`squads/rag-squad/` and `agents/knowledge/`). Lookups follow "nearest copy
wins": a squad run prefers `library/squads/<squad>/` (else its lead's folder),
and a `call_subagent` prefers the calling agent's folder; listings show the
first copy in path order. Copies are independent files.

Extra folders or single files anywhere on disk can be added as **library
sources** in `library/library_paths.json` (Inventory → Sources, or **+ Source**
in the editor). A source is scanned recursively; its `.md` files with
frontmatter load as agents and its `.yaml` files with a `prompt` key load as
sub-agents. The built-in library wins an id clash with a source. On startup the
server registers every definition and records what it saw in hidden index
files (`library/.library_index.json`, `library/.subagent_index.json`), which
drive the "new since last sync" markers.

## Inventory

The Inventory (the **Inventory** tab, or the standalone `/inventory` page;
`?section=tools|toollib|library|subagent|micro|sources` opens a section) brings
together:

- **Tools**: the tool catalog with who uses each tool (including micro agents), an **Attach to…**
  picker, and View/Edit, Test in Workbench and Remove for library tools.
- **Tool library**: the Registered Tool Library list (formerly at the bottom of
  the Tool Workbench) with Edit/View, Load and Remove.
- **Agents** and **Sub-agents**: every definition with its folder, source, tools
  and a copies badge.
- **Micro agents**:
  - **Micro tools,** grouped by category. Each has its signature, an *auto* or *model picks* badge, its
    docstring next to what Python reads from it, the micro agents that use it, and **View Python
    code** (the tool's own function first, then its module).
  - **Micro agents:** each with its role, job, tools (*runs every time* marks `always_run`), and the
    squads and agents it is attached to. **View / edit YAML**, **Test…** and **New micro agent…** open
    the maker.
- **Sources**: the built-in library, shown folder by folder, and the extra
  library sources, which can be added or removed.

The Tools page is now the **Tool Builder** (wizard, drafts and the Tool
Workbench). The editor's right panel shows **Library Sources** with the same
folder grouping and **+ Prompt**, **+ Sub-agent** and **+ Source** buttons; the
separate Prompt Library and Sub-agent Library panels were removed. The squad
builder's lead and member steps group agents by source, with a filter and a
link to manage sources.

## Agent creation

Every place that creates an agent or sub-agent first asks where to save it: the editor, the Agents
view, the agent library, the Squads page's builder for ordered squads (opened by **Edit**) and the
Prompt Starter.
- **The choices:** an existing `library/` folder, or a new folder named under `squads/`, `agents/` or
  the library root.
- **Defaults:** the ordered-squad builder suggests `squads/<squad-name>/`, and cancelling creates
  nothing.
- **The exception:** the Squad folders builder does not ask. It always saves a squad's agents in that
  squad's own folder. The create APIs take an optional `folder`
(`GET /api/library/folders` lists the choices), default `uncategorized`.

Created agents are listed by
`GET /api/agents`, which re-reads the library on every call. A file that fails
to parse (malformed frontmatter, an unresolved variable, etc.) is now reported
under that response's `errors` field, keyed by agent ID, instead of silently
vanishing from every listing. Prompt Starter checks this immediately after
creating an agent and surfaces the parse error directly if the new agent isn't
actually usable yet.

## Running and testing

From the repository root, install dependencies and start the application:

```bash
python -m pip install -r requirements.txt
python server.py
```

The default address is `http://127.0.0.1:8000`. Configure and start Ollama with
the models selected in the application before running agents.

Run automated tests with:

```bash
python -m pytest
node --test tests/*.mjs
```

The second command runs the browser-side logic tests (pipeline model, context-window model,
Prompt Starter helpers, tool categories).

See [the orchestration guide](../orchestration/README_orchestration.md) for
workflow details and API behavior. The dated files in this directory are
generated source snapshots and may describe earlier revisions; use this guide
and the current component documentation for the maintained behavior.
