"""Repository-level pytest settings.

The legacy and flat skill libraries carry example projects and templates (for instance a
tests/test_main.py that a skill copies or runs with unittest). They are skill data, not Novous tests,
so pytest never collects them; the skills' own cases run through tests/test_squad_skills*.py.
"""
collect_ignore_glob = ["library/*", "skills/*"]


def ignore_skill_runtime(path, names):
    from pathlib import Path

    ignored = {"__pycache__"}
    if (Path(path) / "SKILL.md").is_file():
        ignored.update(("input", "output"))
    return ignored.intersection(names)
