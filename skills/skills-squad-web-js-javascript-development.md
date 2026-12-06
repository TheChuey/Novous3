# JavaScript development

Legacy skill ID: `squad/web-js/javascript-development`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-web-js-javascript-development/scripts/js_build.py`.

Assets: `skills/assets/squad-web-js-javascript-development/assets/dom-manipulation/README.md`, `skills/assets/squad-web-js-javascript-development/assets/dom-manipulation/core.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/README.md`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/accordion.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/behaviours.json`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/cart.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/category-filter.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/form-validate.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/nav-toggle.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/story-nav.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/table-filter.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/table-sort.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/tabs.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/theme-toggle.js`.

Execution: `copy`, timeout 60 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: JavaScript development
description: Writes the page's scripts from the design spec with a tested library - DOM helpers that start each behaviour, and only the behaviours the page needs.
scripts: [scripts/js_build.py]
timeout_s: 60
---
# JavaScript development

## How it works
- `build_core_js()` writes `site/js/main.js` from `assets/dom-manipulation/core.js`.
  - It holds the DOM helpers (`window.NovousPage`) and the list of behaviours the spec needs.
  - It starts them when the page has loaded, and records the started ones in `data-np-started` on `<html>`.
- `build_behaviours()` writes `site/js/behaviours.js` with `assets/event-handling/<behaviour>.js` for each
  behaviour the spec needs, and nothing else.
  - It also writes `design/behaviours.json`, which says what each behaviour does and the hooks it uses.

**The behaviours:** theme-toggle, nav-toggle, table-sort, table-filter, tabs, accordion, form-validate,
story-nav, cart and category-filter. Each is progressive: the page reads fully without scripts, and text from
the page is only ever set with `textContent`.

**Both commands:**
- leave a file with the same content unchanged;
- refuse to replace a script that holds other content, unless `overwrite` is "yes".

**BLOCKED:**
- no spec yet, or a file plan that names other scripts;
- a behaviour the library does not have.

## For the agent
Run build_core_js with no arguments. Report the RESULT line exactly as printed. If it is BLOCKED, reply
BLOCKED with that line. Your micro agent runs build_behaviours; do not run it yourself.
