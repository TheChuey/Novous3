# JavaScript validation

Legacy skill ID: `micro-agents/web-validation/javascript-validation`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/micro-agents-web-validation-javascript-validation/scripts/_render.py`, `skills/scripts_skills/micro-agents-web-validation-javascript-validation/scripts/check.py`.

Assets: `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/accordion.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/cart.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/category-filter.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/form-validate.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/nav-toggle.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/story-nav.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/table-filter.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/table-sort.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/tabs.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/theme-toggle.js`.

Execution: `copy`, timeout 150 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: JavaScript validation
description: Checks the page's scripts - syntax with Node, then every behaviour the spec needs is worked by hand in a headless browser - and saves desktop and mobile previews.
scripts: [scripts/check.py]
timeout_s: 150
---
# JavaScript validation

## How it works
`check_js()` reads `design/spec.json`, `site/index.html` and the scripts the spec plans
(`site/js/main.js` and `behaviours.js`).

**Read from the files:** each script passes `node --check` (Node.js must be installed).

**Seen in a headless browser** (`scripts/_render.py`):
- the page logs no errors, throws none, and asks for no missing file;
- every behaviour the spec needs has started (`data-np-started` on `<html>`);
- each behaviour passes the interaction steps in this checker's own `assets/criteria/<behaviour>.js`,
  in a fresh page at the width the criteria name. For example, the menu button opens and closes the
  links on a phone, a column header re-sorts the table, and adding to the cart raises the count;
- with its scripts running, the page never scrolls sideways at 375 or 1280 px.

It then saves `design/preview-desktop.png` (1280 px wide) and `design/preview-mobile.png` (375 px wide),
each at most 2400 px tall. These are the only files it writes.

The browser runs in its own process with a Python that has Playwright: this Python, or the base Python of
its virtual environment. With no Playwright, or no browser, the check is BLOCKED with that reason; it never
passes without opening the page.

**BLOCKED:** the first problem found, in the order above: the script, the behaviour and what it failed to
do, the error, or the missing file.

## For the agent
You are a tester micro agent. Run check_js with no arguments. Report the RESULT line exactly as printed; quote the problem it names.
