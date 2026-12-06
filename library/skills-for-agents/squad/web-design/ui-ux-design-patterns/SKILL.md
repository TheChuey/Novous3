---
name: UI/UX design patterns
description: Reads the page's content (HTML/CSS, Markdown, text, CSV, JSON, images) into one content model, then plans the page as a design specification.
scripts: [scripts/content.py, scripts/layout.py]
timeout_s: 60
---
# UI/UX design patterns

## How it works
The content folder is the one the user chose with `choose_assets_folder`. It is only read: a snapshot copy goes
to the project's `content/` folder.

- `analyze_content()` reads the content into `design/content.json`, one standard model:
  - **the title and intro:** the title, subtitle, call to action and hero image;
  - **the blocks, in reading order:** sections (heading, paragraphs, list, sub-sections as items, quotes,
    pictures, link), tables, records (products with prices, or articles), stats, forms and galleries.
  - **What it reads** (files are read in natural name order, so `1-intro.md` comes before `2-data.csv`):
    - one HTML page (`index.html`, or the only one), with the colours and fonts of its CSS;
    - Markdown (headings, paragraphs, lists, links, pictures, quotes, pipe tables);
    - plain text (short lines become headings);
    - CSV and JSON: tables, products (a name and a price), articles (a title and a text), stats, forms,
      testimonials and questions. A JSON `content` string is read as plain text; when it matches a plain-text
      file, the text is included only once and the match is reported;
    - pictures: those the content refers to, then those named like a product, then the hero image, then a
      gallery.
  - A section of priced items becomes products, and a list of "Label: number" lines becomes stats.
  - **Safety:** scripts, styles, inline handlers and `javascript:` links are dropped; every text is kept as plain
    text, and the page builder escapes it.
  - **With no content folder**, it reads the chosen page type's starter content from
    `assets/starter-content/<type>/`, and its RESULT line says so.
  - **BLOCKED:** no page type chosen yet, a content folder with nothing readable, more than 300 files, or files
    of an earlier run with other content (unless `overwrite` is "yes").
- `plan_layout()` writes the design specification: `design/spec.json` for the builders and `design/spec.md` for
  people.
  - Each content block is placed in exactly one component by the profile's rules, in the profile's layout;
    derived components (bars and stat cards from a numeric table, a category bar and the cart for products)
    are added next to their block.
  - It settles the colours (the user's own main colour when it reaches 4.5:1, with a note either way), the fonts,
    the type scale, the breakpoints, the navigation links and every behaviour the page needs.
  - The component catalogue is `assets/ui-ux-design-patterns/components.json`; the page outline is
    `assets/html-architecture/outline.json`; the file plan and token names are
    `assets/css-architecture/files.json`.
  - **BLOCKED:** no profile or content model yet, a block no rule can place, or a component that cannot show
    that kind of block.

## For the agent
After choose_assets_folder, run analyze_content with no arguments. Report the RESULT line exactly as printed. If
it is BLOCKED, reply BLOCKED with that line. Your micro agent runs plan_layout; do not run it yourself.
