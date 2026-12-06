# Skills for agents (the `squad_skills` component)

A **skill** is a folder of fixed Python scripts plus a `SKILL.md`. An agent runs the scripts' commands with
the `run_skill` tool. It never writes, copies or sees their code.

Skills are built on what the Flask squad showed (`app_documentation/FLASK_SQUAD_LEARNINGS.md`):
- the local model could not write the app;
- it reliably ran one fixed command that was written into its own prompt;
- checking became possible once every command printed `RESULT: PASS` or `RESULT: BLOCKED` on its first line.

Skills turn that into a Novous feature that any agent can use.

Novous imports **`squad_skills.interface`** and nothing else. The component imports only the standard
library and PyYAML, so it can later be copied out with the skills.

The skills themselves live in `library/skills-for-agents/<kind>/<category>/<skill>/`.
**`library/skills-for-agents/readme-skills.md`** explains how to use them and how to write one.

## The library layout

| Kind folder | Who may use its skills |
| --- | --- |
| `squad/` | Any agent: squad sub-agents and Markdown agents. |
| `agents/` | Markdown agents (`library/agents`, agents used in chat). |
| `subagents/` | Squad sub-agents (YAML). |
| `micro-agents/` | Micro agents (workers and testers). They may also use `squad/` skills. |

A skill id is `<kind>/<category>/<skill>`, for example `subagents/code-checks/python-project`. Each skill
folder holds `SKILL.md`, `scripts/`, `assets/` (files the scripts use), `tests/cases.json`, and the
**working folders** `input/` and `output/`. Their contents are run data and are gitignored.

A Lead in a squad decides the steps and has no tools, so it never has skills.

## Modules

| Module | What it holds |
| --- | --- |
| `contract.py` | The data: `Kind`, `Category`, `Skill`, `Command`, `Folders`, `SkillCall`, `SkillResult`, the statuses, the kinds and which agents may use them, and the RESULT line pattern. |
| `library.py` | Scans `<root>/<kind>/<category>/<skill>/SKILL.md`:<br>• frontmatter checks;<br>• the "How it works" and "For the agent" sections;<br>• commands read from the scripts with `ast`, never imported;<br>• `stray_folders`: top folders that are not kinds. |
| `checks.py` | `check_call`: is this call allowed (the agent's own skill, a listed script, a real command, its arguments, no `<placeholder>` left)?<br>`reply_problems`: RESULT lines a reply quotes that no command printed. |
| `runner.py` | `run_staged`: one call through the skill's `input/` and `output/` folders; a `works_in: output-folder` skill goes to `run_in_place` instead.<br>`build_call`: the code that runs it.<br>`read_result`: the status rule.<br>`run_cases`: a skill's `tests/cases.json` in throwaway folders. |
| `prompt.py` | `prompt_section`: the "## Skills" section, with each skill's "For the agent" text and the exact `run_skill` call for every command (or only the commands named, for a micro agent). `call_text`: one exact call. |
| `interface.py` | The only entry point. `find_command` and `command_problems` resolve command names ("name" or "<skill-id>:name") for `required_commands` and micro agents' `commands`. |
| `scripts/pick_folder.py` | The window that asks where a run's output goes. |
| `scripts/ask_path.py` | The window where the user types (or browses to) the folder of assets the agents build with. |

Both window scripts run in their own process, never in a server thread, and print one JSON line.

## How a call runs

1. **The agent's prompt is built.** When an agent file lists `skills:`, Novous keeps the ones from kind
   folders that kind of agent may use, adds the `run_skill` tool and appends the "## Skills" section. The
   tool is pinned, so a model's tool cap never drops it. This happens in `SkillsHost.apply_to_profile`,
   called for YAML sub-agents and, through `PROFILE_HOOKS`, for Markdown agents.
2. **The agent calls `run_skill`** with the script path exactly as the section shows it, for example
   `run_skill {"script": "subagents/code-checks/python-project/scripts/python_checks.py", "command": "run_tests"}`.
3. **Python checks the call** (`check_call`). A refused call returns `status: ERROR` with the reason, so the
   agent can correct it.
4. **The working folders are filled** (`run_staged`, one call at a time per skill):
   - `input/` is emptied, then gets a copy of the run's assets;
   - `output/` is emptied, then gets a copy of the run's output folder (the work so far);
   - tool folders (`.git`, `__pycache__`, `venv`, `node_modules`...) are never copied;
   - a run folder that contains the skill itself, or one over 2000 files or 200 MB, is refused.
5. **The command runs in CodeBuilder's own process**, with the skill's `timeout_s`:
   - the working folder is the skill's `output/`;
   - `NOVOUS_OUTPUT_DIR` (`output/`), `NOVOUS_INPUT_DIR` (`input/`, or empty when the run has no assets)
     and `NOVOUS_SKILL_DIR` (the skill folder) are set;
   - folder paths travel as JSON, so Windows backslashes and non-ASCII letters arrive unchanged.
6. **The results are copied back.** Every file the command added or changed in `output/` is copied to the
   run's output folder. Nothing there is ever deleted. The tool result lists them under `saved`. The last
   call's files stay in `input/` and `output/` for people to look at, until the next call empties them.
   **A `works_in: output-folder` skill skips steps 4 and 6** (`run_in_place`). It runs in the run's output
   folder itself, because some work, such as a virtual environment, holds absolute paths and cannot be
   copied:
   - the folder must be a full path that neither holds nor sits inside the skills library (Novous also
     refuses its own folder: `SkillsHost.unsafe_folder`);
   - one call at a time runs per folder;
   - `saved` comes from a snapshot before and after the command; a new folder that is never copied, such as
     `.venv`, is listed once as `.venv/`.
   If existing skill working directories cannot be accessed, Novous leaves them untouched and uses an
   isolated temporary workspace for that call instead. The tool result includes a warning and the temporary
   workspace is removed after the call. Inaccessible source folders are reported as errors rather than
   silently omitted; an inaccessible project folder still needs its permissions fixed.
7. **Python reads the status** (`read_result`):
   - **PASS** only when the first line is `RESULT: PASS`, the exit code is 0 and the command did not time out;
   - **BLOCKED** when the first line is `RESULT: BLOCKED`;
   - **ERROR** otherwise.

   The agent gets JSON with the status first.

## In a Lead squad run

- **Two windows at the start.** When a run's members have skills, two windows open on the user's PC before
  any agent works:
  1. **Output folder:** where this run's output goes. It opens next to the last one used.
  2. **Assets path:** a text box (with **Browse…**) for the folder of assets the agents build with,
     prefilled with the squad's last one. **No assets** runs without.

  Closing either window stops the run. The last paths are kept per squad in
  `orchestration/data/skill_paths.json` (private, gitignored).
- **Scripted runs.** A test or a repeated validation run can pass `parameters.output_folder` (a full path)
  and `parameters.assets_folder` (an existing folder, or `""` for none) instead of the windows.
- **What members see.** Members with skills get a "Skill folders" section in their task: the output folder
  and the list of asset files.
- **What the Lead sees.** Under every result it sees **"Skill results (run by Novous)"**, each command's own
  RESULT line, so it judges from real output rather than from the member's wording.
- **Invented results fail.** A reply that quotes a RESULT line no command printed in that task fails the
  task (`MemberMisreportedSkill`). Only the status and command are compared, so an honest reply that
  rewords the summary never fails.
- **BLOCKED replies** fail the task with the member's own words, as before (`MemberBlocked`).
- **Outside squads**, the first `run_skill` call of an agent opens the same two windows, and the answer is
  kept for that chat.
- **A member that chooses the folder.** When a member has the tool `choose_project_folder`, no window
  opens at the start (`SkillsHost.defer_folders`). The member's call opens the check-and-confirm window
  (`scripts/choose_destination.py`) in its turn. It runs `check_destination` (`destination.py`) on the
  typed folder:
  - a full path on a drive that exists;
  - not Novous's own folder;
  - writable;
  - at least 50 MB free.

  It creates nothing. Novous runs the same checks again, and only then makes the folder. The folder becomes
  the run's folder, and Novous writes it to the squad notepad as the member's note "Project folder". Until
  then, `run_skill` is refused with a message naming that member.
- **A member that asks for its input folder.** `choose_assets_folder(question)` opens `scripts/ask_path.py`
  with `--none-label "No content"` after the project folder is chosen. The answer becomes the run's assets
  folder (`NOVOUS_INPUT_DIR` for later commands), the note "Assets folder" and the squad's remembered
  path. A member that has this tool gets `run_skill` refused until it has called it.
- **A member that asks a question.** `ask_user_choice(question, options)` opens `scripts/ask_choice.py`,
  with one radio button per option. Novous checks the answer with `match_option` and writes the note
  "<question>". Scripted runs answer through `parameters.choices[<agent id>]`.
- **Required commands.** A sub-agent's `required_commands` lists skill commands it must run. A squad reply
  that came before one of them ran gets one fresh retry naming the exact call, then fails with
  `RequiredCommandNotRun` (`run_agent_turn`).
- **Micro agents run skills too.** A worker or a tester micro agent runs its commands through
  `SkillsHost.run_for_micro`, in the run's folder; each call is recorded as tool evidence by
  `micro:<id>`, and the Lead sees it as `[micro <name>] <command> -> <status>: <RESULT line>`.

## Routes

- `GET /api/skills-for-agents`: the kind folders, each with its categories, skills, commands and problems.
- `GET /api/skills-for-agents/{kind}/{category}/{skill}`: one skill. It includes the "## Skills" text an
  agent gets.
- `GET /api/skills-for-agents/{kind}/{category}/{skill}/code`: `SKILL.md`, the test cases and the scripts,
  for **View skill**.
- `POST /api/skills-for-agents/{kind}/{category}/{skill}/test`: runs `tests/cases.json` in throwaway folders.
  The cases use isolated staging and do not clear a skill's previous run data.
- `GET /api/skill-paths/{squad_id}`: the output folder and assets path the squad's last run used.

The Inventory's **Skills for agents** section lists the skills by kind and has **View skill** and **Test**.
In Squad folders, the agent inspector has a **Skills** picker (squad/ and subagents/ skills), and the squad
inspector's **Run folders** shows what the last run used.

## Tests

- `tests/test_squad_skills.py` covers the component alone, including the working folders.
- `tests/test_squad_skills_runtime.py` works on a copy of the library and covers:
  - every skill's own cases, through real CodeBuilder;
  - `run_skill`, the kind rules, the save rules and the routes;
  - scripted Lead runs: both windows, remembered paths, the Skill results, an invented RESULT line, an
    honest BLOCKED reply, and cancelled windows.
- `tests/test_project_folder_and_required_commands.py` covers `choose_project_folder`, a real in-place
  `create_venv`, `required_commands`, and a tester micro agent's command in a Lead run.
- `tests/test_run_windows.py` covers `check_destination` and the three windows a member opens: confirm and
  create, a closed window, a scripted folder, the content folder and its guard, and a choice.
- `tests/test_webpage_skills.py` covers the Webpage Developer Squad's skills: the libraries agree, and the
  whole chain builds every page type that passes all five checks.
- `tests/test_pipeline_model.mjs` covers the builder's skills field.
- pytest never collects files under `library/`: see `conftest.py`.
