# Design profiles

Legacy skill ID: `squad/web-design/design-profiles`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-web-design-design-profiles/scripts/profiles.py`.

Assets: `skills/assets/squad-web-design-design-profiles/assets/profiles/admin.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/dashboard.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/e-commerce.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/landing.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/magazine.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/storybook.json`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/README.md`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/fonts.json`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/layouts.json`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/palettes.json`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/type-scales.json`.

Execution: `copy`, timeout 30 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Design profiles
description: Records the page type the user chose (dashboard, storybook, landing, admin, magazine or e-commerce) and expands its design profile into the project's full design.
scripts: [scripts/profiles.py]
timeout_s: 30
---
# Design profiles

## How it works
Each page type has a **design profile**, a data file in `assets/profiles/<type>.json`: its layout, colour
palette, fonts, type scale, corner radius, the component that shows the title, the chrome (header, sidebar,
footer), the **rules** that place each kind of content in a component, and the behaviours every page gets.
The names a profile uses are resolved from `assets/web-design-patterns/` (layouts, palettes with light and
dark themes, fonts, type scales); its README explains the rules. Adding a page type means adding one profile
file: no agent and no script changes.

- `select_profile(page_type)` records the type the user chose in `ask_user_choice`:
  - it accepts the six types and common spellings ("Landing page", "Admin panel", "ecommerce");
  - it writes `design/selection.json` and the `page_type` in `project.json`;
  - **BLOCKED:** no `project.json` (run `create_structure` first), a type with no profile (the line lists the
    valid ones), a profile with problems, or a project already set up as another type (unless `overwrite` is
    "yes").
- `apply_profile()` expands the chosen profile into `design/profile.json`: the layout and its regions, the
  light and dark colour tokens, the font stacks, the type steps in rem, the rules with their regions, every
  component the page may use, the behaviours and the breakpoints.
  - **BLOCKED:** no selection yet, or a profile that refers to a layout, palette, font or type scale that does
    not exist.

Both commands leave a file with the same content unchanged, so a second run passes without redoing anything.

## For the agent
Run select_profile with the exact answer the user gave to ask_user_choice as page_type, and nothing else.
Report the RESULT line exactly as printed. If it is BLOCKED, reply BLOCKED with that line.
