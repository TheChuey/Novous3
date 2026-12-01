# Making squad agents use their tools

This checklist covers building Lead squads whose agents actually use their tools: searching the
knowledge base (RAG), asking you questions, and handing real results to the Lead. It comes from a
Planner run where three things went wrong:
- the knowledge agent had no tools and made up "No relevant knowledge found";
- the Lead was told to ask questions with a tool it cannot use;
- two agents replied with a made-up `report_success` call, which hid their work from the final
  answer.

## 1. How a Lead squad works

- **The Lead has no tools.** Each turn it does one of two things: it gives the next agent a task, or
  it finishes. It cannot ask you anything, search, read or write.
  - Never put tool names, call syntax or "save to the scratchpad" in a Lead prompt.
  - Describe *which agent does what, in what order, and when to finish*.
  - If the Lead has tools set, they are ignored.
- **Members do the work.** A member sees its tools only through the tool definitions sent with each
  request. The `## Available Tools` section in its file is removed at run time, so the wording of each
  tool's description matters (see 5).
- **A member's reply is its result.** Novous saves it for the Lead and passes it to the next step.
  Anything an agent saves with `write_squad_scratchpad` is extra. Novous now adds those notes to the
  result too.
- **The pipeline decides the order.** The Lead can only choose a step the pipeline allows next, so
  write the Lead's instructions in the pipeline's order.

## 2. Give each agent the tools its job needs

| The agent must… | Give it |
|---|---|
| use the knowledge base | `search_knowledge_branch`, `list_knowledge_branch_documents`, `read_knowledge_branch_document` |
| choose between branches | also `get_knowledge_catalog` |
| ask you questions | `ask_user_window` (a pop-up that waits up to 5 minutes), or use the **Ask the user** step |
| read an earlier step's notes | `read_squad_scratchpad` |

- `ask_user_questions` is the Code Builder's file-based tool. Don't use it in squads.
- In the Squad Prompt Starter, check the `## Available Tools` preview and the **Checks** card in Setup.
- An agent whose prompt says "search the knowledge base" but has no knowledge tools will invent its
  findings. The checks flag this, and **Add knowledge tools** fixes it in one click.

## 3. Asking you questions

- **Easiest: the Ask the user step.** Add it with **+ Novous step → Ask the user** and connect it
  early in the pipeline.
  - The Lead writes the questions in its task, one per line, each ending with "?".
  - You answer in a pop-up, and the next step gets the questions and your answers.
  - Tell the Lead in its Execution Instructions which questions to ask, for example goal horizon,
    background, target role and constraints.
- **Or a member with `ask_user_window`.** Its instructions should say: "Call ask_user_window with a
  JSON object of 2–4 questions, then use the answers."

## 4. The knowledge base (RAG)

- **Which branch is searched.**
  - A search with no branch ID searches the default branch: the squad's **Knowledge branch** setting
    in the builder, else the branch selected in the Knowledge tab.
  - Members with knowledge tools are told the branches at the start of every task, including which
    one an empty ID searches.
- **The Knowledge search step.** Use **+ Novous step → Knowledge search** when you want the search to
  happen whatever the model does.
  - The Lead's task text is the query, and Novous searches without a model.
  - The next step gets the passages with their document paths.
- **Tell the agent what to search for.** For example: "Search for the user's resume, skills and work
  history first, then the target field."
- **Ask for sources.** Have it cite document paths, and say plainly when nothing matched.
- **Index the right material.** Put the documents the squad needs into a branch, check they are
  indexed (Knowledge tab), and select the branch or set it on the squad.

## 5. Tool wording

- Tools → **prompt description** sets the one line a model sees for each tool
  (`tools/data/tool_prompts.json`).
- Novous now ships clearer wording for:
  - the knowledge tools (the branch ID is optional);
  - the squad notepad tools (for extra notes only; "report success" is no longer mentioned).
- Keep each description short. Say when to use the tool, what to pass, and what comes back.

## 6. Prompt wording that keeps results

- **End every member's instructions with what the reply must contain:** "Reply with the full plan,
  phase by phase."
- **Never write steps such as "save, verify, confirm, report success".** Small models answer them
  with a made-up `report_success` call instead of the result. Novous now asks once for the real
  result when that happens, but the prompt shouldn't invite it.
- **Name each tool in the step that uses it,** with what to pass: "Call search_knowledge_branch with
  a short query about…".
- **An agent without tools must not be told to search or read files.**
- **Output types:**
  - Markdown for agents whose text goes into the final report;
  - the Universal Agent Handoff structure for agent-to-agent hand-offs.

## 7. What Novous now does for you

- The **Checks**, in the builder under the canvas and in the Squad Starter Setup with one-click
  fixes, find:
  - tool talk in a Lead prompt;
  - a Lead told to ask with no way to ask;
  - instructions that name agents in a different order than the pipeline runs them;
  - members that promise searching or asking without the tools;
  - prompts naming tools the agent lacks;
  - "report/verify success" wording;
  - "save the result to the scratchpad" steps.
- **Build** in the Squad Starter writes tool-aware instructions:
  - one step per tool;
  - search first;
  - the JSON format for questions;
  - no save, verify or report steps;
  - a final reply step.
- **Build for the Lead** gets the pipeline order and the rule that the Lead only delegates or
  finishes.
- **At run time:**
  - a `report_success`-style reply gets one correction;
  - saved notes join the result;
  - members are told the knowledge branches;
  - per-turn tool reminders work in squad runs.

### Backup checks for local models

Reminders lower the chance that a small model skips its tool, but they cannot stop it: in the
Literature Review runs a member invented its whole result with the reminder on and its context window
only about 11% full, and the run still reported success. Two checks catch it in code:

- **Require a tool call** (`require_tool_call: true`; a checkbox under *Tool use* in the Squad Starter
  Setup tab, and next to *Remind every turn* in the Prompt Starter):
  1. A reply that called none of the agent's own tools gets one correction, ending with its reminder text.
  2. Still none: Novous runs the agent once more in a fresh turn (prompt, task and reminder only).
  3. Still none: the task fails and the reply is thrown away, so nothing made up reaches the next step.
     The Lead sees why and can send the agent again.
- **Save to file** (**+ Novous step**): put it after the agent whose result you want kept. Novous saves
  that result word for word in `squad_reports/` inside the file-manager folder, named from your request
  and the date (for example `literature_review_effects_microplastics_human_health_2026-11-29.txt`), and
  never overwrites an older file. No model is involved, so it cannot claim a save that did not happen.
  If the squad's objective or the save task says "plain text", Markdown heading marks are removed.
- **Build references** (**+ Novous step**): put it right after the writer, with edges on to Check
  citations and back to the writer.
  - The writer's task lists every source the tools returned in this run, each with the exact in-text
    citation to use, for example (Blackburn et al., 2022).
  - The step matches the writer's citations to those sources and corrects their form. It then writes the
    REFERENCES list in APA 7 from the tools' own data.
  - No model writes a reference, so none can be invented, listed twice or have the authors the wrong way
    round. A citation that matches no source is left for Check citations to fail.
- **Check citations** (**+ Novous step**), an agent-to-agent loop: put it between the writer (or Build
  references) and Save to file, with an edge from it back to the writer.
  - It compares every reference's DOI or URL with the raw results the tools returned in this run.
    Squad notepad reads don't count, because models wrote them.
  - These fail the check: a reference no tool returned, one with no DOI or URL, a reference listed twice,
    and an in-text citation with no reference.
  - When the check fails, the Lead sends the writer back, and the writer is shown the list of problems.
    The writer's `max_calls` bounds the loop.
  - A writer can call its tool and still invent references (seen in a run), so this catches what
    *Require a tool call* cannot.
  - **The Literature Review squad** now runs `… → review_writer → check-citations → FINISH`, with the
    loop back to the writer. The writer writes its own REFERENCES again; Build references and Save to
    file are not in its pipeline, but both remain available as Novous steps.
- **View Python code** (inspector, on any Novous step): shows the Python the step runs, read-only.
  - Build references and Check citations are built-in steps of the `novous_steps/` component
    (`novous_steps/steps/`). The component uses only the standard library and no Novous code, so a squad
    and its checks can later be copied out as a standalone system. Novous imports only
    `novous_steps.interface`.
  - A Python step that raises is retried once and then reported as an error (`POLICY`: two attempts,
    then error). A step that returns a failed result is not retried: the squad's loop sends the work
    back.
  - The other steps are still `LeadPattern` methods.

## 8. Micro agents: one-job checkers beside an agent

Micro agents add LLM judgement where Python alone cannot decide, and keep that judgement honest with
Python checks. The application guide's *Micro agents* section covers the parts; this is how to use
them against hallucination.

- **Attach them to the agent that may invent things.** Select it on the canvas and pick from
  **+ Micro agent…**, or use the **Micro agents** section of its inspector.
  - **tool-call tester:** claims about tool calls (tools it never called, wrong result counts,
    misquoted results).
  - **fact checker:** names, numbers, dates and links in its claims.
  - **citation checker:** references and in-text citations against the sources the tools returned.
  - **code reviewer:** syntax, missing imports and undefined names in its code.
  - **editor:** a tighter version of its text that adds no facts.
- **What the agent is told:** the builder writes a `## Micro Agents` section into its prompt and gives
  it the `ask_micro_agent` tool. A fail sends it back with the micro agent's exact reasons; the
  agent's `max_calls` bounds that loop.
- **What runs every time:** a micro agent's `always_run` tools are Python checks run on every item before
  it answers (for example `audit_tool_calls`, `check_claimed_tools`, `verify_numbers`). Each `check`
  entry in the squad scratchpad lists the tools that ran, for example "Tools: audit_tool_calls (Python),
  factual_lookup (model)".
- **Let Python decide what it can:** list conclusive findings in `fail_when`, for example
  `[check_claimed_tools.invented, audit_tool_calls.error]`. A result that names a tool it never called,
  or a turn with no tool calls, then fails without a model answer. The model is left with the judgement
  Python cannot make.
- **Make it quote the tools, not the report:** `quotes_from: evidence` makes a checker's quotes come
  from the tool evidence only. Without it, a checker can "confirm" a claim by quoting the claim itself.
- **Honest failures are not checked:** a member reply that opens with `BLOCKED`, or a turn that ran out of
  tool rounds, fails the task with that reason, and its micro agents do not run. Teach tool-using members
  to start their reply with `DONE:` or `BLOCKED:`.
- **Keep the checker's job narrow:** in the Flask squad runs, checkers asked to judge a whole report
  failed honest work for missing steps. A checker that only compares the report's claim with the tool
  output it names was right on the realistic cases.
- **Try one before you attach it:** **Test micro agent** (one tool, with saved test conditions and the
  step-by-step flow), or the maker's **Test** on a pasted result. Inventory → **Micro agents** shows every
  micro tool's docstring and Python code.
- **Seen in live runs** (qwen2.5-coder:14b):
  - the fact checker failed "invented in 1950" because its lookup said 1947;
  - the tool-call tester failed a writer whose own lookups had returned unrelated articles;
  - a writer skipped the optional `ask_micro_agent` call even when its prompt listed it as a step;
  - a micro agent can answer "unclear", which adds a note but does not fail the task.

## 9. Test loop

1. Run the squad once, with **Test run** on Squad folders.
2. Open **Squad Entries** or **Context Window** in the Scratchpad section.
   - Check each member's result: is it real content, or a `report_success` blob?
   - In the Context window, check what each call was given (tools, the knowledge section).
3. Check the run's agent stats (`GET /api/orchestration/runs/<trace>` → `agent_stats`). The knowledge
   agent's `tool_calls` should be above 0, and `unknown_tool` should be 0. A `no_tool_calls` flag means a
   member needed the correction or the fresh retry; a run status of success alone does not prove the
   tools were used.
4. Fix what the Checks show, then run again.

## 10. Model notes

- `qwen2.5-coder:14b` supports tool calls but drifts into made-up calls and skips tools it isn't told
  to use.
- What helps:
  - fewer tools per agent;
  - explicit "call X with Y" steps;
  - the Novous steps for anything that must happen.
- A larger or tool-tuned model helps most.
