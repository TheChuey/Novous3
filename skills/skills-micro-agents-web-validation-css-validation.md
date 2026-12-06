# CSS validation

Legacy skill ID: `micro-agents/web-validation/css-validation`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/micro-agents-web-validation-css-validation/scripts/_render.py`, `skills/scripts_skills/micro-agents-web-validation-css-validation/scripts/check.py`.

Assets: none.

Execution: `copy`, timeout 150 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: CSS validation
description: Checks the page's stylesheets against the design spec, statically and in a headless browser at phone, tablet and desktop widths.
scripts: [scripts/check.py]
timeout_s: 150
---
# CSS validation

## How it works
`check_css()` reads `design/spec.json`, `site/index.html` and the stylesheets the spec plans
(`site/css/base.css`, `layout.css` and `components.css`). It changes no file.

**Read from the files:**
- every stylesheet's braces balance and its comments close;
- every `var(--np-…)` the stylesheets use is defined in one of them;
- every media query sits at one of the spec's breakpoints;
- every `np-` class the page uses has a rule;
- `components.css` styles exactly the components the spec places: none missing, none extra.

**Seen in a headless browser** (`scripts/_render.py`) at 375, 768 and 1280 px:
- all three stylesheets load;
- the page never scrolls sideways;
- the body text uses the spec's body font;
- the page's background, text and primary colours are the spec's light theme.

The browser runs in its own process with a Python that has Playwright: this Python, or the base Python of
its virtual environment. With no Playwright, or no browser, the check is BLOCKED with that reason; it never
passes without opening the page.

**BLOCKED:** the first problem found, in the order above, with the file, class, width or value.

## For the agent
You are a tester micro agent. Run check_css with no arguments. Report the RESULT line exactly as printed; quote the problem it names.
