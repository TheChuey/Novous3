# Lead-driven squad orchestration

**Status:** specification agreed 2026-11-26. **All phases of [section 17](#17-implementation-order)
are built:**

- squad folders in `library/squads/`, `squad.json`, the one-call save with rollback, trash-based
  delete and migration;
- the `LeadPattern` decision loop, so `lead` squads run;
- the per-call timeouts, cancel at round boundaries, and the `CONTEXT_USAGE` events;
- the live Context window in the squad scratchpad;
- the Prompt Starter's Lead templates;
- the Squad folders builder.

A real Lead run against `qwen2.5-coder:14b` passed end to end on the live server. Other squads still
run the sequential workflow described in
[README_orchestration.md](README_orchestration.md#squad-execution).

This document defines a new squad execution pattern, `lead`. The squad's Lead agent decides each
next step inside a pipeline the user draws. Novous runs the mechanics. The document also covers the
UI pieces the pattern needs:

- prompt templates;
- a squad-folder builder;
- a live view of the context window.

## 1. What changes

Today `SequentialPattern.run_members` ([logic_orchestration.py:2138](logic_orchestration.py#L2138))
runs the members in a fixed order. `BasePattern._synthesize` then runs the lead once to write the
answer, so the lead never makes a decision. In the `lead` pattern the work is split like this:

| The Lead decides | Novous does |
| --- | --- |
| What work needs to be done | Injects the objective, pipeline position, agent status and results into the Lead's context |
| Which agent to assign | Saves Lead decisions and agent results to the squad scratchpad |
| What task to give the agent | Starts sub-agents with the Lead's task |
| Whether more work is needed | Stops and ends sub-agents (limits, timeouts, cancel) |
| Whether the objective is complete | Tracks task status in a ledger |
| | Validates every Lead decision against the pipeline |
| | Repeats the Lead cycle |
| | Enforces limits and timeouts |

The cycle:

1. Novous injects the context.
2. The Lead returns **Delegate** or **Finish**.
3. Novous validates the decision and executes it.
4. Novous updates the scratchpad and the ledger, and the Lead runs again. After Finish, the Lead
   writes the final answer instead.

### Decisions this spec records

1. **Each squad has its own pipeline**, drawn and edited in a graphical UI. The Lead prompt and the
   orchestration work inside it together.
2. **The pipeline is a graph of allowed moves.** Novous rejects any move the graph does not allow.
3. **The Lead prompt mentions the sub-agents by role** but never explains how to call them; Novous
   does the calling.
4. **Lead decisions are schema-enforced JSON.** Decision turns have no tools.
5. **Finish is followed by a separate plain-text consolidation turn** that writes the final answer.
6. **Sub-agents are created together with the Lead, each with its own tools.**
7. **The squad scratchpad shows the context window live** while a run is going.
8. **A squad folder is `library/squads/<id>/`** and holds the whole squad.
9. **The Squad folders page becomes the squad creation UI**, built from the Squads page canvas.

## 2. Concepts

- **Pipeline:** a per-squad directed graph. It has two fixed nodes, `START` and `FINISH`, plus one
  node per member. A member is a sub-agent or a programmatic step such as `questionnaire`. The Lead
  is not a node: it sits above the graph and chooses moves in it.
- **Position:** the last node that completed **successfully**, starting at `START`. **Position
  advances only on success.** After a failure or timeout it stays where it was, so the same moves,
  including a retry of the failed agent, remain available.
- **Allowed moves:** the out-edges of the current position. A move back to an earlier agent is
  allowed only through an edge drawn for rework.
- **Cycle:** one Lead decision plus the action Novous executes for it. Cycles are numbered `C1…Cn`.
- **Task:** one delegation to one agent. Tasks are numbered `T1…Tn` and tracked in the task ledger.
  Rejected decisions never become tasks.

## 3. Squad folder and `squad.json`

A squad folder holds everything that defines the squad:

```
library/squads/research/
  squad.json            identity, lead, members, pipeline, layout
  research-lead.md      the Lead (Markdown with YAML frontmatter)
  researcher.yaml       sub-agents (YAML, each with its own tools)
  analyst.yaml
  writer.yaml
```

Runs already load prompts from this folder first, through `squad_library_folder`
([logic_orchestration.py:3408](logic_orchestration.py#L3408)) under the "nearest copy wins" rule.

```json
{
  "version": 1,
  "id": "research",
  "name": "Research",
  "description": "Finds sources, analyses them and writes a short report.",
  "objective": "Answer research questions with a sourced, structured report.",
  "pattern": "lead",
  "lead": "research-lead",
  "members": ["researcher", "analyst", "writer"],
  "pipeline": {
    "nodes": [
      {"agent": "researcher", "max_calls": 3, "timeout_s": 300},
      {"agent": "analyst"},
      {"agent": "writer"}
    ],
    "edges": [
      ["START", "researcher"],
      ["researcher", "analyst"],
      ["analyst", "writer"],
      ["analyst", "researcher"],
      ["writer", "FINISH"]
    ],
    "limits": {"max_cycles": 8},
    "layout": {
      "research-lead": {"x": 260, "y": 20},
      "researcher": {"x": 60, "y": 160},
      "analyst": {"x": 260, "y": 160},
      "writer": {"x": 460, "y": 160}
    }
  }
}
```

- **`squad.json` is the source of truth for the definition, and its registration.** A folder whose
  `squad.json` has a `pattern` is a squad. `SquadRegistry.list_squads` and `get_squad` read its lead,
  members and pipeline from the folder, and mark it `"definition": "folder"`.
  - `library/` is tracked in git, so a fresh clone sees folder squads without any registry file.
  - The registry file `orchestration/data/orchestration_squads.json` (gitignored) keeps metrics
    under the same id, plus the older registry-only squads.
  - Reads merge both sources. Writes go to the raw registry file only, so folder data is never
    copied into it.
- **A `squad.json` holding only `name` and `description`** is a folder not yet saved as a squad. If
  a registry squad has the same id, the file just relabels it.
- **Built-in squads without a `squad.json`** (`rag-squad`, `code-squad`) keep their registry
  definitions.
- **The registry routes folder squads to Squad folders:**
  - `update_squad` changes only their name and description, writing them to `squad.json`, and
    refuses lead, member or pattern changes;
  - `delete_squad` refuses them;
  - `lead` is refused for registry-only squads, because a Lead squad's pipeline lives in its folder.
- **Node fields:** `agent` (required), `max_calls` and `timeout_s` (optional; see section 7.2 for
  defaults).
- **`limits`** overrides the run defaults in section 7.2.
- **`layout`** stores canvas positions for the builder. Runs ignore it.
- **A squad without a pipeline** gets a linear one derived from `members`:
  `START → m1 → … → mN → FINISH`.

**Pipeline rules,** checked on save (and again at run start):

1. `START` has at least one out-edge.
2. Every node is reachable from `START`.
3. `FINISH` is reachable from `START`.
4. No edge goes into `START` or out of `FINISH`.
5. Every node is a member of the squad, either a sub-agent or a supported programmatic step.
6. An agent appears as at most one node.
7. The Lead is not a node.

## 4. The Lead's system prompt

- **The stored prompt** follows the template in [section 12](#12-prompt-templates). It describes the
  Lead's role and the squad's agents in plain language. **It does not describe the JSON format.**
- **Novous appends a runtime block** to the system prompt for each call, the same way
  `run_agent_turn` already appends its "Squad run constraint"
  ([logic_orchestration.py:1749](logic_orchestration.py#L1749)). The format instructions therefore
  always match the schema Novous enforces.

**Decision protocol**, appended to every decision turn:

```
## Decision protocol (added by Novous)
Each turn Novous gives you the squad's current state. Reply with one JSON object only.
1. In "assessment", review the latest result in two or three sentences: is it usable, and what is still missing?
2. Choose "action":
   - "delegate": give one allowed agent its next task. Set "agent" to an agent listed under Allowed next,
     write the instruction in "task", describe the result you need in "expected_output", and set "outcome" to "none".
   - "finish": stop the squad. Set "agent" to "none". Set "outcome" to "complete" only when Finish is allowed
     and the results meet the objective. Set it to "blocked" when the objective cannot be met with the
     available agents or limits.
3. Use "note" for anything you want to remember next turn; otherwise leave it empty.
Never claim work was done that no result shows.
```

**Consolidation**, appended to the final turn (see [section 9](#9-consolidation-turn)):

```
## Consolidation (added by Novous)
The squad has finished (outcome: {complete | blocked | limit_reached}). Write the final answer for the user
from the task results below, in clear Markdown. Base every statement on those results. If the outcome is not
"complete", say plainly what is missing and why. Do not output JSON.
```

## 5. Cycle context

**The Lead is stateless between cycles.** Every decision call sends the system prompt plus **one
fresh user message** carrying the whole state. Context stays bounded, and the scratchpad is the
squad's memory. The message has these sections, in this order:

| # | Section | Content | Cap |
| --- | --- | --- | --- |
| 1 | Objective | The user's request | 2,000 chars |
| 2 | Pipeline position | Last completed step; allowed next agents with one-line roles; whether Finish (complete) is allowed here. Finish (blocked) is always allowed | — |
| 3 | Squad agents | Table: agent, role, tools, calls used / max, last status. This is the authoritative roster | — |
| 4 | Task ledger | `T#`, agent, status, one-line task summary | — |
| 5 | Latest result | The most recent result, full text | 3,000 chars |
| 6 | Earlier results | Digest of the other results, newest first | ~400 chars each, 4,000 total |
| 7 | Lead notes | The Lead's own `note` fields from earlier cycles | 1,500 chars |
| 8 | Limits | Cycle n of max; elapsed time / run timeout | — |

Rendered example, cycle 3 of a research run:

```
# Objective
Compare the energy use of three common home heating systems.

# Pipeline position
Last completed step: analyst (T2)
Allowed next:
- writer: writes the final report from the analysis
- researcher: gathers sources (rework)
Finish (complete): not allowed from here. Finish (blocked): allowed.

# Squad agents
| agent      | role                       | tools                   | calls | last status |
| researcher | gathers sources            | search_knowledge_branch | 1/3   | done        |
| analyst    | compares and checks claims | (none)                  | 1/3   | done        |
| writer     | writes the final report    | write_file              | 0/3   | -           |

# Task ledger
T1 researcher - done - Find recent sources on heat pumps, gas boilers and electric resistance heating
T2 analyst    - done - Compare efficiency figures from T1's sources

# Latest result (T2, analyst)
Heat pumps: seasonal COP 2.5-4 in the sources ... gas boilers 85-95% ... resistance heating 100% ...
Gap: no source gives running costs for the same climate.

# Earlier results
T1 researcher: Found 6 sources: two government efficiency guides, one manufacturer study ...

# Lead notes
Cost data may be missing; check before writing.

# Limits
Cycle 3 of 8 · 4 min of 30 min
```

## 6. Lead decision format

Novous passes this JSON schema in Ollama's `format` parameter. `serialized_ollama_chat` passes kwargs
straight through ([../core_engine/logic_core_engine.py:72](../core_engine/logic_core_engine.py#L72)),
and the installed `ollama` client (0.6.2) accepts a schema. `requirements.txt` should require
`ollama>=0.4`. **The schema is rebuilt every cycle**, so the `agent` enum lists only the allowed next
agents:

```json
{
  "type": "object",
  "properties": {
    "assessment": {"type": "string"},
    "action": {"type": "string", "enum": ["delegate", "finish"]},
    "agent": {"type": "string", "enum": ["writer", "researcher", "none"]},
    "task": {"type": "string"},
    "expected_output": {"type": "string"},
    "outcome": {"type": "string", "enum": ["none", "complete", "blocked"]},
    "note": {"type": "string"}
  },
  "required": ["assessment", "action", "agent", "task", "expected_output", "outcome", "note"]
}
```

| Field | Delegate | Finish | Rules |
| --- | --- | --- | --- |
| `assessment` | required | required | First field, so the model reviews before choosing. Up to 600 chars; longer is truncated |
| `action` | `"delegate"` | `"finish"` | — |
| `agent` | an allowed next agent | `"none"` | — |
| `task` | required | `""` | Up to 2,000 chars |
| `expected_output` | recommended | `""` | Up to 1,000 chars |
| `outcome` | `"none"` | `"complete"` or `"blocked"` | `complete` needs an edge to `FINISH` from the position |
| `note` | optional | optional | Saved as a Lead note; up to 500 chars |

- **The schema is flat and every field is required.** Grammar-constrained decoding is most reliable
  that way. Unused fields take `""` or `"none"`.
- **The enum blocks most illegal agent choices at generation time.** Novous still validates every
  decision ([section 7.1](#71-decision-validation)), because a backend may ignore `format`.

**Delegate:**

```json
{
  "assessment": "The analysis compares efficiency but has no running costs for one climate, which the objective needs.",
  "action": "delegate",
  "agent": "researcher",
  "task": "Find running-cost figures for heat pumps, gas boilers and electric resistance heating for one temperate climate. Use sources from the last five years.",
  "expected_output": "A table of annual running cost per system with the source for each figure.",
  "outcome": "none",
  "note": "After costs arrive, send everything to the analyst, then the writer."
}
```

**Finish (complete),** allowed only where the pipeline has an edge to `FINISH`:

```json
{
  "assessment": "The writer's report covers efficiency and cost for all three systems with sources.",
  "action": "finish",
  "agent": "none",
  "task": "",
  "expected_output": "",
  "outcome": "complete",
  "note": ""
}
```

**Finish (blocked)** is always allowed, and is the honest exit:

```json
{
  "assessment": "No agent can reach cost data: the researcher found none in two attempts and has one call left that would repeat the same search.",
  "action": "finish",
  "agent": "none",
  "task": "",
  "expected_output": "",
  "outcome": "blocked",
  "note": ""
}
```

## 7. Novous controls

| # | Control | Rule | Builds on |
| --- | --- | --- | --- |
| 1 | Inject scratchpad into the Lead context | Build the [section 5](#5-cycle-context) message from the run's squad scratchpad every cycle | `squad_scratchpad.get` ([../scratchpadMemory/logic_scratchpadMemory.py:499](../scratchpadMemory/logic_scratchpadMemory.py#L499)) |
| 2 | Save Lead updates and agent results | Novous posts every entry itself ([section 11](#11-squad-scratchpad-entries)). The member's reply is the authoritative result, so members no longer need to write their own. Entries they do write are kept as extra notes | `squad_scratchpad.post` |
| 3 | Start sub-agents | Build the member prompt ([section 8](#8-member-prompt)) and run one turn. Programmatic nodes dispatch through `PROGRAMMATIC_SQUAD_STEPS` | `subagent_runner.run_agent_turn`, which already strips `call_subagent` in squad runs |
| 4 | Stop / end sub-agents | Turns are bounded by `max_tool_rounds` (default 6). Each member turn gets a deadline: the node's `timeout_s`, capped by the run deadline. `Agent.think` checks `should_stop` (cancel) and the deadline before every model call, and passes the remaining time to that call as a `timeout`, so one slow call cannot outlast it. Cancel (`POST /runs/{trace_id}/cancel`) works for Lead runs. The task is marked `timed_out` or `cancelled` (`AgentTurnStopped`), and any partial reply is kept as a `note` | `Agent._guarded_chat` and `serialized_ollama_chat(timeout=...)` in [../core_engine/logic_core_engine.py](../core_engine/logic_core_engine.py) |
| 5 | Track task status | Task ledger ([section 7.3](#73-task-ledger)) | Saved in the run result |
| 6 | Validate Lead decisions | [Section 7.1](#71-decision-validation) | — |
| 7 | Repeat the Lead cycle | After every task, whatever its status, refresh the context and run the next decision | — |
| 8 | Enforce limits and timeouts | [Section 7.2](#72-limits) | — |

### 7.1 Decision validation

Novous runs these checks in order and stops at the first failure:

1. The reply parses as one JSON object containing every field.
2. `action`, `agent` and `outcome` hold legal enum values, and the field combination matches the
   table in [section 6](#6-lead-decision-format).
3. **Delegate:**
   - `agent` is an allowed move from the current position;
   - `task` is non-empty and at most 2,000 characters;
   - the agent has not reached its `max_calls`.
4. **Finish (complete):** the current position has an edge to `FINISH`.
5. **No progress:** reject a delegation whose agent and normalized task text match a task already
   `done`. Normalizing means lower-casing and collapsing whitespace.

**On rejection,** Novous records a `decision` entry marked rejected. It then sends the Lead a
follow-up message in the same cycle:

```
Your decision was rejected: "writer" is not an allowed next step after "researcher".
Allowed next: analyst. Finish (complete) is not allowed here; finish (blocked) is.
Reply again with one corrected JSON object.
```

Each cycle allows at most `max_invalid_retries` corrections (default 2). If the Lead is still
invalid, the run ends with status `error` and reason `lead_invalid_decisions`.

### 7.2 Limits

| Limit | Default | Where to override | When reached |
| --- | --- | --- | --- |
| `max_cycles` | 8 | `pipeline.limits` | Forced consolidation, reason `limit_reached` |
| `max_calls` per node | 3 | node | Agent drops out of the allowed moves |
| `max_invalid_retries` per cycle | 2 | `pipeline.limits` | Run ends `error` |
| Member `timeout_s` | 300 s | node | Task `timed_out`; next Lead cycle |
| Lead decision timeout | 120 s | `pipeline.limits` (`lead_timeout_s`) | Counts as an invalid decision; recorded as `C# decision rejected` with `{"timed_out": true}` |
| Run timeout | 1,800 s | `pipeline.limits` (`run_timeout_s`) | Forced consolidation, reason `limit_reached` |
| Context caps | [Section 5](#5-cycle-context) | — | Text truncated, with a `[truncated]` marker |

Forced consolidation runs the [section 9](#9-consolidation-turn) turn with outcome `limit_reached`,
so the user always gets an answer that says what is missing.

### 7.3 Task ledger

```json
{
  "id": "T3", "cycle": 3, "agent": "researcher",
  "task": "Find running-cost figures ...", "expected_output": "A table ...",
  "status": "done", "started_at": "2026-11-26T10:04:11Z", "ended_at": "2026-11-26T10:05:02Z",
  "result_entry_id": "a1b2c3d4e5f6", "error": ""
}
```

Statuses: `running` → `done` | `failed` | `timed_out` | `cancelled`.

## 8. Member prompt

Novous builds this prompt for each task. The existing "Squad run constraint" is still appended to the
member's system prompt, and `call_subagent` is still removed from its tools.

```
Squad objective:
{objective}

Your task (T4, assigned by the Lead):
{task}

Expected output:
{expected_output, or "Not specified; return what the task asks for."}

Input from the previous step (T3, researcher):
{latest successful result, up to 3,000 chars; left out before any task has succeeded}

Squad notepad:
{only for a member that has read_squad_scratchpad or write_squad_scratchpad; see below}

Instructions:
Work only on this task. Reply with your result; Novous saves it for the Lead.
```

`rag-retriever` is the exception: it receives the task text alone, as its search query.

**Squad notepad section** (`LeadPattern.notepad_section`). A member given the squad notepad tools gets
this section, so its prompt never has to explain them:
- **It always starts with:** "Novous saves your reply for the Lead; you do not need to write it."
- **With `read_squad_scratchpad`:** the section lists the entries the member can read, with the exact
  `agent` and `title` to pass, for example `- agent "researcher", title "T1 result (done)"`.
  - These are the earlier task results and any notes members wrote, up to 12, oldest first.
  - Before any exist, it says "Nothing is in the squad notepad for you to read yet."
- **With `write_squad_scratchpad`:** one line says to use it, with the member's own agent id, only for
  extra notes that later steps can read.

A member with neither tool gets no section.

If the member fails or returns an empty reply, the task is `failed`. The error is recorded in the
ledger and in a `result` entry, and the next Lead cycle sees it.

## 9. Consolidation turn

After a Finish decision, or a forced finish when a limit is reached, Novous runs one more Lead turn:

- **plain text, no `format`, no tools;**
- the system prompt carries the Consolidation block from [section 4](#4-the-leads-system-prompt);
- the user message holds the objective, the outcome, the task ledger and each result. Results are
  capped at 3,000 characters each and 12,000 in total, newest first when trimming.

The reply is the run's `final_answer`. It is also posted as a `summary` entry titled
`Final answer`.

The consolidation call may use whatever is left of the run timeout, and at least 120 s. If it still
times out, the final answer says so and lists the recorded results, and the run ends `incomplete`.

## 10. Run lifecycle and statuses

1. `squad_scratchpad.begin`, then the `RUN_STARTED` event, with `pattern: "lead"`.
2. Repeat the cycle: post a `context` entry, run the decision call, validate (retrying if needed),
   post the `decision` entry. Then either:
   - **delegate:** post a `task` entry, run the member, post the `result` entry, update the ledger
     and the position; or
   - **finish:** leave the loop.
3. The consolidation turn.
4. `_finish`: record metrics, save the result **before** `RUN_COMPLETE` (as today), then
   `squad_scratchpad.finish`.

| Run status | Meaning |
| --- | --- |
| `success` | The Lead finished with `complete` |
| `incomplete` | The Lead finished `blocked`, or a limit was reached. The answer says what is missing. Squad health counts it as a completed run, not a failure |
| `error` | Repeated invalid decisions, or an infrastructure failure |
| `cancelled` | Cancelled by the user |

- **`execution_trace` phases:** `LEAD_DECISION`, `DECISION_REJECTED`, `SUBAGENT_EXECUTION`,
  `CONSOLIDATION`.
- **`result_payload`:** `{"ledger": [...], "position": "<node>", "outcome": "complete|blocked|limit_reached", "cycles": n}`.

## 11. Squad scratchpad entries

`SquadScratchpadService.KINDS` gains the squad-only kinds `context`, `decision`, `task` and `result`.
The coding scratchpad kinds are unchanged.

| Kind | Author | Title | Content |
| --- | --- | --- | --- |
| `context` | lead or member id | `C3 lead context` / `T4 member context` | JSON, see [section 14](#14-live-context-window-in-the-squad-scratchpad) |
| `decision` | lead id | `C3 decision` / `C3 decision rejected` | `{"cycle", "attempt", "decision", "valid", "error", "measured_prompt_tokens"}` |
| `task` | `orchestrator` | `T4 task → writer` | Task and expected output |
| `result` | member id | `T4 result (done)` / `T4 result (failed)` | The member's reply, or the error |
| `summary` | lead id | `Final answer` | The consolidation reply |
| `note` | anyone | free | As today |

Entries stay immutable. For Lead calls, the measured prompt tokens arrive in the `decision` entry
that follows the call (`measured_prompt_tokens`), and the viewer merges them with the call's
`context` entry. For members, measured usage arrives through the `AGENT_USAGE` telemetry event, which
fills the agent meters, and through `CONTEXT_USAGE` after each tool round.

## 12. Prompt templates

There are two template files, both offered as Prompt Starter options next to "Default (Novous Generic
Prompt)". They are served as new keys from `/api/squad-development/prompt-starter/defaults`
([../squad_developement/interface_agent_studio.py:91](../squad_developement/interface_agent_studio.py#L91)).
The Prompt Starter is shared, so the templates also appear in the editor and Prompt Creation.

| Option | File |
| --- | --- |
| Lead (Novous Generic Lead Prompt) | [../squad_developement/lead_prompt.md](../squad_developement/lead_prompt.md) |
| Lead squad sub-agent | [../squad_developement/lead_subagent_prompt.md](../squad_developement/lead_subagent_prompt.md) |

**Lead template:**

- **Fixed sections:** Role, Purpose, Boundaries, Communication.
- **Generated sections:** Responsibilities and Execution Instructions.
- **`[SQUAD AGENTS]` is filled automatically** from the squad's members, one line per agent, for
  example `- **Researcher** (researcher): gathers sources. Tools: search_knowledge_branch.` It
  mentions each agent and never says how to call it. It is refreshed whenever members change.
- **Chain-fill for the generated sections** runs through the existing chain-fill
  (`startChainFill`, `Api.generateStarterText`). The squad objective, the roster and the pipeline
  order are passed as context. While the Lead template is active, these instructions replace the
  generic entries in `STARTER_VARIABLE_PREPROMPTS`
  ([../frontend/static/js/prompt_starter.js:30](../frontend/static/js/prompt_starter.js#L30)):
  - `RESPONSIBILITIES`: "Write the Responsibilities section for a squad Lead: a bullet list of 3-6
    duties for coordinating the agents below toward the objective. Do not mention tools, function
    calls or how agents are invoked."
  - `EXECUTION INSTRUCTIONS`: "Write the Execution Instructions section for a squad Lead: a short
    numbered list describing how the Lead reviews each agent's result, chooses the next agent the
    pipeline allows or decides the objective is met, and when to stop because it cannot be met. Do
    not mention tools, JSON or how agents are invoked."
- **The Lead has no tools** (`tools: []`), because decision and consolidation turns run without
  them.

**Sub-agent template for Lead squads:**

- **Sections:** [ROLE], [PURPOSE], [INSTRUCTIONS], [OUTPUT FORMAT], and fixed Boundaries.
- **Tool instructions** for each selected tool are appended as `## Tool: <name>` sections by
  `agent_design.tool_instructions`
  ([../squad_developement/agent_design.py:221](../squad_developement/agent_design.py#L221)).
- **It tells the agent to return its result as its reply.** Unlike today's default sub-agent body,
  it does not ask for `write_squad_scratchpad`.
- **`SUBAGENT_DEFAULT_TOOLS` are not added** to Lead-squad sub-agents.

All placeholders match the Prompt Starter's variable pattern
([../frontend/static/js/prompt_starter.js:6](../frontend/static/js/prompt_starter.js#L6)).

## 13. Squad folders builder

The Squad folders page ([../frontend/static/js/views/workspace_view.js](../frontend/static/js/views/workspace_view.js))
becomes the squad creation UI. The Squads page's "+ New squad", which today opens the 5-step
`builder_steps.js`, routes here.

```
┌ Folders ───┬ Pipeline canvas ──────────────────┬ Inspector ─────────┐
│ ▸ research │        [ ★ Lead ]                 │ analyst            │
│   planner  │ START→[researcher]→[analyst]      │ Role / Model       │
│   rag-squad│            ▲   rework  │          │ Tools [+] (picker) │
│ + New squad│            └──────────┘           │ Prompt (starter)   │
│            │            [writer]→FINISH        │ [AI fill]          │
│            │ [+ Sub-agent] [Connect] [Save]    │                    │
└────────────┴───────────────────────────────────┴────────────────────┘
```

**Panel sizes:** the page uses the whole window. The bars between the three panels set their widths.
- **How to move a bar:** drag it, or focus it and use the arrow keys (Shift for bigger steps; Home and End
  for the limits). Double-click resets it.
- **Limits:** the squad list is 160 px to 40% of the width, the inspector 240 px to 60%, and the canvas
  keeps at least 360 px.
- **Memory:** the widths are remembered in the browser (`novous.squadBuilder.panels`).
- **Narrow windows:** below 1200 px the panels stack and the bars are hidden.

**Folders (left):** every `library/squads/*` folder, with name, pattern badge and health.

- Built-in folders open too.
- `code-squad`'s pipeline is read-only, because it runs its own plan/build/test/fix pipeline.
- A sequential squad such as `rag-squad` offers **Switch to Lead pattern**, which derives a linear
  pipeline.

**Canvas (centre):** an SVG grown from the node rendering in
[../frontend/static/js/squads/architect_canvas.js](../frontend/static/js/squads/architect_canvas.js),
with the Lead pinned on top and the `START` / `FINISH` terminals.

- **+ Sub-agent** adds a node below the pipeline, not connected yet.
- **Connecting steps:** there are three ways:
  - drag from a step's **● handle**, on the right edge of START and of each sub-agent, onto the step
    that may follow it;
  - click the handle, then click the next step;
  - use **Connect** mode: click the source, then the target, which also works from the keyboard.

  Back-edges for rework are allowed and are drawn as dashed arcs below the steps they skip back over.
- **Dropping a sub-agent that is not connected yet onto an arrow** puts it there: A → B becomes
  A → agent → B. The arrow is highlighted while the agent is over it.
- **Step numbers:** each connected sub-agent shows its place in the order of execution.
- **Deleting:** selecting an edge allows deleting it. The selected Lead or sub-agent shows a **×**, which
  deletes it like the inspector's Delete button.
  - Deleting a sub-agent joins the steps before it to the steps after it.
  - Deleting the Lead leaves a dashed **+ Add Lead** placeholder, which creates a new, empty Lead.
    Save is blocked until the squad has a Lead.
- Dragging a node moves it, and positions are saved in `layout`.
- Breaking a pipeline rule from [section 3](#3-squad-folder-and-squadjson) shows inline on the canvas
  and blocks Save.

**Order of execution (under the canvas):** the pipeline as a numbered line: START → 1 → 2 → … → FINISH.

- **How steps are numbered:** steps are ordered by their distance from START; ties go by their place
  on the canvas.
- **Reordering:** drag a step, or use its ‹ › buttons. Steps not connected yet are listed separately,
  and **+** adds one as the last step.
- **What a reorder does to the edges:** the pipeline becomes the straight line in the new order, and
  the steps are lined up on the canvas. Rework edges that still point back are kept; the other edges
  are replaced.
- **Branching pipelines:** when the pipeline branches or skips steps, the strip says so, because a
  reorder makes it a straight line.
- The model lives in [../frontend/static/js/squads/pipeline_model.js](../frontend/static/js/squads/pipeline_model.js):
  `executionOrder`, `applyOrder`, `placeInOrder`, `takeOut`, `insertIntoEdge`.

**Inspector (right):** for the selected node:

- **Every node:** name, id (generated from the name) and a one-line description, plus a **Delete** button.
  The description is what the Lead's agent list shows; the prompt's `## Role` section is separate.
  Deleting a saved agent asks first, and says what happens to its file (see step 5 of the save).
- **Sub-agents:** an **Order of execution** choice, "Step n of m", moves the agent in the order.
  "Not in the pipeline" takes it out and joins its neighbours, while keeping it in the squad.
- **Sub-agents also get:** a model, and **tools, chosen with the existing categorized tool picker.**
  - Every category is offered (Memory & scratchpads, with the squad notepad tools; Files &
    workspace; Agents & handoffs; Knowledge & research; Code & editor; User interaction & utilities;
    MCP), except `call_subagent`, which squad agents cannot use.
  - **New tool…** in the Tools header opens the Tool Builder's wizard (`renderToolWizard`) in a
    dialog titled "New tool for <agent>". When the tool is promoted, it is added to that agent
    (unsaved agents too) and to the Prompt Starter window. The wizard's last step then shows "Done —
    attached to <agent>" (its `finishLabel` and `onFinish` options). A wizard closed part-way keeps its
    own draft under the Tool Builder's "Unpromoted drafts".
- **The prompt** is a text area in the inspector, with three buttons:
  - **Load template** fills the Lead or sub-agent template with the squad's own values: names,
    objective and the `[SQUAD AGENTS]` list.
  - **Open in Prompt Starter** opens the full Prompt Starter in **draft mode**, described below.
  - **Update agent list** (Lead only) rewrites the "## Squad Agents" section.

  **Open in Prompt Starter** opens the Prompt Starter in its own browser window, the pop-out:
  `starter.open({ popout: true, draft: { template, text, values, meta, onChange, onSave, onNewTool, onClose } })`.
  - **What it loads:** the agent's current prompt, or the template filled with the agent's name when
    the agent has no prompt yet.
  - **Frontmatter:** the agent's name, role and tools appear as frontmatter at the top
    (`withDraftFrontmatter` in [../frontend/static/js/starter_draft.js](../frontend/static/js/starter_draft.js)).
    So **+ Add tools**, the tool picker, its **New tool…** button and the generated "## Available Tools"
    section work for sub-agents too. Ticks in the inspector update that frontmatter.
  - **Edits come back by themselves:** about 0.7 s after typing stops, the starter splits the text
    (`splitDraftDefinition`) and passes back the body, name, role and tools. The builder applies only
    what changed in the window, to the agent with that id, so it still works after a save.
  - **Flushing:** before switching agents, closing the window, reloading the page or saving, the last
    edits are passed back too. Nothing asks to discard anything.
  - **While the window shows an agent**, the inspector's prompt text area is read-only, with **Show
    window** and **Edit here instead**.
  - **Text in the "## Available Tools" section** is generated from the selected tools. Text typed into
    that section does not stay: the starter and the save both rewrite it.
  - **Save squad** (in the window, where Use in squad was) saves the whole squad. When the squad is not
    complete yet, it says "Kept as a draft; the squad can't be saved yet: <first problem>".
  - **One window:** opening another agent switches the same window to it.
  - **Closing:** closing the window just closes it. Reloading or leaving the page closes it too.
  - **Blocked pop-ups:** when the browser blocks pop-ups, the dialog opens over the builder instead,
    and the status line says so.

  **Clicking the Lead or a sub-agent on the canvas** opens the **Squad Prompt Starter**, a pop-up over
  the builder made for designing a Lead squad
  ([../frontend/static/js/squad_starter/](../frontend/static/js/squad_starter/)). The toolbar's
  **Squad Starter** button opens it too, on the agent last worked on in that squad.
  - **Layout:** the roster on the left (the Lead, then the sub-agents that report to it, in order of
    execution, each with a dot for complete, sections left, or no prompt), Setup and Build in the
    middle, and the prompt in Monaco on the right. Clicking an agent in the roster switches to it.
  - **Setup** follows the squad pattern. The Lead has name, role, description, the squad objective,
    responsibilities and tools; a sub-agent has name, role, reports to (the Lead, read-only),
    description and tools. Setting the objective fills the Lead prompt's `[SQUAD OBJECTIVE]`.
    - Role and Responsibilities are the prompt's `## Role` and `## Responsibilities` sections, edited
      in both directions.
    - Name, description and tools are the agent's fields, as in the inspector. Renaming also updates
      the prompt's `# Title`.
    - **Tools in the prompt:** choosing tools there, or in the inspector, updates the prompt's
      `## Available Tools` section at once.
      - The text comes from `GET /api/squad-development/tools-section?names=...`, which renders it
        with `agent_library._render_tools_section`. That is what `set_agent_tools` writes on save, so
        saving leaves it as it is.
      - Like the save, it replaces a `## Tools` or `## Available Tools` section, or is added at the end.
      - It is not a build step, Tidy format leaves it alone, and it never goes into the Lead's requests.
    - **Agent ID** changes the agent's id, the same way as the inspector (see the save's renames
      below).
    - **Draft with AI** writes Role, Responsibilities or the description with the model chosen in
      the header. The text is shown for review before **Use this**.
  - **Build** writes the prompt's remaining `## ` sections one at a time, in document order, like the
    Prompt Starter's chain-fill.
    - **The steps:** sections that are empty or hold a `[PLACEHOLDER]`. Fixed text, such as
      Boundaries, is not a step, and in a mixed section only the placeholder is replaced.
      `[SQUAD AGENTS]` stays the builder's.
    - **What each step sends** (`sectionPrompt`):
      - the step's instructions, which can be edited and saved as a default; saved instructions share
        the Prompt Starter's `AI PRE-PROMPT <NAME>` keys;
      - the setup (no tools for the Lead);
      - the other agents, and for a sub-agent the Lead's role;
      - every section written before it, in full and in order, plus the written sections after it.
    - **The rules sent with it:** build on the earlier sections; do not repeat, restate or paraphrase
      them; leave the topics of later sections to them.
    - **Repetition check:** a reply that still repeats earlier lines is flagged (`repeatedLines`).
      **Fill all remaining** stops there.
    - **Accepting:** **Accept & next** writes the text into the prompt, where Ctrl+Z undoes it, and
      writes the next section with it as context. **Skip** and **Stop** are there too.
    - **Format:** every step also sends a format rule: steps and topics as `###` sub-headings
      (`####` under them), plain sentences and `-` bullets, and no numbered lists, bold, italics or
      backticks. The rule overrides saved instructions that ask for a numbered list. Replies are
      cleaned to that format before they are shown (`headingFormat`), so a fenced example becomes
      an indented block and never adds a `## ` section.
  - **+ Section** injects a new `## ` section after any section. It holds a placeholder, so it joins
    the steps where it was placed. With **Save to my sections** it is kept, with its instructions,
    in the choices store under `SQUAD SECTIONS`.
  - **Output format** (on the prompt bar, and on Build's Output Format step) fills `## Output Format`
    without the model
    ([../frontend/static/js/squad_starter/output_formats.js](../frontend/static/js/squad_starter/output_formats.js)):
    - an output type, Text, Markdown or HTML, written under `### Output type`;
    - optionally a structure: the built-in **Universal Agent Handoff**, or one of your own. Its
      instructions and its skeleton, rewritten to match the output type, go under
      `### Structure: <name>`, with the skeleton indented so its headings stay inside the section;
    - Novous's "Return your result as your reply" line stays at the end;
    - **Save as my format** keeps a name, instructions and a Markdown skeleton in the choices store
      under `OUTPUT FORMATS`.
  - **Tidy format** turns numbered lists, bold, italics and backticks in the written sections into
    `###` sub-headings and plain text, as one undoable edit. The builder's `## Squad Agents` is left
    alone.
  - **Names and descriptions** are cleaned as they are typed or drafted: straight quotes become
    “ ”, a line break becomes a space and a backslash a slash, because the save refuses those
    (below). A draft kept before this is cleaned when it is restored.
  - **What it remembers:**
    - every edit reaches the builder about 0.3 s after typing stops, so it is in the squad's draft
      (below);
    - the last agent per squad, and each agent's tab and build step, are kept in the browser;
    - each agent keeps its own Monaco model (undo, cursor, scroll) while the page is open.
  - **A new agent with no prompt** gets the Lead or sub-agent template when it opens.
  - **Copy design** copies the whole squad in the squad pattern as Markdown.
  - **Switching it off:** the toolbar's **Squad Starter on click** box turns clicks off, so a click
    only selects. The setting is remembered in the browser. Opening the Squad Prompt Starter closes
    the pop-out Prompt Starter, so one prompt is never edited in two places.
  - The pure logic, with its tests in
    [../tests/test_squad_starter_model.mjs](../tests/test_squad_starter_model.mjs), is in
    `squad_starter_model.js`. The default section instructions are shared with the Prompt Starter in
    [../frontend/static/js/starter_prompts.js](../frontend/static/js/starter_prompts.js).

  **Unsaved work is kept as a draft.** A moment after each change, the builder writes the whole draft
  to `library/squads/<id>/.builder-draft.json`, which is gitignored.
  - **Routes:** `PUT` and `DELETE /api/squads/{id}/draft`.
  - **Toolbar:** it shows "Unsaved · draft kept HH:MM".
  - **Reopening the squad** (even after a reload or a restart) restores the draft, with a banner and
    **Discard draft**. The banner also says when the saved squad has changed since the draft was made:
    `version`, a hash of `squad.json`, no longer matches.
  - **A successful save** deletes the draft.
  - **Leaving:** switching squads or leaving the page asks nothing, unless the draft itself could not
    be saved.
- **The Lead's agent list stays current.** It is rewritten whenever a member is added, removed,
  renamed, or has its role or tools changed.
- **The Lead and its sub-agents are created together.** All nodes stay in the draft until **Save
  squad**.

**Test run** starts a run and opens the live squad scratchpad
([section 14](#14-live-context-window-in-the-squad-scratchpad)).

**Backend:** the squad folders API in [../squads/logic_squad_folders.py](../squads/logic_squad_folders.py)
moves its root from `workspace/squads` to `library/squads`.

| Method | Path | Behaviour |
| --- | --- | --- |
| GET | `/api/squads` | List folders: `id`, `name`, `description`, `pattern`, `lead`, member count, `builtin`, `registered` |
| GET | `/api/squads/{id}` | `squad.json`, plus each node from `squad_architect.describe_agent` and its prompt |
| POST | `/api/squads/create` | Same request as today; creates the folder and a skeleton `squad.json` |
| PUT | `/api/squads/{id}` | Saves the whole builder draft in one call (below) |
| POST | `/api/squads/rename` | Changes `name` only. The folder id stays, so the registry entry and metrics keep their key |
| POST | `/api/squads/delete` | **Moves** the folder to `library/.trash/<id>-<timestamp>/` instead of deleting it, because the folder holds agent files, then drops any registry entry and metrics. Refused for built-in squads, and while another squad uses an agent stored in the folder. The library scanner skips dot-folders ([../core_engine/logic_library_sources.py:148](../core_engine/logic_library_sources.py#L148)), and `library/.trash/` is in `.gitignore`. Restore a squad by moving its folder back |

**Save (`PUT /api/squads/{id}`, `SquadArchitect.save_folder`):**

1. **Validate everything first** and report every problem at once:
   - an agent id that already exists outside this folder, or as the other kind (`.md` versus
     `.yaml`), is refused;
   - tools must be registered, and `call_subagent` is not allowed;
   - a new agent needs a prompt;
   - names and descriptions cannot contain double quotes, backslashes or line breaks, because
     Markdown frontmatter is read by a line parser that does not unescape;
   - the pipeline must follow the rules;
   - `code-squad` cannot be redefined;
   - **a rename (`renamed_from`)** needs a file with the old id in this squad's folder. The old id must
     not be another agent in the save or renamed twice, and no other squad may use it. Built-in
     squads keep their ids.
2. Create new agent files and update existing ones:
   - name, description and model are updated;
   - the prompt is replaced only when one is sent;
   - tools go through `agent_library.set_agent_tools`, which also regenerates the
     "Available Tools" section;
   - **a renamed agent's file** is copied to the new id with every setting it has, and its `id` is
     updated. The old id is no longer in the definition, so step 5 moves the old file to the trash.
     The builder records a saved agent's original id as `renamedFrom` until the save. Typing that id
     back undoes the rename.

   Each file is read back the way a run loads it, and then the registry catalog check runs.
3. **Write `squad.json` last.** Its `pattern: "lead"` is what makes the squad appear in squad lists,
   and nothing is written to the registry file.
4. **On any failure,** restore every changed file byte for byte, delete the files this call
   created, and remove the folder if this call created it.
5. **Deleted agents:** this step runs after `squad.json` is saved. It covers agents that the saved
   definition had, as Lead or member, and that this save leaves out.
   - Their files in this squad folder move to `library/.trash/<squad>-<agent>-<timestamp>.<ext>`.
   - A file is kept when the squad is built in, or when another squad still uses the agent. Files
     outside the squad folder are never touched.
   - The response lists each file under `removed_files`, with either `trash` or `kept` and the
     reason, and the builder repeats that in its status line.
   - Until the save, a deleted agent's id is not offered to new agents.

**Migration:** on first start, `workspace/squads/<x>/squad.json` moves to
`library/squads/<x>/squad.json` when the target does not exist yet. Today that is just `planner`.
This follows the existing `migrate_legacy` pattern.

## 14. Live context window in the squad scratchpad

The squad scratchpad dialog ([../frontend/static/js/squad_scratchpad.js](../frontend/static/js/squad_scratchpad.js))
gains a **Context window** view. It lets the person watch the orchestration work while it runs.

### What it shows

- **Each Lead cycle:** the injected context. That is the system prompt, collapsed by default, and the
  [section 5](#5-cycle-context) message, section by section.
- **The Lead's decision** as a card: action, agent, task and assessment. Rejected decisions appear
  in red with the validation error.
- **Each member task:** the prompt Novous built for it.
- **A gauge per model call:** system, context, tool schemas, reply reserve and free space, out of
  `num_ctx`.
  - The estimate comes from `context_window.estimate_tokens` and `window_status`
    ([../core_engine/logic_context_window.py:27](../core_engine/logic_context_window.py#L27)).
  - Once the call returns, the measured `prompt_eval_count` replaces the estimate.
  - It uses the same thresholds as chat: warn at 80%, critical at 95%.
- **What changed:** each cycle-context section is tagged changed or unchanged since the previous
  cycle. Changed sections are expanded and highlighted, for example a new ledger row, a new latest
  result or a moved position. Unchanged sections collapse.
- **Members with tools:** the gauge grows live from `CONTEXT_USAGE` events, and tool calls appear
  from the existing `TOOL_CALL_START` / `TOOL_CALL_END` events.

### Storage

Before every model call, Novous posts a `context` entry:

```json
{
  "cycle": 3, "task_id": "", "agent": "research-lead", "model": "qwen2.5-coder:14b",
  "num_ctx": 8192, "estimated_tokens": 2310, "percent": 28.2,
  "segments": {"system": 640, "context": 1420, "tools": 0, "reply_reserve": 250, "free": 5882},
  "system_prompt": "You are Research Lead. ... ## Decision protocol (added by Novous) ...",
  "sections": [
    {"name": "Objective", "text": "...", "tokens": 22, "changed": false},
    {"name": "Pipeline position", "text": "...", "tokens": 70, "changed": true}
  ]
}
```

The [section 5](#5-cycle-context) caps keep each entry under the scratchpad's 20,000-character entry
limit. Anything longer is truncated and flagged.

### Live delivery

- **Subscribe:** while the run's status is `running`, the viewer subscribes to the run's existing
  SSE stream, `/api/orchestration/stream/{trace_id}`.
- **Fetch new entries:** on each `SCRATCHPAD_ENTRY` event it fetches only the new entries. That uses
  a new `after_version` query parameter on `GET /api/agent-memory/squad-scratchpads/{run_id}`
  ([../scratchpadMemory/interface_scratchpadMemory.py:78](../scratchpadMemory/interface_scratchpadMemory.py#L78)).
- **Controls:** a **Live** badge and a follow toggle that auto-scrolls to the newest call. The
  subscription stops at `RUN_COMPLETE`.
- **Prompt text never crosses telemetry.** The stream carries ids and counts only, and the text comes
  from the local scratchpad.

### Layout

- **The dialog fills the whole browser window.** Only the entries, or the call's details, scroll.
- **Left:** a timeline (`C1 lead → T1 researcher → C2 lead → …`) with status chips.
- **Right:** the selected call's gauge, section cards and decision card.
- **Type filter:** gains `context`, `decision`, `task` and `result`.
- **Opens automatically,** already following the new run, from the builder's Test run, Squad
  Development's Run button and the Runs page.

## 15. Telemetry

New event types are added to `_EVENT_DATA_KEYS` ([logic_orchestration.py:117](logic_orchestration.py#L117)).
**They carry ids and counts only, never prompt, task or result text**, matching the existing policy
for generic squads.

| Event | Data keys |
| --- | --- |
| `LEAD_DECISION` | `cycle`, `action`, `agent_id`, `status` (`success` / `rejected`) |
| `TASK_STATUS` | `task_id`, `agent_id`, `status`, `cycle` |
| `SCRATCHPAD_ENTRY` | `entry_id`, `kind`, `author`, `version` |
| `CONTEXT_USAGE` | `agent_id`, `task_id`, `round`, `estimated_tokens`, `num_ctx`, `percent` |

New `_SAFE_STATUSES` values: `rejected`, `done`, `failed`, `timed_out`, `incomplete`. The `pattern`
field of `RUN_STARTED` also accepts `lead`.

## 16. Deferred

- **Parallel delegation.** It is moot on local Ollama today, because chat and embedding share one
  `MODEL_INFERENCE_LOCK`.
- **A Lead-selected `inputs: [T#]` list** choosing which earlier results a member receives.
- **The same agent at two pipeline positions.**
- **Hard-killing a running model call.** v1 stops at round boundaries.
- **Full per-tool-round message capture for members.** v1 shows token growth and tool-call events.
- **Retiring `builder_steps.js` and the `squad_developement/NNN` rule-flow runner** once the builder
  covers them.

## 17. Implementation order

1. **Squad folders backend (built).** It covers:
   - the root move, `squad.json`, the save with rollback, trash-based delete and migration;
   - `SquadRegistry` reading folder definitions;
   - the `lead` pattern in `SQUAD_PATTERNS` / `normalize_pattern`, with `ensure_runnable` refusing
     to start it until phase 2.

   Code: [../squads/logic_squad_folders.py](../squads/logic_squad_folders.py),
   [../squads/logic_squads.py](../squads/logic_squads.py), and tests in
   [../tests/test_squad_folders.py](../tests/test_squad_folders.py).
2. **`LeadPattern(BasePattern)` in `logic_orchestration.py` (built).** It covers:
   - the context builder, the per-cycle schema (agent enum, plus `action` / `outcome` narrowed when
     delegating or Finish (complete) is impossible), the validator with retries, the ledger, the
     loop and consolidation;
   - scratchpad entries, the `LEAD_DECISION` / `TASK_STATUS` events, and a pipeline check at
     `start()`;
   - the cooperative cancel between steps; `max_cycles`, `max_calls` and `run_timeout_s` are
     enforced.

   `requirements.txt` now requires `ollama>=0.4`. One real decision call against
   `qwen2.5-coder:14b` returned a schema-valid decision. Tests are in
   [../tests/test_lead_pattern.py](../tests/test_lead_pattern.py).
3. **Turn limits (built).** It covers:
   - `Agent.should_stop` / `deadline` / `on_round`, checked in `Agent._guarded_chat` before every
     model call;
   - `serialized_ollama_chat(timeout=...)`, which bounds the wait for the shared inference lock
     plus the request, and raises `TimeoutError`;
   - `run_agent_turn` passing the hooks through;
   - `lead_timeout_s` on decisions, member `timeout_s` capped by the run deadline, and a
     consolidation timeout;
   - `CONTEXT_USAGE` after every Lead call and member round.

   Tests are in [../tests/test_agent_turn_limits.py](../tests/test_agent_turn_limits.py) and
   [../tests/test_lead_pattern.py](../tests/test_lead_pattern.py).
4. **Telemetry and scratchpad (built).** It covers:
   - each squad scratchpad entry carries `seq`, the run version when it was posted;
   - `GET /api/agent-memory/squad-scratchpads/{run_id}?after_version=N` returns only newer entries;
   - `SquadScratchpadService.add_listener` lets orchestration emit `SCRATCHPAD_ENTRY` while a run is
     active.
5. **The live Context window (built).** It lives in
   [../frontend/static/js/squad_scratchpad.js](../frontend/static/js/squad_scratchpad.js), with the
   call-building logic in
   [../frontend/static/js/squad_context_model.js](../frontend/static/js/squad_context_model.js).
   It opens automatically for Lead runs started from Runs, Squad Development or the builder's Test
   run.
6. **Prompt Starter (built).** It covers:
   - the `lead` and `lead_subagent` defaults;
   - `templateKind()`, so the Lead counts as an agent and its sub-agents as sub-agents;
   - the Lead chain-fill instructions;
   - draft mode (`open({ draft })`). Edits pass back to the builder by themselves, tools can be
     added through the frontmatter, and **Save squad** saves from the window.
7. **The Squad folders builder (built).** It lives in
   [../frontend/static/js/views/workspace_view.js](../frontend/static/js/views/workspace_view.js),
   with the draft logic in
   [../frontend/static/js/squads/pipeline_model.js](../frontend/static/js/squads/pipeline_model.js).
   The Squads page's "+ New squad" routes here.
8. **The Squad Prompt Starter (built).** It lives in
   [../frontend/static/js/squad_starter/](../frontend/static/js/squad_starter/). It covers Setup in
   the squad pattern, the section-by-section Build with the no-repeat rules and the repetition check,
   **+ Section**, **Output format**, **Tidy format** and Draft with AI.
9. **Tests:**
   - Python: [../tests/test_squad_folders.py](../tests/test_squad_folders.py),
     [../tests/test_lead_pattern.py](../tests/test_lead_pattern.py),
     [../tests/test_agent_turn_limits.py](../tests/test_agent_turn_limits.py) and
     [../tests/test_live_scratchpad.py](../tests/test_live_scratchpad.py).
   - Node: [../tests/test_pipeline_model.mjs](../tests/test_pipeline_model.mjs),
     [../tests/test_squad_context_model.mjs](../tests/test_squad_context_model.mjs) and
     [../tests/test_squad_starter_model.mjs](../tests/test_squad_starter_model.mjs) and
     [../tests/test_output_formats.mjs](../tests/test_output_formats.mjs). Run them with
     `node --test tests/<file>.mjs`.

## Tool reliability (added after the Planner run)

- **Novous steps:** in a Lead squad, `questionnaire` (Ask the user) and `rag-retriever` (Knowledge search) need
  no agent file (`LEAD_NOVOUS_STEPS`).
  - Ask the user reads the questions from the Lead's task (`LeadPattern.parse_questions`), shows
    `ask_user_window`, and returns Q/A text.
  - Knowledge search uses the task text as the query and returns readable passages.
- **Knowledge:** members with knowledge tools get a *Knowledge you can search* section (`knowledge_section`):
  the branches, and which one an empty branch id uses. `squad.json` `knowledge_branch` sets the squad's
  default (`rag.default_branch`).
- **Run engine:**
  - a squad member's reply that is only a call to a missing tool gets one correction
    (`Agent.correct_fake_calls`);
  - notes a member writes during its task are appended to its result (`_task_notes`);
  - `remind_every_turn` / `tool_reminder` apply in squad runs.
- **Backup checks (added after the Literature Review runs):**
  - `require_tool_call: true` on a member: a reply without a call to one of its own listed tools gets one
    correction ending with its `tool_reminder` (`Agent._tool_call_correction`). A second miss sets
    `Agent.missed_required_tool`; `SubAgentRunner.run_agent_turn` then runs one fresh turn, and if that
    misses too it raises `RequiredToolNotCalled`. The task fails, the reply is discarded and the position
    stays, so the Lead can send the member again. Counted as `no_tool_call` failures with a
    `no_tool_calls` flag in `agent_stats`.
  - The member's context snapshot in the notepad shows the reminder appended to its message.
  - **A reply that opens with `BLOCKED`** (after optional Markdown marks such as `**` or `#`;
    `MEMBER_BLOCKED_RE`) is the member saying it could not do its task. `LeadPattern._run_task` fails the
    task with the member's own words as the reason (`MemberBlocked`), so the Lead sees the real cause. Its
    micro agents do not run, because there is no success to check. The position stays.
  - **A turn that used every tool round** returns `ROUNDS_EXHAUSTED_REPLY` instead of a result. The task
    fails (`MemberOutOfRounds`) instead of passing that placeholder on as finished work.
  - `save-file` (Save to file) Novous step: writes the previous task's own output (`_LeadState.outputs`,
    without the notes block) to `squad_reports/<squad>_<topic words>_<date>.txt` in the file-manager
    folder (`LeadPattern.report_file_name`), never over an existing file (`-2`, `-3`), and reads it back.
    It fails when the step before it did not finish. It saves the last agent result (`LeadPattern.last_work`),
    past a passed citation check, and removes Markdown heading marks when "plain text" was asked for.
  - `check-citations` (Check citations) Novous step, in `novous_steps/check_citations.py`. It checks every
    REFERENCES entry's DOI or URL against the run's raw tool results. It also finds entries listed twice and
    in-text citations with no entry. A failed check still moves the position, so a pipeline edge back to
    the writer opens a loop; `member_sections` shows the writer the problems.
- **Standalone Novous steps (`novous_steps/`):**
  - Code that keeps models in check lives in its own package. It imports only the standard library, never
    Novous, so it can later be copied out with the squads as a standalone system.
    `tests/test_novous_steps.py` enforces this.
  - The contract is in `novous_steps/contract.py`:
    - each step module has `STEP_ID`, `NAME`, `ROLE` (what the Lead reads), `SUMMARY` (what the builder
      shows) and `KIND`;
    - `run(StepInput) -> StepOutput`;
    - optionally `brief(tool_results)`, which is added to the task of the agent whose pipeline edge leads
      to the step.
  - `KIND` is either `check` or `rewrite`. A `check` step is looked past by later steps (`WORK_CHECK_STEPS`).
    A `rewrite` step returns a new version of the work: it becomes that task's output, which later steps act
    on and Save to file saves.
  - The host is `LeadPattern._run_novous_step`. It builds the `StepInput` with `step_input`: the Lead's
    task, the request, the last work and every tool result of the run.
  - Tool results are recorded with the tool's name (`record_tool_evidence`, `tool_results`). Squad notepad
    reads are not evidence, because models wrote them.
  - `build-references` (Build references) is a `rewrite` step:
    - Its `brief` gives the writer every source from `factual_lookup` and `scrape_urls`, each with the exact
      in-text citation to use.
    - It matches the writer's citations to those sources, corrects their form and writes the REFERENCES list
      in APA 7 from the tool data (`novous_steps/citations.py`).
    - The literature-review pipeline is writer → build-references → check-citations → save-file, with edges
      from both steps back to the writer.
  - **View Python code** in the builder's inspector shows a step's code (`GET /api/novous-steps/{id}/code`,
    `SquadArchitect.step_code`). For a standalone step, that is its module and the package modules it uses.
    For a built-in step, it is the `LeadPattern` methods.
- **Builder:** readiness checks (`squads/readiness_model.js`) in the checks list and the Squad Starter
  Setup; tool-aware Build rules; the Lead's Build gets the pipeline order.
- See [../app_documentation/AGENT_TOOLS_GUIDE.md](../app_documentation/AGENT_TOOLS_GUIDE.md).

## Micro agents (micro_agents component)

Micro agents are small LLM helpers with one job each. They are attached to a squad in the diagram and stored in `squad.json` under `pipeline.micro`:
- `{sub-agent: [micro id, ...]}`, up to 4 per sub-agent;
- `{lead: [[id, id], ...]}`, up to 3 pairs.

`validate_pipeline` checks both. Definitions are YAML files in `library/micro_agents/` or `library/squads/<id>/micro/`. The details are in `micro_agents/README.md`.

**After a sub-agent's turn:** `LeadPattern._run_micro_agents` runs the sub-agent's micro agents in parallel. They see its result and *that turn's* tool results, which is the slice of `TOOL_EVIDENCE` recorded during the turn.
- **A checker fails:** the task fails with the exact reasons (`task["micro_problems"]`). If the Lead delegates to the same sub-agent again, `member_sections` shows the reasons under "Problems your micro agents found in your last result".
- **An editor's edit passes:** the edit becomes the work, through `state.work_texts`.
- **`unclear` or `error`:** adds a "Micro agent notes" line to the result.
- **`quotes_from: evidence`:** a checker's quotes must come from the tool evidence, not from the sub-agent's result. When such a checker passes, its first quote is added to the result the Lead reads, under "Verified by micro agents (quoted from the tool results)". It is not added to the work itself (`state.outputs`), which Save to file writes.
- **`fail_when`:** a definition can name `tool.field` findings of its `always_run` micro tools, such as `check_claimed_tools.invented`. When one is set, Python fails the item without asking the model.
- **Not run:** a reply that opens with `BLOCKED` or that ran out of tool rounds fails the task before the micro agents run.

**The Lead's pairs:** after every sub-agent result, each pair runs in parallel on it. Python compares the two answers, and the summary ("they AGREE" or "they DISAGREE", with both answers) is added to the Lead's notes. Pairs are not pipeline nodes, so delegation is unchanged.

**Logging:** every result is posted to the squad notepad as kind `check`.

**Limits:** local model calls still take turns behind `MODEL_INFERENCE_LOCK`, and each result records its time.

### Connecting a sub-agent and its micro agents

- **The prompt section:** the builder keeps a "## Micro Agents" section in each sub-agent's prompt, placed before "## Available Tools", with `applyMicroSection` / `microSectionText` in `squad_starter_model.js`. The section lists:
  - who checks the result, and what each micro agent checks;
  - how to pass;
  - that the sub-agent may ask one to check a draft first.

  The builder also adds the `ask_micro_agent` tool exactly when the sub-agent has micro agents.
- **`ask_micro_agent(micro_id, draft)`** is a built-in tool, provider `micro_agents`.
  - It runs one attached micro agent on a draft, mid-turn, and returns `{micro_id, status, findings}`.
  - The rules come from `ACTIVE_MICRO[trace_id]`, which `LeadPattern.execute` fills and clears: attached micro agents only, and at most 2 calls per task.
  - It posts a `check` entry. It never fails the task; the check after the turn still runs.
- **Live evidence:** `Agent.act` calls `TOOL_RESULT_HOOKS` after every successful tool call, so each result is kept in `TOOL_EVIDENCE` as it happens, with its arguments and agent (`ToolResult.args` / `.agent`).
  - Results of `ask_micro_agent` are not evidence.
  - The tool messages at the end of a turn are kept only when nothing was recorded live.
- **Micro tools** (`micro_agents/tools.py`) are given only to micro agents, through `MicroAgentsHost.for_run(trace_id, agent, turn)`:
  - `search_evidence` finds a phrase in this turn's or this run's tool results;
  - `verify_quotes` checks that quotes appear in the run's tool results;
  - `audit_tool_calls` lists the sub-agent's tool calls with their arguments, and the docstring input and output checks on each.
