"""Repository-level pytest settings.

Skills in library/skills-for-agents/ carry their own example projects and templates (for instance a
tests/test_main.py that a skill copies or runs with unittest). They are skill data, not Novous tests,
so pytest never collects them; the skills' own cases run through tests/test_squad_skills*.py.
"""
collect_ignore_glob = ["library/*"]
