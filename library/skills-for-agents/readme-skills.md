# Skills for agents

A **skill** is a folder of fixed Python scripts plus a `SKILL.md`. An agent runs the scripts' commands with
the `run_skill` tool. It never writes, copies or sees their code, and Python reads each command's verdict
from the first line it prints.

This is what made the Flask squad work. The local model could not write the app, but it reliably ran one
fixed command that was written into its own prompt, and it reported the command's first line honestly.
Skills make that a Novous feature for any agent.

The code that runs skills is the `squad_skills/` component; its `README.md` covers the internals.

## Layout

```
library/skills-for-agents/
  readme-skills.md          this file
  _template/                copy it to start a skill (folders starting with _ are skipped)
  squad/                    skills any agent may use: squad sub-agents and Markdown agents
  agents/                   skills for Markdown agents (library/agents, agents used in chat)
  subagents/                skills for squad sub-agents (YAML)
  micro-agents/             skills for micro agents (workers and testers)
    KIND.md                 every kind folder: "# Title", then one paragraph
    <category>/
      CATEGORY.md           "# Title", then one paragraph: what skills in this category do
      <skill-id>/
        SKILL.md            frontmatter + "## How it works" + "## For the agent"
        scripts/            the commands: public top-level functions of these .py files
        assets/             files the scripts use, such as templates (part of the skill)
        input/              working folder: a copy of the run's assets, made before each command
        output/             working folder: a copy of the run's work; the command runs here
        tests/cases.json    test cases, plus the folders they copy in
```

A skill id is `<kind>/<category>/<skill-id>`, for example `subagents/code-checks/python-project`.

| Kind folder | Sub-agents in a squad | Markdown agents | Micro agents |
| --- | --- | --- | --- |
| `squad/` | yes | yes | yes |
| `subagents/` | yes | no | no |
| `agents/` | no | yes | no |
| `micro-agents/` | no | no | yes |

A Lead in a squad decides the steps and has no tools, so it never has skills: give them to the sub-agent
that does the work.

`input/` and `output/` hold run data. Git ignores everything in them except their `.gitkeep`.

## Using skills

### Give an agent a skill

- **A squad sub-agent:** open the squad in **Squad folders**, click the sub-agent, and tick skills in
  **Skills**. Only `squad/` and `subagents/` skills are offered. **View** shows a skill's `SKILL.md`, test
  cases and scripts.
- **Any agent file:** list the skill ids under `skills:`. For a sub-agent this goes in its `.yaml`; for a
  Markdown agent it goes in the `.md` frontmatter:

  ```yaml
  skills:
    - subagents/code-checks/python-project
    - squad/documents/markdown-report
  ```

When the agent is loaded, Novous adds the `run_skill` tool and a "## Skills" section to its prompt. That
section holds each skill's "For the agent" text and the exact call for every command, for example:

```
run_skill {"script": "subagents/code-checks/python-project/scripts/python_checks.py", "command": "run_tests"}
```

A save is refused for an id that does not exist, a skill from a kind folder that agent may not use, a skill
with problems, or a skill on the Lead.

### When a run starts: two windows

When a squad run's sub-agents have skills, two windows open on your PC before any agent works:

1. **Output folder.** Pick where this run's output goes. It opens next to the folder the last run used.
2. **Assets path.** Type (or **Browse…** to) the folder of assets the agents can build with: a starter
   project, data files, notes, images. It is prefilled with the path this squad used last time.
   - **Use this path** checks that the folder exists.
   - **No assets** runs without any.

Closing either window stops the run, and no agent works. The squad's last paths are shown in Squad folders
under **Run folders**. They are kept in `orchestration/data/skill_paths.json`, which is private and not in
git.

An agent used outside a squad, in a chat, sees the same two windows on its first `run_skill` call. The
answer is kept for that chat.

### A member that chooses the project folder

A squad where one member has the tool `choose_project_folder` opens no window at the start. Instead that
member calls the tool in its own turn, and the project folder window opens then.

- **The window checks before anything is made.** The user types a folder, or browses to one, and chooses
  **Check**. Novous then checks four things and says what the folder already holds:
  - it is a full path on a drive that exists;
  - it is not Novous's folder, not inside it, and does not hold it;
  - Novous can write there;
  - at least 50 MB is free.

  **Create here** (a new folder) or **Use this folder** (one that exists) is enabled only when every check
  passed. Closing the window makes nothing.
- **Novous checks again, then creates the folder.** The same checks (`squad_skills/destination.py`) run once
  more on what is there now. Only then is the folder made, if it is missing. The member's result says
  whether it was `created` and what it `holds`, with the checks.
- The chosen folder becomes the run's folder for every skill command, the members' and the micro agents'.
- Novous writes the exact path to the squad notepad as that member's note **"Project folder"**, with
  forward slashes, so a later member reads it with `read_squad_scratchpad` and no model has to copy it from
  the chat.
- A second call in the same run returns the folder already chosen, with no window.
- The run has no assets, unless the run is given `parameters.assets_folder`.
- A `run_skill` call before the folder is chosen is refused, and the refusal names the member that chooses
  it.
- A closed window, or a folder that holds Novous or is inside it, gives the member an error to report as
  BLOCKED.
- A scripted run's `parameters.output_folder` is used without a window, and gets the same checks.

### A member that asks for the folder its commands read

A member with the tool `choose_assets_folder(question)` asks the user, in its own turn, which folder its skill
commands should read, for example "Where is the content for the web page?". The answer can also be none: the
button says **No content**.

- It is asked after the project folder is chosen. An earlier call is refused, and the refusal names the
  member that chooses the project folder.
- The folder must exist, and must fit what Novous copies to a skill (at most 2,000 files and 200 MB). It
  is only read: each later skill command gets a copy as `NOVOUS_INPUT_DIR`.
- Novous writes it to the squad notepad as the member's note **"Assets folder"** (the path, or "none") and
  remembers it for the squad, so the next run's window is prefilled.
- **A member that has this tool must call it before its skill commands.** A `run_skill` call before it is
  refused: "Call choose_assets_folder first". This way the member, not the Lead, asks the user.
- A scripted run's `parameters.assets_folder` is used without a window, and `""` means none.

### A member that asks the user a question

A member with the tool `ask_user_choice(question, options)` asks one question with fixed answers.
`options` is one comma-separated text, for example `"dashboard, storybook, landing"`.

- The window shows one radio button per option, with **OK** and **Cancel**.
- Novous checks that the answer is one of the options, then writes it to the squad notepad as the member's
  note, named after the question. The member uses the answer exactly as returned.
- A closed window, or an answer that is not an option, gives the member an error to report as BLOCKED.
- A scripted run answers through `parameters.choices`, keyed by agent id, for example
  `{"web_style_selector": "dashboard"}`. Case and spaces are ignored.

### What happens on every call

1. Novous checks the call: it must be one of the agent's own skills, a script listed in its `SKILL.md`, a
   real command, and its real arguments, with no `<placeholder>` left. A refused call tells the agent why.
2. The skill's `input/` is emptied and gets a copy of the assets folder. Its `output/` is emptied and gets a
   copy of the run's output folder, which is the work so far.
3. The command runs in `output/`, in its own process, with the skill's time limit.
4. Every file the command added or changed in `output/` is copied to the run's output folder. Nothing there
   is ever deleted.
5. The agent gets the status (PASS, BLOCKED or ERROR), the command's RESULT line, its output, and the list
   of files saved.

The last call's files stay in `input/` and `output/`, so you can look at what the command saw and made.
The next call to that skill empties them first. Only one call runs in a skill at a time.

Some folders are never copied: `.git`, `__pycache__`, virtual environments and `node_modules`. An assets or
output folder of over 2000 files or 200 MB is refused, and so is one that contains the skill itself.

#### Skills that work in the run folder itself: `works_in: output-folder`

Some work cannot be copied. A virtual environment holds absolute paths, and `.venv` is never copied back.
A skill whose `SKILL.md` says `works_in: output-folder` therefore skips steps 2 and 4 above:

- the command runs in the run's output folder itself (`NOVOUS_OUTPUT_DIR` is that folder), and
  `NOVOUS_INPUT_DIR` is the run's assets folder, which it only reads;
- the files it saved are found by comparing the folder before and after the command. A new folder that is
  never copied, such as `.venv`, is reported as one line, `.venv/`;
- the folder must be a full path, outside Novous and outside the skills library. Only one such call runs in
  a folder at a time.

Use it only for work that must happen in place, such as environments and installs. Every other skill keeps
the default, `works_in: copy`.

### Required commands

A sub-agent can list the skill commands it must run before its reply counts:

```yaml
required_commands: [start_project]
```

Each name is a command of the agent's own skills. Write it as `<skill-id>:<command>` when two of its skills
have a command of that name. In a squad run, a reply that came before every listed command ran gets one
fresh retry. The retry message names the exact `run_skill` call. A second miss fails the task with the
reason, and the reply is discarded.

- A command counts when it ran: it printed PASS or BLOCKED, or it started and failed. A call Novous refused
  does not count.
- A member that honestly replies BLOCKED gets no retry: its reply fails the task with its own words.
- Whether the command passed is still judged by the usual checks: the misreport check, BLOCKED, and the
  micro agents.

A save is refused for a name that is not a command of the agent's skills.

### Micro agents that run skills

A micro agent can run skill commands too, from `squad/` and `micro-agents/` skills. Two kinds do:

- **A worker** (`role: worker`) does one job with a skill, for example installing the dependencies.
- **A tester** is a checker with `skills` and `commands`. It runs its commands, then gives its verdict on
  them.

```yaml
role: worker
skills: [squad/python-env/requirements]
commands: [install_requirements]
```

- **The calls:** the micro agent's model writes each `run_skill` call. Python checks that it is one of the
  micro agent's commands, and runs it in the run's folder. A wrong call is sent back.
- **The status:** Python decides it. A worker passes only if every command printed PASS. A tester whose
  command did not pass fails without asking its model.
- **The order:** a member's workers run first, one at a time, in their attached order. Then its other micro
  agents run in parallel, seeing the workers' results. A worker that did not pass fails the task, and the
  others are skipped.
- **What the Lead sees:** each micro agent's command shows under the member's skill results as
  `[micro <name>] <command> -> <status>: <RESULT line>`.

A micro agent has at most two commands.

### What the Lead sees

Under each member's result, the Lead sees **"Skill results (run by Novous)"**: every command's own RESULT
line. A member that quotes a RESULT line no command printed fails its task. A member that honestly reports
BLOCKED fails its task with its own words, so the Lead knows the real reason.

### Scripted runs

A test or a repeated validation run can skip the windows by passing these with the run:

- `parameters.output_folder`: a full path;
- `parameters.assets_folder`: an existing folder, or `""` for no assets;
- `parameters.choices`: the answers to `ask_user_choice`, by agent id, for example
  `{"web_style_selector": "dashboard"}`.

### Inventory

**Inventory → Skills for agents** lists every skill by kind and category, with its commands and any
problems.
- **View skill** shows `SKILL.md`, the test cases and the scripts.
- **Test** runs the skill's `tests/cases.json`.

## Writing a skill

1. Copy `_template/` to `<kind>/<category>/<your-skill-id>/`. The id must be lower-case letters, digits
   and hyphens. A new category needs a folder with a `CATEGORY.md`.
2. Write `SKILL.md` and the scripts, following the rules below.
3. Write `tests/cases.json` and press **Test** in the Inventory until every case passes.
4. Give the skill to an agent.

The server ignores changes under `library/skills-for-agents/` only if this folder already existed when
`python server.py` started. After that, editing a skill, or a skill call copying files into `input/` and
`output/`, never restarts the server in the middle of a run.

### SKILL.md

```markdown
---
name: Python project checks
description: Compiles every Python file in the output folder and runs its unit tests.
scripts: [scripts/python_checks.py]
timeout_s: 90
---
# Python project checks

## How it works
For people: what each command reads, writes and checks, and what PASS and BLOCKED mean.

## For the agent
Short and plain: when to run which command, and what to do with a BLOCKED result.
```

- `id`, `category` and `kind` may be given. If they are, they must equal the folder names.
- `timeout_s` runs from 1 to 480 seconds. The default is 60.
- `works_in` is `copy` (the default) or `output-folder`; see "Skills that work in the run folder itself".
- The "For the agent" text goes into the agent's prompt, followed by the exact `run_skill` call for every
  command. Novous rebuilds these calls every time the agent is loaded, so they always match the scripts.

### Rules every command follows

1. **The first line it prints is the verdict:** `RESULT: PASS <command>: <summary>` or
   `RESULT: BLOCKED <command>: <summary>`. The lines its verdict rests on come next.
   - PASS also needs an exit code of 0 and no timeout.
   - Output with no RESULT line first counts as ERROR.
2. **It never raises.** It catches every exception and prints BLOCKED with the reason. See `_report` in the
   template.
3. **It uses only the folders Novous gives it:**
   - the working folder, `NOVOUS_OUTPUT_DIR`, is the skill's `output/`, and what it writes there reaches
     the run's output folder;
   - `NOVOUS_INPUT_DIR` is the skill's `input/`, holding the run's assets. It reads them and never changes
     them. The variable is empty when the user chose **No assets**, so a command that needs assets prints
     BLOCKED;
   - `NOVOUS_SKILL_DIR` is the skill's own folder. Its files are in `assets/`.

   A script never contains a personal path, and never asks the agent for a folder.

   **The exception:** a `works_in: output-folder` skill works in the run's output folder itself, so
   `NOVOUS_OUTPUT_DIR` is that folder. It may start other processes there, such as the project's own Python
   in `.venv`. It still writes nothing outside that folder.
4. **It refuses unsafe work:**
   - it overwrites a file with different content only when the agent passes `overwrite="yes"`;
   - it writes nothing outside `output/`.
5. **Arguments are text.** Each one has a plain name, and the docstring says what it holds. Keep a command
   to zero, one or two arguments: the model fills them in, and fewer is safer.
6. **The first line of its docstring** is the command's description in the agent's prompt.
7. **It uses the standard library only**, unless the skill says which interpreter has the packages it needs.
   `sys.executable` is CodeBuilder's interpreter.

Functions whose names start with `_` are helpers, never commands.

### Test cases

`tests/cases.json` is a list of cases. Each case runs like a real call, in its own throwaway run folders,
through the skill's `input/` and `output/`. When the cases finish, those working folders are emptied.

```json
[
  {"name": "a clean project passes", "command": "compile_all", "output": "projects/clean",
   "expect": {"status": "PASS", "output_contains": "2 files compile"}},
  {"name": "lists the assets", "command": "list_assets", "input": "given/basic",
   "expect": {"status": "PASS", "output_contains": "2 asset files"}},
  {"name": "no assets blocks", "command": "list_assets", "no_assets": true,
   "expect": {"status": "BLOCKED"}}
]
```

- `input` names a folder in `tests/` that is copied into the case's assets.
- `output` names a folder in `tests/` that is copied into the case's output folder: the "work so far".
- `no_assets: true` runs the case as if the user chose **No assets**.
- `args` is optional, and so is `script`, which a skill with several scripts needs.
- `expect` can check `status`, `output_contains` (a text or a list of them), and `files`. `files` are the
  paths that must reach the run's output folder.

The cases also run in `python -m pytest tests/test_squad_skills_runtime.py`. pytest never collects files
under `library/`.

## The example skills

| Skill | Commands |
| --- | --- |
| `subagents/code-checks/python-project` | `compile_all`, `run_tests`: does the project in the output folder compile, and do its unit tests pass? Zero tests is BLOCKED. |
| `subagents/files/project-assets` | `list_assets`, `copy_assets`, `check_required`, `copy_templates`: list and copy the run's assets, copy a template set from the skill's `assets/`, check required files. |
| `squad/documents/markdown-report` | `build_report`, `check_sections`: build `report.md` from the Markdown assets, then check its sections. |
| `squad/project/project-setup` | `start_project`, `check_project`: write `project.json` and `requirements.txt` once, then check them. Works in the folder itself. |
| `squad/python-env/python-venv` | `create_venv`: make the project's `.venv`, after checking that the folder the agent read from the notepad is the run's folder. |
| `squad/python-env/requirements` | `add_requirements`, `install_requirements`, `verify_requirements`: the project's `requirements.txt` is its only list of dependencies; these add checked lines, install them with the project's own pip, and verify them. |
| `squad/python-env/pywebview-install` | `verify_pywebview`: pywebview imports with its backend, and a hidden window opens and closes. |
| `squad/apps/pywebview-webpage` | `build_webpage`, `check_webpage`: fill the skill's example page with one text, then open it in a hidden pywebview window and read what it shows. |

### The Webpage Developer Squad's skills

Together these turn content into one page of six types: dashboard, storybook, landing, admin, magazine or
e-commerce. No agent writes HTML, CSS or JavaScript. Each command builds from a tested library kept as
data in the skill's `assets/`, so a new page type, component or theme means editing data, not agents.

| Skill | Commands |
| --- | --- |
| `squad/project/filesystem-organization` | `create_structure`: make `content/`, `design/` and `site/` (with `css/`, `js/`, `images/`) and `project.json` in the project folder. Works in the folder itself, never touches existing files, and refuses a folder that holds another project. |
| `squad/web-design/design-profiles` | `select_profile(page_type)`: record the user's answer. `apply_profile`: expand it into `design/profile.json`, which holds the layout, regions, component rules, light and dark tokens, fonts, type scale, breakpoints and behaviours. |
| `squad/web-design/ui-ux-design-patterns` | `analyze_content`: read the content folder into one content model, `design/content.json`. It reads HTML with CSS, Markdown, text, CSV, JSON and images, and uses starter content when there is none. `plan_layout`: place every block in one component and region, and write `design/spec.json` and `spec.md`. |
| `squad/web-html/html-components` | `build_structure`: the document shell with landmarks and region markers. `build_components`: fill it from the component templates (a Mustache subset that escapes everything), copy the pictures, and write `site/index.html`. |
| `squad/web-css/css-design-library` | `build_base_css`: the tokens as custom properties (light and dark), the reset and type, and the layout. `build_component_css`: styles only for the components the page uses. |
| `squad/web-js/javascript-development` | `build_core_js`: `main.js`, which holds the DOM helpers and starts each behaviour. `build_behaviours`: only the behaviours the page needs, and `design/behaviours.json`. |
| `micro-agents/web-validation/design-classification` | `check_classification`: the user's answer, `selection.json`, `project.json` and the profile agree, and the profile has its type's layout, title, chrome and signature components. |
| `micro-agents/web-validation/design-specification` | `check_spec`: every block placed once in an allowed component and region, complete tokens, 12 text pairs at 4.5:1 in both themes, ordered breakpoints, every behaviour covered. It notes when the content fits another type better. |
| `micro-agents/web-validation/html-validation` | `check_html`: the page is well formed and accessible (one h1, landmarks, alt, labels, unique ids), its pictures are in site/ and its id links resolve, its CSS and JS links follow the file plan (check_css and check_js load those files), and every content text is on the page. |
| `micro-agents/web-validation/css-validation` | `check_css`: the braces balance, `var()` names are defined, media queries are at the breakpoints, every class is styled; then, in a headless browser at 375, 768 and 1280 px, no sideways scrolling, and the font and colours match. |
| `micro-agents/web-validation/javascript-validation` | `check_js`: `node --check`, then in a headless browser no errors, every behaviour starts and passes its interaction steps, and the desktop and mobile previews are saved. |

The two browser checks run Playwright in their own process, with this Python or the base Python of its
virtual environment. Their `_render.py` copies must stay identical, and `tests/test_webpage_skills.py`
asserts that they do. With no Playwright they are BLOCKED; they never pass without the browser.
