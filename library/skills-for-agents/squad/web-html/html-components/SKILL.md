---
name: HTML components
description: Builds the page's HTML from the design spec and the content, with a tested library of semantic page shells and components; every text is escaped.
scripts: [scripts/html_build.py]
timeout_s: 60
---
# HTML components

## How it works
- `build_structure()` writes `design/structure.html`, the page shell of the spec's layout from
  `assets/semantic-html/layouts/<layout>.html`. It holds:
  - the doctype, `lang`, charset, viewport, title and description;
  - a skip link and the landmarks (`header`, `main`, `footer`, a sidebar `aside` and a drawer region where the
    layout has them);
  - the planned stylesheet and script links;
  - a marker `<!-- region:NAME -->` for each region.
- `build_components()` renders each placement of the spec from `assets/components/<component>.html` with its
  content, puts each region's components at its marker, and writes `site/index.html`.
  - It copies the pictures the page shows from the project's `content/` snapshot to `site/images/`.
  - It leaves the structure file as it is, so a person may edit `design/structure.html` between the two
    commands. The markers must stay.

**Templates** use a small Mustache subset (`scripts/_mustache.py`) with no raw output: every value is
HTML-escaped. The page reads fully without scripts. Controls that need a script stay `hidden` until
`js/behaviours.js` shows them, and the scripts find them by `data-np-*` hooks.

**Both commands:**
- leave a file with the same content unchanged;
- refuse to replace a file that holds other content, unless `overwrite` is "yes".

**BLOCKED:**
- no spec or content model yet, or the two are for different page types;
- a layout or component the library does not have;
- a structure file without a region's marker;
- a picture missing from `content/`.

## For the agent
Run build_structure with no arguments. Report the RESULT line exactly as printed. If it is BLOCKED, reply
BLOCKED with that line. Your micro agent runs build_components; do not run it yourself.
