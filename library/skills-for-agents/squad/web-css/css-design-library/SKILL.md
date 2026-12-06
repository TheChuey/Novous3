---
name: CSS design library
description: Writes the page's stylesheets from the design spec with a tested CSS library - tokens for light and dark themes, a responsive layout per layout pattern and styles per component.
scripts: [scripts/css_build.py]
timeout_s: 60
---
# CSS design library

## How it works
- `build_base_css()` writes two stylesheets:
  - **`site/css/base.css`:** the spec's tokens as custom properties for the light and the dark theme (the dark
    theme comes from the reader's system or the theme switch), then `assets/css-theme-examples/base.css`.
    That file holds the spacing, the reset, focus and reduced-motion rules, the elements and the shared
    patterns.
  - **`site/css/layout.css`:** `assets/responsive-layouts/_frame.css` and `<layout>.css`, written mobile first
    with the spec's breakpoints.
- `build_component_css()` writes `site/css/components.css` with `assets/components/<component>.css` for each
  component the spec places, and nothing for the others.

Token values are checked before they are written: a value with `;`, braces, `<` or `>` is refused.

**Both commands:**
- leave a file with the same content unchanged;
- refuse to replace a stylesheet that holds other styles, unless `overwrite` is "yes".

**BLOCKED:**
- no spec yet, or a file plan that names other stylesheets;
- a missing or unsafe token;
- breakpoints out of order;
- a layout or component the library has no styles for.

## For the agent
Run build_base_css with no arguments. Report the RESULT line exactly as printed. If it is BLOCKED, reply
BLOCKED with that line. Your micro agent runs build_component_css; do not run it yourself.
