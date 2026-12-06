# What the Webpage Developer Squad taught us

These lessons come from real Webpage Developer Squad runs on 2026-12-05. They build on the
[application guide](README.md) and the existing [skills guide](../squad_skills/README.md).
Private source content and local user paths are deliberately omitted.

## What was tested

The actual Lead, six members and their ten worker/checker micro agents ran with the local
`qwen2.5-coder:14b` model. Three separate external project folders used the **dashboard** choice and the
same user-provided content folder. Scripted answers supplied the folders and choice instead of opening
windows. Skill working folders and scratchpads were isolated copies, so these runs did not clear another
run's data or appear in the running application's UI history. No agent or model responses were mocked.

| Run | Outcome | Micro agents |
| --- | --- | --- |
| First project | Completed | 10/10 passed |
| Second project | Completed after a project-agent retry | 10/10 passed |
| Third project | Completed | 10/10 passed |
| First project, rerun with the updated reader | Completed in the existing project | 10/10 passed |

In the second run, the project member twice replied without the required `create_structure` command.
Novous rejected that task; the Lead retried the member, which then ran the command successfully. A
completed run is evidence of the full pipeline working, not proof that the model never needs retries.

Each project contained `site/index.html`, its CSS and JavaScript, and desktop/mobile previews. An
additional offline browser check at 1440 and 390 pixels found no horizontal overflow, JavaScript page
errors or remote requests. At least one text chunk from each of the four text inputs was visible; this
check was not a byte-for-byte proof that every source passage was rendered. All six source files were
copied into each project's `content/` folder, and the original files were unchanged.

## Permission failures and working folders

Two existing skill output areas contained directories that the process could not read. A staged skill
normally clears its `input/` and `output/` before copying a run's data, so a protected directory could
stop the command and clearing it would risk someone else's earlier work.

- [The skill runner](../squad_skills/runner.py) checks existing working directories before clearing them.
  If directory access is denied, it leaves them untouched and uses a separate temporary staging area;
  the tool result includes a warning. A real design-profile command and a real CSS command both passed
  against the protected working areas using that fallback.
- Inaccessible or missing source directories are errors, not silently empty input. If the project or
  source itself is inaccessible, the user must resolve that permission problem. Novous does not change
  access-control settings, and other write or cleanup errors are reported.
- Skill test cases now use their own staging folders rather than clearing the skill's previous run data.
  Normal accessible skill calls still use the existing working folders; their last data remains there
  until the next call.

Keep project folders outside Novous. Both normal staging and the project's `content/` snapshot can
contain private input, so do not commit them or publish generated pages without reviewing their contents.

## Reading the supplied content

Two JSON inputs contained a `content` string matching two plain-text inputs. Previously that JSON shape
was counted as read but its embedded text was ignored. The
[content reader](../library/skills-for-agents/squad/web-design/ui-ux-design-patterns/scripts/content.py)
and [format readers](../library/skills-for-agents/squad/web-design/ui-ux-design-patterns/scripts/_readers.py)
now read a JSON `content` string as plain text, including when there is no corresponding text file.

When its text matches a supplied plain-text file, allowing for CRLF versus LF line endings, it is
included once and the match is reported. Both original files remain in the project's `content/` snapshot.
JSON text continues through the HTML escaping used for other content. Tests cover JSON alone, matching
and different text files, and script-like input that must appear as text rather than executable HTML.

## Keep the evidence and compatibility rules

- The Lead judges skill results and micro-agent checks, not a model's unsupported claim. Required-command
  retries, tool-call evidence and checks against invented `RESULT:` lines remain in force.
- A skill PASS requires its own first `RESULT: PASS` line, no reported nonzero exit and no timeout. A
  blocked or failed check must not be presented as a completed page.
- The [flat skills index](../skills/TOC_skills.md) is opt-in. The existing skill library remains
  authoritative for assignments, roles, commands, timeouts and execution modes. Refresh the flat copies
  with `python scripts/migrate_flat_skills.py` after changing legacy skill files.
- The shared Python writer validates syntax and project boundaries and uses a supervised subprocess;
  it does not execute the supplied code. Skill execution is not an OS security sandbox.

## Repeating a scripted dashboard run

For a run of `webpage-developer-squad`, supply these values under `parameters`, replacing the example
folders with your own external project and content folders:

```json
{
  "output_folder": "E:\\Projects\\Dashboard",
  "assets_folder": "E:\\Content\\Example",
  "choices": {"web_style_selector": "dashboard"}
}
```

The project member still calls `choose_project_folder`, the style member calls `ask_user_choice`, and the
design member calls `choose_assets_folder`; the scripted values answer those calls. Open
`site/index.html` in the project folder. Browser validation needs Playwright and an available browser;
missing prerequisites must be reported rather than counted as a pass.

## Verification scope

- Skill runner and flat-skill tests: 73 passed.
- Legacy skill runtime, project-folder and choice-window tests: 58 passed, 19 deselected.
- All 19 built-in skill case suites passed in an earlier targeted run; the changed content skill's cases
  were rerun after its reader change and passed.
- JSON-content tests and the dashboard browser chain: 4 passed.
- The running app's skill API, squad registry and Inventory page responded.

The full repository suite was not run for these dashboard tests. An earlier, separate run observed
`RuntimeError: generator ignored GeneratorExit` in the stream-closing test; that failure was not retested
as part of the dashboard runs.
