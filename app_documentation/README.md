# Novous application guide

Novous is a local-first agent workspace. A FastAPI application serves the
browser interface and mounts component APIs; the components separate request
interfaces, schemas, and service logic.

## Main components

| Component | Responsibility |
| --- | --- |
| `core_engine/` | Agent runtime, tools, model integration, and core APIs |
| `orchestration/` | Squad runs, ordered execution, CodeBuilder pipeline, and telemetry |
| `squads/` | Squad definitions and squad-folder management |
| `library/` | The agent library: agents (`.md`) and sub-agents (`.yaml`) in subfolders, plus extra source folders |
| `ragMemory/` | Doorway to the standalone RAG-Memory app (`C:\Rag-memory`): knowledge functions and `/api/rag/*` forwarded to its daemon |
| `mcpServers/` | MCP client: tools found on MCP servers (such as RAG-Memory's) join the tool catalog |
| `scratchpadMemory/` | General, coding, and run-scoped scratchpad data |
| `codebuilder/` | Code editing, execution, and sandbox terminal |
| `test_environment/` | Test environment and tool workbench |
| `frontend/` | Static browser UI |
| `tests/` | Automated tests |

## Squad execution

A squad run has one primary lead and an ordered list of sub-agent steps. The
orchestrator runs those steps sequentially; fanout and router pattern names
received through older API configurations are normalized to the sequential
workflow.

Each sub-agent receives the task and only the immediately preceding sub-agent’s
`result` handoff. If a sub-agent returns text without writing that handoff, the
orchestrator records the text under that sub-agent’s name with the title
`result`. The lead receives the final handoff for synthesis, not the full run
transcript. Prompts remain editable for experimentation.

Squad runs use a single background worker, and Ollama chat and embedding
requests share a process-local lock. This reduces simultaneous local model work
but does not serialize requests from other application processes or external
Ollama clients.

The Code Development Squad uses its dedicated plan → build → test → fix
pipeline. Its steps are orchestrated by Novous rather than delegated dynamically
between agents.

## Memory and context

Scratchpads have separate purposes: general agent recall, coding notes, and
run-scoped squad handoffs. Squad handoffs carry the agent identity, a title, and
content; run-scoped entries remain available in the scratchpad viewer. The
orchestrator passes only the relevant preceding result to each step to keep
model context focused.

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
file takes effect on the next message with no restart. There is no settings
UI for this yet; turn it on or off by hand-editing the agent's frontmatter,
the same way `max_tool_rounds` is set today. It does not apply to sub-agents
run through squads, which call `Agent.think` directly and bypass
`prepare_agent_message`.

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
| `library/squads/<squad>/` | A squad's lead agent and its member sub-agents |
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
`?section=tools|toollib|library|subagent|sources` opens a section) brings
together:

- **Tools**: the tool catalog with who uses each tool, an **Attach to…**
  picker, and View/Edit, Test in Workbench and Remove for library tools.
- **Tool library**: the Registered Tool Library list (formerly at the bottom of
  the Tool Workbench) with Edit/View, Load and Remove.
- **Agents** and **Sub-agents**: every definition with its folder, source, tools
  and a copies badge.
- **Sources**: the built-in library, shown folder by folder, and the extra
  library sources, which can be added or removed.

The Tools page is now the **Tool Builder** (wizard, drafts and the Tool
Workbench). The editor's right panel shows **Library Sources** with the same
folder grouping and **+ Prompt**, **+ Sub-agent** and **+ Source** buttons; the
separate Prompt Library and Sub-agent Library panels were removed. The squad
builder's lead and member steps group agents by source, with a filter and a
link to manage sources.

## Agent creation

Every place that creates an agent or sub-agent (editor, Agents view, agent
library, squad builder, Prompt Starter) first asks where to save it: an
existing `library/` folder, or a new folder named under `squads/`, `agents/` or
the library root. The squad builder suggests `squads/<squad-name>/`; cancelling
creates nothing. The create APIs take an optional `folder`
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
```

See [the orchestration guide](../orchestration/README_orchestration.md) for
workflow details and API behavior. The dated files in this directory are
generated source snapshots and may describe earlier revisions; use this guide
and the current component documentation for the maintained behavior.
