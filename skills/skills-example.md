# Example skill template

This is a non-runnable template, not an indexed skill.

## Purpose

Describe the single job this skill performs.

## When to Use

Describe the task and the allowed roles. Assign a compatible skill and opt in to its tools before use.

## Required Inputs

List required arguments and any user-selected external project or input folder.

## Scripts/Data Used

List approved paths under `skills/scripts_skills/`, or say none. Describe each command and its arguments.

## Assets Used

List paths under `skills/assets/`, or say none. Treat assets as read-only.

## Step-by-Step Instructions

1. Check the inputs and allowed paths.
2. Run only the assigned, approved commands.
3. Use the actual tool output as evidence.

## Verification / Output Rules

Report the command's actual `RESULT: PASS`, `RESULT: BLOCKED`, or `RESULT: ERROR` line. Never invent
a result. Respect the project's output-folder boundary, timeout and exit-code checks.
