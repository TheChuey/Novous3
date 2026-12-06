# HTML validation

Legacy skill ID: `micro-agents/web-validation/html-validation`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/micro-agents-web-validation-html-validation/scripts/check.py`.

Assets: none.

Execution: `copy`, timeout 60 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: HTML validation
description: Checks the built page against web standards, accessibility rules, the design spec's file plan and the content - every text of the content must be on the page.
scripts: [scripts/check.py]
timeout_s: 60
---
# HTML validation

## How it works
`check_html()` reads `site/index.html`, `design/spec.json` and `design/content.json`, with Python's own
HTML parser. It changes no file. It checks, in this order:

- **Well formed:** every element that is opened is closed, in order.
- **The document:** a doctype; `<html lang>` with the spec's language; `<meta charset="utf-8">`; a
  viewport `<meta>` with `width=device-width`; a `<title>`.
- **Outline:** exactly one `<h1>`; no heading level is skipped; one `<main>`, a `<header>` and a `<footer>`.
- **Accessibility:** every picture has `alt`; every form field has a label (`<label for>`, a wrapping
  `<label>`, or `aria-label`); every id is unique; every id the page points to (`#` links, `for`,
  `aria-controls`, `aria-labelledby`, `aria-describedby`) exists.
- **Files:** every local picture is in `site/`; the stylesheets and scripts are exactly the spec's file plan,
  in order, the scripts deferred. The CSS and JS files themselves come from later steps, so this check does
  not look for them: check_css and check_js load them in a browser.
- **Leftovers and safety:** no `<!-- region:… -->` marker or `{{slot}}`; no inline event handler, inline
  script or `javascript:` link.
- **Content:** every heading, paragraph, list item, table cell, figure, record and form label of
  `content.json` is on the page, and every picture with its alt text.

**BLOCKED:** the first problem found, with the line, element, id, file or text.

## For the agent
You are a tester micro agent. Run check_html with no arguments. Report the RESULT line exactly as printed;
quote the problem it names.
