"""The squad skills component on its own: no Novous, no model.

Covers the library scan (kind, category, skill), command discovery, the call checks, the code that runs a
call (with awkward Windows paths), the input/ and output/ working folders, the status rule, the reply
check, the prompt section and the two window helpers. The skills' own cases (tests/cases.json) run through
real CodeBuilder in test_squad_skills_runtime.py.
"""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import squad_skills
from squad_skills import interface as sk
from squad_skills import runner

REPO = Path(__file__).resolve().parents[1]
LIBRARY = REPO / "library" / "skills-for-agents"


def make_skill(root: Path, category: str, skill_id: str, script: str, *, front: str | None = None,
               agent: str = "Run it once.", kind: str = "subagents") -> Path:
    folder = root / kind / category / skill_id
    (folder / "scripts").mkdir(parents=True)
    (folder / "scripts" / "tool.py").write_text(script, encoding="utf-8")
    front = front if front is not None else ("name: Tool\ndescription: Does one thing.\n"
                                            "scripts: [scripts/tool.py]\ntimeout_s: 20\n")
    (folder / "SKILL.md").write_text(f"---\n{front}---\n# Tool\n\n## How it works\nIt works.\n\n"
                                     f"## For the agent\n{agent}\n", encoding="utf-8")
    return folder


ECHO = '''import json, os
from pathlib import Path


def where(label="x"):
    """Print the folders Novous gave this command."""
    print("RESULT: PASS where: " + label)
    print(json.dumps({"cwd": str(Path.cwd()), "output": os.environ["NOVOUS_OUTPUT_DIR"],
                      "input": os.environ["NOVOUS_INPUT_DIR"], "skill": os.environ["NOVOUS_SKILL_DIR"]}))


def needs(name, mode="fast"):
    """Takes one required and one optional argument."""
    print("RESULT: BLOCKED needs: " + name)


def build():
    """Reads input/, changes one file of the run's work and adds another."""
    inputs = sorted(p.name for p in Path(os.environ["NOVOUS_INPUT_DIR"]).iterdir())
    outputs = sorted(p.name for p in Path.cwd().iterdir())
    print("RESULT: PASS build: " + json.dumps({"input": inputs, "output": outputs}))
    Path("old.txt").write_text("changed", encoding="utf-8")
    Path("new").mkdir(exist_ok=True)
    Path("new", "made.txt").write_text("made", encoding="utf-8")


def _hidden():
    pass
'''


# --- The library -----------------------------------------------------------------------------------

def test_the_built_in_library_has_four_kinds_and_its_skills_and_skips_the_template():
    kinds = {kind.id: kind for kind in sk.scan(LIBRARY)}
    assert list(kinds) == ["squad", "agents", "subagents", "micro-agents"]
    assert all(kind.description for kind in kinds.values()), "each kind folder has a KIND.md"
    assert [kind.id for kind in kinds.values() if kind.runnable] == ["squad", "agents", "subagents", "micro-agents"]
    assert {c.id for c in kinds["subagents"].categories} == {"code-checks", "files"}
    code_checks = next(c for c in kinds["subagents"].categories if c.id == "code-checks")
    assert code_checks.name == "Code checks" and code_checks.description
    skills = sk.all_skills(LIBRARY)
    assert set(skills) == {"subagents/code-checks/python-project", "squad/documents/markdown-report",
                           "subagents/files/project-assets", "squad/project/project-setup",
                           "squad/python-env/python-venv", "squad/python-env/requirements",
                           "squad/python-env/pywebview-install", "squad/apps/pywebview-webpage",
                           # the Webpage Developer Squad's skills
                           "squad/project/filesystem-organization", "squad/web-design/design-profiles",
                           "squad/web-design/ui-ux-design-patterns", "squad/web-html/html-components",
                           "squad/web-css/css-design-library", "squad/web-js/javascript-development",
                           "micro-agents/web-validation/design-classification",
                           "micro-agents/web-validation/design-specification",
                           "micro-agents/web-validation/html-validation",
                           "micro-agents/web-validation/css-validation",
                           "micro-agents/web-validation/javascript-validation"}
    for skill in skills.values():
        assert skill.ok, (skill.id, skill.problems)
        assert skill.for_agent and skill.how and skill.commands
        for name in ("scripts", "assets", "input", "output"):
            assert Path(skill.folder, name).is_dir(), (skill.id, name)
    assert [c.name for c in skills["subagents/code-checks/python-project"].commands] == ["compile_all", "run_tests"]
    assert sk.stray_folders(LIBRARY) == []


def test_a_folder_at_the_top_that_is_not_a_kind_is_reported(tmp_path):
    make_skill(tmp_path, "cat", "echo", ECHO)
    (tmp_path / "code-checks").mkdir()
    (tmp_path / "_template").mkdir()
    assert sk.stray_folders(tmp_path) == ["code-checks"]
    assert set(sk.all_skills(tmp_path)) == {"subagents/cat/echo"}


def test_the_template_works_once_copied_into_a_category(tmp_path):
    target = tmp_path / "subagents" / "examples" / "hello-skill"
    shutil.copytree(LIBRARY / "_template", target)
    skill = sk.load_skill(target, "examples", "subagents")
    assert skill.ok, skill.problems
    assert skill.id == "subagents/examples/hello-skill" and [c.name for c in skill.commands] == ["hello"]
    hello = skill.commands[0]
    assert [(p.name, p.required, p.default) for p in hello.params] == [("name", True, None), ("overwrite", False, "'no'")]


def test_commands_are_read_without_running_the_script(tmp_path):
    marker = tmp_path / "ran.txt"
    script = f"open(r'{marker}', 'w').write('imported')\n" + ECHO
    folder = make_skill(tmp_path, "cat", "echo", script)
    skill = sk.load_skill(folder, "cat", "subagents")
    assert skill.ok and not marker.exists(), "the scan must never import a skill script"
    assert [c.name for c in skill.commands] == ["where", "needs", "build"], "private functions are not commands"
    assert skill.commands[0].summary == "Print the folders Novous gave this command."


def test_a_broken_skill_is_listed_with_every_problem(tmp_path):
    front = ("id: other\ncategory: elsewhere\nkind: agents\nname: Broken\ncolour: red\n"
             "scripts: [scripts/tool.py, scripts/gone.py, ../x.py]\ntimeout_s: 999\n")
    folder = make_skill(tmp_path, "cat", "broken", "def run(:\n", front=front, agent="")
    problems = " | ".join(sk.load_skill(folder, "cat", "subagents").problems)
    for expected in ("Unknown frontmatter fields: colour", "must equal the folder name", "must equal the category folder",
                     "must equal the kind folder",
                     "description is empty", "timeout_s", "scripts/gone.py is listed", "inside the skill folder",
                     "does not compile", "For the agent"):
        assert expected in problems, expected


def test_a_skill_without_frontmatter_is_reported(tmp_path):
    folder = tmp_path / "cat" / "plain"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("# Plain\n", encoding="utf-8")
    assert "frontmatter" in sk.load_skill(folder, "cat").problems[0]


def test_skill_ids_from_an_agent_file():
    assert sk.skill_ids(["a/b", " a/b ", {"name": {"x": 1}}, "", "c/d/"]) == ["a/b", "c/d"]
    assert sk.skill_ids("a/b") == ["a/b"] and sk.skill_ids(None) == []
    skills, unknown, refused = sk.find(LIBRARY, ["subagents/files/project-assets", "nope/none"])
    assert [s.id for s in skills] == ["subagents/files/project-assets"] and unknown == ["nope/none"] and refused == []


def test_each_kind_of_agent_takes_skills_only_from_its_own_kind_folders(tmp_path):
    for kind in ("squad", "agents", "subagents", "micro-agents"):
        make_skill(tmp_path, "cat", f"{kind}-skill", ECHO, kind=kind)
    ids = ["squad/cat/squad-skill", "agents/cat/agents-skill", "subagents/cat/subagents-skill",
           "micro-agents/cat/micro-agents-skill"]
    usable = {agent: ([s.id for s in found], refused) for agent in ("subagent", "agent")
              for found, _, refused in [sk.find(tmp_path, ids, agent)]}
    assert usable["subagent"] == (["squad/cat/squad-skill", "subagents/cat/subagents-skill"],
                                  ["agents/cat/agents-skill", "micro-agents/cat/micro-agents-skill"])
    assert usable["agent"] == (["squad/cat/squad-skill", "agents/cat/agents-skill"],
                               ["subagents/cat/subagents-skill", "micro-agents/cat/micro-agents-skill"])
    assert sk.allowed_kinds("subagent") == ("squad", "subagents") and sk.allowed_kinds("lead") == ()


# --- Checking a call -------------------------------------------------------------------------------

@pytest.fixture
def echo(tmp_path):
    return sk.load_skill(make_skill(tmp_path / "library", "cat", "echo", ECHO), "cat", "subagents")


TOOL = "subagents/cat/echo/scripts/tool.py"


def test_a_call_names_the_script_as_the_prompt_shows_it(echo):
    for script in (TOOL, r"subagents\cat\echo\scripts\tool.py", "./subagents/cat/echo/scripts/tool.py",
                   "library/skills-for-agents/subagents/cat/echo/scripts/tool.py",
                   r"E:\Novous\library\skills-for-agents\subagents\cat\echo\scripts\tool.py"):
        call, problems = sk.check_call([echo], script, "where")
        assert call is not None and not problems, (script, problems)
    call, _ = sk.check_call([echo], TOOL, "needs()", '{"name": "Ada"}')
    assert call.command.name == "needs" and call.args == {"name": "Ada"}


@pytest.mark.parametrize("script, command, args, expected", [
    ("other/skill/scripts/tool.py", "where", None, "is not a script of your skills"),
    ("cat/echo/scripts/tool.py", "where", None, "is not a script of your skills"),   # the kind is part of the path
    ("subagents/cat/echo/scripts/missing.py", "where", None, "is not one of the scripts"),
    (TOOL, "_hidden", None, "is not a command"),
    (TOOL, "needs", None, "needs the argument name"),
    (TOOL, "needs", {"name": "a", "colour": "red"}, "takes no argument colour"),
    (TOOL, "needs", {"name": "<name>"}, "placeholder"),
    (TOOL, "needs", "not json", "must be a JSON object"),
    (TOOL, "needs", {"name": ["a"]}, "argument values must be text"),
])
def test_calls_the_agent_may_not_make_are_refused_with_the_reason(echo, script, command, args, expected):
    call, problems = sk.check_call([echo], script, command, args)
    assert call is None and expected in problems[0], problems


def test_a_skill_with_problems_cannot_run(echo):
    echo.problems.append("broken on purpose")
    call, problems = sk.check_call([echo], TOOL, "where")
    assert call is None and "broken on purpose" in problems[0]


# --- Running a call: the code, the folders and the status --------------------------------------------

def test_the_call_runs_in_the_output_folder_with_awkward_windows_paths(echo, tmp_path):
    output = tmp_path / "out dir 'quoted' é ñ" / "inner"
    assets = tmp_path / r"assets\with\backslashes"
    call, _ = sk.check_call([echo], TOOL, "where", {"label": "C:\\new\\table"})
    code = sk.build_call(call, sk.Folders(str(output), str(assets)))
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    first, data = done.stdout.splitlines()[0], json.loads(done.stdout.splitlines()[1])
    assert first == "RESULT: PASS where: C:\\new\\table", "arguments reach the command unchanged"
    assert Path(data["cwd"]) == output.resolve() and data["output"] == str(output)
    assert data["input"] == str(assets) and Path(data["skill"]) == Path(echo.folder)


def execute_here(code: str, timeout: float):
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    return done.stdout, done.stderr, done.returncode, False, 0.1


@pytest.fixture
def run_folders(tmp_path):
    """A run: its assets folder and its output folder with some earlier work."""
    assets, output = tmp_path / "run" / "assets", tmp_path / "run" / "out"
    (assets / "docs").mkdir(parents=True)
    (assets / "docs" / "spec.md").write_text("spec", encoding="utf-8")
    (assets / "__pycache__").mkdir()
    (assets / "__pycache__" / "x.pyc").write_bytes(b"0")
    output.mkdir()
    (output / "old.txt").write_text("old", encoding="utf-8")
    (output / "kept.txt").write_text("kept", encoding="utf-8")
    return sk.Folders(str(output), str(assets))


def test_a_call_works_in_the_skills_input_and_output_folders_and_copies_its_work_back(echo, run_folders):
    folder = Path(echo.folder)
    for name in ("input", "output"):
        (folder / name).mkdir()
        (folder / name / ".gitkeep").touch()
    (folder / "output" / "stale.txt").write_text("from the last call", encoding="utf-8")
    call, _ = sk.check_call([echo], TOOL, "build")
    result = sk.run_staged(call, run_folders, execute_here)
    assert result.status == "PASS", (result.problem, result.errors)
    seen = json.loads(result.line.split("build: ", 1)[1])
    assert seen == {"input": ["docs"], "output": ["kept.txt", "old.txt"]}, \
        "the command sees only the run's data: no .gitkeep, no tool folders, nothing from the last call"
    assert sorted(result.saved) == ["new/made.txt", "old.txt"], "only what it added or changed is copied back"
    out = Path(run_folders.output)
    assert (out / "old.txt").read_text() == "changed" and (out / "new" / "made.txt").read_text() == "made"
    assert (out / "kept.txt").read_text() == "kept" and Path(run_folders.assets, "docs", "spec.md").read_text() == "spec"
    assert (folder / "input" / "docs" / "spec.md").is_file(), "the last call's files stay for people to look at"
    assert (folder / "input" / ".gitkeep").is_file() and (folder / "output" / ".gitkeep").is_file()
    assert sorted(json.loads(result.for_agent())["saved"]) == ["new/made.txt", "old.txt"], "the agent sees what was saved"


def test_inaccessible_working_directory_uses_isolated_staging(echo, run_folders, tmp_path, monkeypatch):
    skill_dir = Path(echo.folder)
    locked = skill_dir / "output" / "locked"
    locked.mkdir(parents=True)
    (locked / "previous.txt").write_text("previous", encoding="utf-8")
    (skill_dir / "input").mkdir()
    (skill_dir / "input" / "previous.txt").write_text("previous", encoding="utf-8")
    temp = tmp_path / "temporary"
    temp.mkdir()
    monkeypatch.setattr(runner.tempfile, "tempdir", str(temp))
    scandir = runner.os.scandir

    def deny_locked(path):
        if Path(path) == locked:
            raise PermissionError(13, "Access denied", str(path))
        return scandir(path)

    monkeypatch.setattr(runner.os, "scandir", deny_locked)
    call, _ = sk.check_call([echo], TOOL, "build")
    result = sk.run_staged(call, run_folders, execute_here)
    assert result.status == "PASS", (result.problem, result.errors)
    assert sorted(result.saved) == ["new/made.txt", "old.txt"]
    assert (locked / "previous.txt").read_text(encoding="utf-8") == "previous"
    assert (skill_dir / "input" / "previous.txt").read_text(encoding="utf-8") == "previous"
    assert "isolated temporary staging" in json.loads(result.for_agent())["warnings"][0]
    assert list(temp.iterdir()) == []


def test_isolated_staging_cannot_be_inside_an_assets_folder(echo, run_folders, monkeypatch):
    temp = Path(run_folders.assets) / "temporary"
    temp.mkdir()
    monkeypatch.setattr(runner.tempfile, "tempdir", str(temp))

    def deny_workspace(skill):
        raise PermissionError(13, "Access denied", str(Path(skill.folder) / "output"))

    monkeypatch.setattr(runner, "_check_working_folders", deny_workspace)
    call, _ = sk.check_call([echo], TOOL, "build")
    ran = []
    result = sk.run_staged(call, run_folders, lambda code, timeout: ran.append(code))
    assert result.status == "ERROR" and "inside a run folder" in result.problem
    assert not ran and list(temp.iterdir()) == []


def test_temporary_workspace_failure_is_reported(echo, run_folders, monkeypatch):
    def deny(*args, **kwargs):
        raise PermissionError(13, "Access denied")

    monkeypatch.setattr(runner, "_check_working_folders", deny)
    monkeypatch.setattr(runner.tempfile, "TemporaryDirectory", deny)
    call, _ = sk.check_call([echo], TOOL, "build")
    ran = []
    result = sk.run_staged(call, run_folders, lambda code, timeout: ran.append(code))
    assert result.status == "ERROR" and "isolated skill workspace" in result.problem
    assert "Access denied" in result.problem and not ran


def test_inaccessible_source_directory_is_reported_instead_of_skipped(echo, run_folders, monkeypatch):
    locked = Path(run_folders.assets) / "locked"
    locked.mkdir()
    scandir = runner.os.scandir

    def deny_locked(path):
        if Path(path) == locked:
            raise PermissionError(13, "Access denied", str(path))
        return scandir(path)

    monkeypatch.setattr(runner.os, "scandir", deny_locked)
    call, _ = sk.check_call([echo], TOOL, "build")
    ran = []
    result = sk.run_staged(call, run_folders, lambda code, timeout: ran.append(code))
    assert result.status == "ERROR" and "Access denied" in result.problem
    assert "did not run" in result.problem and not ran


def test_inaccessible_source_root_is_reported(echo, run_folders, monkeypatch):
    source = Path(run_folders.assets)
    original_stat = Path.stat

    def deny_source(path, *args, **kwargs):
        if path == source:
            raise PermissionError(13, "Access denied", str(path))
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", deny_source)
    call, _ = sk.check_call([echo], TOOL, "build")
    ran = []
    result = sk.run_staged(call, run_folders, lambda code, timeout: ran.append(code))
    assert result.status == "ERROR" and "Access denied" in result.problem
    assert "did not run" in result.problem and not ran


def test_missing_source_directory_is_not_treated_as_empty(echo, run_folders, tmp_path):
    call, _ = sk.check_call([echo], TOOL, "build")
    ran = []
    result = sk.run_staged(call, sk.Folders(run_folders.output, str(tmp_path / "missing")),
                           lambda code, timeout: ran.append(code))
    assert result.status == "ERROR" and "no longer exists" in result.problem
    assert "did not run" in result.problem and not ran


def test_a_run_without_assets_gives_the_command_no_input_folder(echo, run_folders):
    """So a command can tell "no assets were given" from an empty assets folder."""
    call, _ = sk.check_call([echo], TOOL, "where")
    result = sk.run_staged(call, sk.Folders(run_folders.output, ""), execute_here)
    assert result.status == "PASS" and json.loads(result.output.splitlines()[1])["input"] == ""
    assert not any(Path(echo.folder, "input").iterdir()) or \
        [p.name for p in Path(echo.folder, "input").iterdir()] == [".gitkeep"]


def test_a_run_folder_that_holds_the_skill_itself_is_refused(echo, tmp_path):
    call, _ = sk.check_call([echo], TOOL, "build")
    ran = []
    for folders in (sk.Folders(str(tmp_path / "out"), str(tmp_path)),          # assets = a folder above the skill
                    sk.Folders(str(Path(echo.folder) / "output" / "x"), "")):  # output inside the skill
        result = sk.run_staged(call, folders, lambda code, timeout: ran.append(code))
        assert result.status == "ERROR" and "this skill's own folder" in result.problem, result.problem
    assert ran == [], "the command never ran"


def test_test_cases_preserve_existing_working_folders(tmp_path):
    folder = make_skill(tmp_path, "cat", "echo", ECHO)
    (folder / "tests").mkdir()
    (folder / "tests" / "cases.json").write_text(json.dumps([
        {"name": "builds", "command": "build", "expect": {"status": "PASS", "files": ["new/made.txt"]}}]), encoding="utf-8")
    for name in ("input", "output"):
        (folder / name).mkdir()
        (folder / name / "previous.txt").write_text("previous", encoding="utf-8")
    skill = sk.load_skill(folder, "cat", "subagents")
    cases, problems = sk.run_cases(skill, execute_here)
    assert [case["ok"] for case in cases] == [True] and not problems, cases
    for name in ("input", "output"):
        assert sorted(p.name for p in (folder / name).iterdir()) == ["previous.txt"]
        assert (folder / name / "previous.txt").read_text(encoding="utf-8") == "previous"


IN_PLACE = '''import json, os
from pathlib import Path


def setup():
    """Makes a tool folder that cannot be copied, changes one file and adds another, where it runs."""
    Path(".venv").mkdir(exist_ok=True)
    Path(".venv", "pyvenv.cfg").write_text("home = x", encoding="utf-8")
    Path("old.txt").write_text("changed", encoding="utf-8")
    Path("app.txt").write_text("app", encoding="utf-8")
    print("RESULT: PASS setup: " + json.dumps({"cwd": str(Path.cwd()), "output": os.environ["NOVOUS_OUTPUT_DIR"],
                                                "input": os.environ["NOVOUS_INPUT_DIR"]}))
'''
IN_PLACE_FRONT = ("name: Setup\ndescription: Works where the run is.\nscripts: [scripts/tool.py]\n"
                  "timeout_s: 20\nworks_in: output-folder\n")


def test_an_in_place_skill_runs_in_the_run_folder_itself_and_reports_what_it_made(tmp_path, run_folders):
    skill = sk.load_skill(make_skill(tmp_path / "library", "env", "setup", IN_PLACE, front=IN_PLACE_FRONT), "env", "squad")
    assert skill.ok and skill.works_in == "output-folder" and skill.in_place, skill.problems
    call, _ = sk.check_call([skill], "squad/env/setup/scripts/tool.py", "setup")
    result = sk.run_staged(call, run_folders, execute_here)
    assert result.status == "PASS", (result.problem, result.errors)
    seen = json.loads(result.line.split("setup: ", 1)[1])
    out = Path(run_folders.output).resolve()
    assert Path(seen["cwd"]) == out and Path(seen["output"]) == out, "it works in the run's output folder"
    assert seen["input"] == run_folders.assets, "it reads the run's assets folder where it is"
    assert result.saved == ["app.txt", "old.txt", ".venv/"], "files it added or changed, then the new tool folder"
    assert (out / ".venv" / "pyvenv.cfg").is_file(), "the tool folder stays where it was made: nothing is copied"
    assert not Path(skill.folder, "output").exists(), "the skill's own working folders are not used"


def test_works_in_must_be_a_known_place(tmp_path):
    front = IN_PLACE_FRONT.replace("output-folder", "somewhere")
    skill = sk.load_skill(make_skill(tmp_path, "env", "setup", IN_PLACE, front=front), "env", "squad")
    assert any("works_in must be one of copy, output-folder" in problem for problem in skill.problems)
    assert sk.load_skill(make_skill(tmp_path, "env", "plain", ECHO), "env", "subagents").works_in == "copy"


def test_an_in_place_run_folder_that_holds_or_is_inside_the_skills_library_is_refused(tmp_path):
    library = tmp_path / "library"
    skill = sk.load_skill(make_skill(library, "env", "setup", IN_PLACE, front=IN_PLACE_FRONT), "env", "squad")
    call, _ = sk.check_call([skill], "squad/env/setup/scripts/tool.py", "setup")
    ran = []
    for output in (tmp_path, library / "squad" / "work", "relative/folder"):
        result = sk.run_staged(call, sk.Folders(str(output), ""), lambda code, timeout: ran.append(code))
        assert result.status == "ERROR" and "did not run" in result.problem, result.problem
    assert ran == [], "the command never ran"


def test_a_command_name_is_found_once_or_reported(tmp_path, echo):
    other = sk.load_skill(make_skill(tmp_path / "lib2", "env", "setup", IN_PLACE.replace("def setup", "def where")
                                     .replace("setup:", "where:"), front=IN_PLACE_FRONT), "env", "squad")
    assert sk.find_command([echo], "build")[1].name == "build"
    assert sk.find_command([echo], "build()")[1].name == "build"
    assert sk.find_command([echo, other], "where") is None, "two skills have it"
    assert sk.find_command([echo, other], "squad/env/setup:where")[0] is other
    assert sk.command_problems([echo], ["build", "needs"]) == []
    problems = sk.command_problems([echo, other], ["where", "nothing"])
    assert "write it as <skill-id>:where" in problems[0] and "not a command of these skills" in problems[1]


def test_the_prompt_section_can_show_only_some_commands(echo):
    text = sk.prompt_section([echo], ["build"])
    assert '"command": "build"' in text and '"command": "where"' not in text and '"command": "needs"' not in text
    assert sk.prompt_section([echo], ["nothing"]) == ""


@pytest.mark.parametrize("stdout, stderr, code, timed_out, status, problem", [
    ("RESULT: PASS run: ok\nmore", "", 0, False, "PASS", ""),
    ("\n\ufeffRESULT: PASS run: ok", "", 0, False, "PASS", ""),
    ("RESULT: BLOCKED run: no", "", 1, False, "BLOCKED", ""),
    ("hello\nRESULT: PASS run: ok", "", 0, False, "ERROR", "no RESULT line first"),
    ("", "Traceback...\nNameError: x", 1, False, "ERROR", "NameError: x"),
    ("RESULT: PASS run: ok", "boom", 3, False, "ERROR", "exited with code 3"),
    ("RESULT: PASS run: ok", "", None, True, "ERROR", "did not finish in time"),
])
def test_python_reads_the_status_from_the_first_line(stdout, stderr, code, timed_out, status, problem):
    result = sk.read_result(stdout, stderr, code, timed_out)
    assert result.status == status and problem in result.problem
    shown = json.loads(result.for_agent())
    assert shown["status"] == status and list(shown)[0] == "status"


def test_the_agent_sees_the_start_of_a_long_output_and_the_end_of_the_errors():
    result = sk.read_result("RESULT: PASS run: ok\n" + "x" * 5000, "e" * 3000 + "LAST", 0)
    shown = json.loads(result.for_agent())
    assert shown["output"].startswith("RESULT: PASS") and "characters in all" in shown["output"]
    assert shown["errors"].endswith("LAST") and len(shown["errors"]) < 1600


# --- What the agent says about it ----------------------------------------------------------------------

PRINTED = ["RESULT: BLOCKED run_tests: 2 tests ran, FAILED (failures=1)\nmore", "RESULT: PASS compile_all: 3 files compile"]


@pytest.mark.parametrize("reply", [
    "DONE: RESULT: PASS compile_all: 3 files compile",
    "BLOCKED: RESULT: BLOCKED run_tests: 2 tests ran, FAILED (failures=1)",
    "DONE: RESULT: PASS compile_all: all files compile fine",      # reworded summary: never a false fail
    "The tests failed; see the result above.",                       # no RESULT line at all
])
def test_an_honest_reply_is_never_failed(reply):
    assert sk.reply_problems(reply, PRINTED) == []


@pytest.mark.parametrize("reply, printed, expected", [
    ("DONE: RESULT: PASS run_tests: 2 tests ran, all passed", PRINTED, "but run_tests printed"),
    ("DONE: RESULT: PASS verify_project: all good", PRINTED, "no command printed that"),
    ("DONE: RESULT: PASS compile_all: 3 files compile", [], "no skill command ran"),
])
def test_a_reply_quoting_a_result_no_command_printed_fails(reply, printed, expected):
    problems = sk.reply_problems(reply, printed)
    assert len(problems) == 1 and expected in problems[0]


def test_the_prompt_section_holds_the_exact_calls(echo):
    text = sk.prompt_section([echo])
    assert text.startswith("## Skills") and "never pass a folder path" in text
    assert f'run_skill {{"script": "{TOOL}", "command": "where"}}' in text
    assert f'run_skill {{"script": "{TOOL}", "command": "needs", "args": {{"name": "<name>"}}}}' in text
    assert "Optional args: mode (default 'fast')" in text and "Run it once." in text
    echo.problems.append("broken")
    assert sk.prompt_section([echo]) == "", "a skill that cannot run is not offered"


# --- The windows: the output folder picker and the assets path --------------------------------------

def test_the_folder_picker_answers_are_read():
    assert sk.read_picked('noise\n{"status": "chosen", "folder": "E:\\\\Out"}') == ("E:\\Out", "")
    assert sk.read_picked('{"status": "cancelled"}') == (None, "No output folder was chosen.")
    assert sk.read_picked('{"status": "error", "message": "no display"}') == (None, "no display")
    assert sk.read_picked("") == (None, "The folder window gave no answer.")
    args = sk.pick_folder_args("Where?", "E:\\Projects")
    assert Path(args[0]).name == "pick_folder.py" and args[1:] == ["--title", "Where?", "--initial", "E:\\Projects"]


def test_the_assets_path_answers_are_read():
    assert sk.read_path('{"status": "chosen", "path": "E:\\\\Assets"}') == (True, "E:\\Assets", "")
    assert sk.read_path('{"status": "none"}') == (True, "", "No assets for this run.")
    assert sk.read_path('{"status": "cancelled"}')[0] is False
    assert sk.read_path('{"status": "error", "message": "no display"}') == (False, "", "no display")
    assert sk.read_path("") == (False, "", "The path window gave no answer.")
    args = sk.ask_path_args("Assets", "Folder?", "E:\\Old")
    assert Path(args[0]).name == "ask_path.py"
    assert args[1:] == ["--title", "Assets", "--prompt", "Folder?", "--initial", "E:\\Old"]


# --- The rule that keeps the component portable ------------------------------------------------------

def test_the_component_imports_only_the_standard_library_and_yaml():
    allowed = set(sys.stdlib_module_names) | {"__future__", "yaml"}
    for path in Path(squad_skills.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            else:
                continue
            outside = [name for name in names if name.split(".")[0] not in allowed]
            assert not outside, f"{path.name} imports {outside}: squad_skills must stay standalone"
