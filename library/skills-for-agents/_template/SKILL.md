---
# Copy this folder to library/skills-for-agents/<kind>/<category>/<your-skill-id>/ and change everything below.
# <kind> is squad, agents or subagents. id and category may be left out: they come from the folder names.
name: Example skill
description: Writes a greeting into the output folder, to show how a skill is built.
scripts: [scripts/example.py]
timeout_s: 30
---
# Example skill

## How it works
`hello(name)` writes `hello.txt` with "Hello, <name>!" into `output/` (Novous then copies it to the run's
output folder) and prints
`RESULT: PASS hello: ...`. An empty name is refused with `RESULT: BLOCKED hello: ...`, and so is an
existing `hello.txt` with other content, unless `overwrite` is "yes".

Replace this text with what your commands read, write and check, and with what PASS and BLOCKED mean.

## For the agent
Run hello once with the name the task gives. If the result is BLOCKED, report its RESULT line and stop.
