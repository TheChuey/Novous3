# Design classification validation

Legacy skill ID: `micro-agents/web-validation/design-classification`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/micro-agents-web-validation-design-classification/scripts/check.py`.

Assets: `skills/assets/micro-agents-web-validation-design-classification/assets/criteria.json`.

Execution: `copy`, timeout 30 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Design classification validation
description: Checks that the project's design is the page type the user chose - the recorded answer, project.json and the full design profile all agree, and the profile has everything that type needs.
scripts: [scripts/check.py]
timeout_s: 30
---
# Design classification validation

## How it works
`check_classification()` reads `project.json`, `design/selection.json` and `design/profile.json`. It
judges them with this checker's own criteria in `assets/criteria.json`, kept apart from the design profiles on
purpose, so a mistake in one is caught by the other. It changes no file. It checks, in this order:

- **The choice:** the page type is one of dashboard, storybook, landing, admin, magazine and e-commerce;
  the user's recorded answer means that type (common spellings such as "Landing page" or "online shop"
  included); `project.json` records the same type.
- **The profile:** it has every field, is for the chosen type, and was made from the chosen profile file.
- **The type's own design:** its layout, title component and chrome, and all of its signature components
  (for example stat cards, bars, tables and activity on a dashboard; products, categories and a cart on an
  e-commerce page). Every component the profile's rules use is in its component list, in a region the
  layout has.
- **The look:** complete light and dark colour tokens as `#rrggbb`; body, heading and mono fonts; the type
  scale's steps -1 to 5; breakpoints in order; the theme and menu behaviours every page needs.

**BLOCKED:** the first problem found, with the file, field, component or token.

The tester's model also checks, from the run's tool calls, that the member gave select_profile the answer
the user chose in the window.

## For the agent
You are a tester micro agent. Run check_classification with no arguments. Report the RESULT line exactly as
printed; quote the problem it names.
