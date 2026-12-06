# Micro agents

A micro agent is a small LLM helper with **one job** and its own 0–2 tools. It looks at **one item at a time** and replies in a JSON shape that **Python checks** before the answer counts.

In Squad folders, micro agents are attached in the diagram:
- **To a sub-agent.** After each of the sub-agent's turns, its micro agents run on the result: its workers
  first, one at a time, then the others **in parallel**.
  - A checker's `fail` sends the sub-agent back with the exact reasons.
  - An editor's checked edit becomes the work.
  - A worker's failed command fails the task, and the others are skipped.
- **To the Lead, in pairs.** After each sub-agent result, both micro agents in a pair run in parallel. The Lead receives both answers and whether they **agree**, in its notes.

Novous imports **`micro_agents.interface`** and nothing else. The component imports only the standard library, PyYAML and `novous_steps.interface`.

## Modules

| Module | What it holds |
| --- | --- |
| `contract.py` | The data each side passes:<br>• `MicroAgentDef`, `MicroItem`, `MicroResult`, `GroupResult` and `PairResult`;<br>• the `MicroHost` protocol;<br>• the roles and input kinds. |
| `definitions.py` | Loads, validates and saves the YAML definitions. |
| `prompt.py` | The generic prompt, filled from a definition, and the answer schema for each role. |
| `micro_tools/` | The micro tools: one module per category, plus a registry. |
| `runner.py` | Everything that runs:<br>• splits the input into items;<br>• runs one micro agent, checking every answer;<br>• runs a group or a pair in parallel. |
| `interface.py` | The micro-agent interface: the only entry point. |

## Definitions (YAML)

Shared definitions are in `library/micro_agents/<id>.yaml`. A squad's own are in `library/squads/<id>/micro/<id>.yaml`; when both have the same id, the squad's own wins.

To make one, start from `library/micro_agents/_template.yaml`. You normally change only these fields:
- `name`;
- `focus`: its one job, in one sentence;
- `tools`;
- `input`;
- `example`.

The generic prompt adds the rules that keep a small model honest:
- do one job;
- use only the evidence;
- quote exact words;
- answer "unclear" rather than guess;
- reply in JSON only.

| Field | Values |
| --- | --- |
| `role` | `checker`: answers `{verdict: pass\|fail\|unclear, reason, quotes}`.<br>`editor`: answers `{text, changes}`.<br>`finder`: answers `{answer, quotes}` through the novous_steps bridge.<br>`worker`: does one job by running skill commands; answers one `{script, command, args}` call per command. |
| `skills` and `commands` | The skills (from `library/skills-for-agents/squad/` or `micro-agents/`) and the 1–2 commands it runs from them, written as "name" or "<skill-id>:name". A worker needs both. A checker that has them is a **tester**: it runs its commands, then gives its verdict on their output. Editors and finders have neither. |
| `input` | What Novous hands it, one item at a time:<br>• `work`: the whole result;<br>• `claims`: each sentence that states a fact;<br>• `tool_calls`: the result, together with each tool result of the turn;<br>• `code`: each code block;<br>• `task`: the task. |
| `tools` | 0–5 of its own tools. A finder needs at least one. |
| `always_run` | The micro tools from `tools` that Python runs on every item before the answer. They must be auto tools. |
| `quotes_from` | `any` (default): a checker may quote the item, its evidence or the task. `evidence`: its quotes, and the links and numbers in its reason, must come from the evidence alone, so a pass cannot rest on the sub-agent's own words. In a Lead squad, such a checker's passing quote is shown to the Lead with the result. |
| `fail_when` | `tool.field` rules over `always_run` outputs. When one of those outputs has that field set (a non-empty list, text or true), **Python fails the item without asking the model**. For example, `check_claimed_tools.invented` fails a result that names a tool it never called, and `audit_tool_calls.error` fails a result whose turn called no tools. |
| `policy` | `{attempts: 2, on_exhausted: error}` by default, the same as `novous_steps.POLICY`. |

## What Python checks

- **Checker:** a `pass` or `fail` must quote exact words from the item or its evidence. Links and numbers in its reason must appear there too.
- **Editor:** the new text may not add links or numbers that the original and its evidence lack.
- **A micro agent's own tool call:** checked against the tool's docstring (arguments, then the output shape), as in `novous_steps`.
- **`tool_calls` input:** if a result names a tool that was not called in the turn, the item fails **without asking the model**.
- **`fail_when`:** a conclusive finding of an `always_run` micro tool fails the item **without asking the model**, for any input kind.

A failed check is sent back to the micro agent. When the policy's attempts are used up, the item ends with `on_exhausted`.

## Workers and testers: micro agents that run skill commands

A micro agent with `commands` runs them before anything else:

1. Its model is shown the exact `run_skill` call of each command, and answers `{script, command, args}`.
2. Python checks that the call is that command, and has the host run it (`MicroHost.run_skill`). A wrong or
   refused call is sent back, up to the policy's attempts; then the item fails with "it did not run X".
3. **Python decides the status from the skill's own RESULT line**, never from the model:
   - a **worker** passes only when every command printed PASS, and stops at the first that did not;
   - a **tester** whose command did not pass fails at once, without asking its model; when every command
     passed, its model gives the usual checked verdict, with the commands' output as evidence.

In a group, workers run first, one at a time, in their attached order, and their results are passed to the
others as evidence. A worker that did not pass fails the group, and the others are skipped with a note.
The component never imports the skills: the host gives `skill_prompt` and `run_skill`, and checks the
definition's skills and commands when it loads or saves it (`SkillCheck`).

## Micro tools (only micro agents get them)

Micro tools are self-contained Python checks over what a squad run's tools really returned. They live in `micro_tools/`, one module per category.

Each tool is shaped like any Novous tool:
- string arguments;
- a docstring with its argument choices and `Returns JSON: {...}`;
- JSON text back.

Its first argument, `ctx` (`contract.ToolContext`), is the run's evidence: this turn's and the run's tool results, the tool specs, and the tool names. The host provides it; the model never sees it.

| Category | Tools |
| --- | --- |
| Tool calls | `audit_tool_calls`, `check_claimed_tools`, `check_result_counts` |
| Evidence | `search_evidence`, `verify_quotes`, `verify_numbers`, `check_links` |
| Citations | `check_citations`, `list_citable_sources` (these reuse the novous_steps citation code) |
| Code | `check_python_syntax`, `check_imports`, `list_undefined_names` |
| Text and editing | `diff_facts`, `check_required_sections`, `text_stats` |

**Running them every time:** a definition's `always_run` lists the micro tools Python runs on every item before the micro agent answers. Only tools that can fill their own arguments from the item qualify (marked "auto"). Their outputs go into the Evidence. The model picks at most one of the remaining tools.

**Seeing the code:** Inventory → Micro agents has **View Python code** for each tool, and so does the maker's tools list. It shows the tool's own function first, then its module (`GET /api/orchestration/micro/tools/{name}/code`).

## A sub-agent and its micro agents

- **The prompt section:** the builder writes a "## Micro Agents" section into the sub-agent's prompt. It covers who checks the result, how to pass, and how to ask first.
- **The tool:** the builder adds `ask_micro_agent(micro_id, draft)`, so the sub-agent can have one of its micro agents check a draft before it replies. It may do this at most 2 times per task.

## Built-in micro agents

- **`tool-call-tester`:** checks that the result reports each tool result faithfully. Tools: `audit_tool_calls`, `verify_quotes`.
- **`fact-checker`:** checks each claim. Tools: `factual_lookup`, `search_evidence`.
- **`code-reviewer`:** checks each code block for bugs against the task.
- **`editor`:** makes the text clearer and shorter without changing any fact.

Workers and testers usually belong to one squad, in `library/squads/<id>/micro/`, because their commands
are that squad's job. The Skill Software Squad has four: `project-tester`, `dependency-installer` (a worker),
`dependency-tester` and `webpage-tester`.

## In Novous

- **Host:** `MicroAgentsHost` (`micro_host`) in `orchestration/logic_orchestration.py`. It provides the model calls, tools and tool specs, through `steps_host`.
- **Routes:** `/api/orchestration/micro/agents` covers list, get, save, delete, `validate` and `test`. `/api/orchestration/micro/template` returns the template.
- **Squad save format:** `pipeline.micro` in `squad.json`, which `validate_pipeline` checks:
  ```json
  {"writer": ["fact-checker", "tool-call-tester"], "lead-id": [["fact-checker", "editor"]]}
  ```
  A sub-agent can have up to 4 micro agents, and the Lead up to 3 pairs.
- **Run time:** `LeadPattern._run_micro_agents`. Each result is posted to the squad notepad as kind `check`.
- **Skill commands:** `_RunMicroHost.run_skill` runs them through `SkillsHost.run_for_micro`, in the run's
  folder, and records each call as tool evidence by `micro:<id>`. The Lead sees them under the member's skill
  results as `[micro <name>] <command> -> <status>: <RESULT line>`. `ask_micro_agent` refuses a micro agent
  with commands: its commands run after the member's turn.
- **In the builder (Squad folders):**
  - **+ Micro agent…** attaches a micro agent to the selected sub-agent. With the Lead selected, pick two to give it a pair.
  - Click a chip to see the micro agent, edit its YAML, test it or detach it.
  - **New micro agent…** opens the maker.
- **Parallel, honestly:** tool calls run in parallel. Local model calls queue behind Novous's model lock, so on one GPU the micro agents take turns. Each result records its time.

## Tests

`tests/test_micro_agents.py` covers:
- the component and the generic prompt;
- each role's checks;
- groups and pairs;
- the validator;
- squad runs with scripted models;
- workers and testers: validation, the status taken from the skill, a wrong call sent back, workers first,
  and a failed worker skipping the testers;
- the regression in which micro agent YAML was read as sub-agents.
