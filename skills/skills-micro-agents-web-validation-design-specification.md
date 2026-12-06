# Design specification validation

Legacy skill ID: `micro-agents/web-validation/design-specification`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/micro-agents-web-validation-design-specification/scripts/check.py`.

Assets: `skills/assets/micro-agents-web-validation-design-specification/assets/criteria.json`.

Execution: `copy`, timeout 30 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Design specification validation
description: Checks the design spec before anything is built - every content block placed once in an allowed component and region, complete tokens with readable contrast, ordered breakpoints and every behaviour the components need - and notes when the content fits another page type better.
scripts: [scripts/check.py]
timeout_s: 30
---
# Design specification validation

## How it works
`check_spec()` reads `design/profile.json`, `design/content.json` and `design/spec.json`. It judges them
with this checker's own criteria in `assets/criteria.json`, kept apart from the planner's catalogue on purpose,
so a mistake in one is caught by the other. It changes no file. It checks, in this order:

- **The plan:** the spec is for the profile's page type and layout, and plans the standard stylesheets and
  scripts.
- **Placements:** each one uses a component the profile allows, in a region the layout has, with a content
  block the component can show; the profile's chrome is placed; there is exactly one title.
- **Content:** every content block is placed exactly once as content (a second view of it, such as bars
  beside a table, is allowed); no placement names a block the content lacks; every nav link points to a
  placed block.
- **Tokens:** the light and dark themes have every colour token as `#rrggbb`, and each of 12 text and
  background pairs reaches 4.5:1 in both themes.
- **Fonts and breakpoints:** body, heading and mono fonts are set; `md` is below `lg`, both between 320 and
  2400 px.
- **Behaviours:** every one is known, the profile's are all there, and every placed component's
  behaviours (and its options', such as a filter on a table) are in the spec.

**Notes, never failures:** when the content's signals point to another page type (for example products
with prices on a dashboard), and the spec's own notes about the source colours and fonts.

**BLOCKED:** the first problem found, with the placement, block, theme, pair and ratio, or behaviour.

## For the agent
You are a tester micro agent. Run check_spec with no arguments. Report the RESULT line exactly as printed;
quote the problem it names, and any note line.
