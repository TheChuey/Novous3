# CSS design library

Legacy skill ID: `squad/web-css/css-design-library`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-web-css-css-design-library/scripts/css_build.py`.

Assets: `skills/assets/squad-web-css-css-design-library/assets/components/activity-list.css`, `skills/assets/squad-web-css-css-design-library/assets/components/article-grid.css`, `skills/assets/squad-web-css-css-design-library/assets/components/bar-list.css`, `skills/assets/squad-web-css-css-design-library/assets/components/cart-drawer.css`, `skills/assets/squad-web-css-css-design-library/assets/components/category-bar.css`, `skills/assets/squad-web-css-css-design-library/assets/components/chapter.css`, `skills/assets/squad-web-css-css-design-library/assets/components/content-section.css`, `skills/assets/squad-web-css-css-design-library/assets/components/cover.css`, `skills/assets/squad-web-css-css-design-library/assets/components/cta-band.css`, `skills/assets/squad-web-css-css-design-library/assets/components/data-table.css`, `skills/assets/squad-web-css-css-design-library/assets/components/faq.css`, `skills/assets/squad-web-css-css-design-library/assets/components/feature-grid.css`, `skills/assets/squad-web-css-css-design-library/assets/components/featured-story.css`, `skills/assets/squad-web-css-css-design-library/assets/components/form-panel.css`, `skills/assets/squad-web-css-css-design-library/assets/components/gallery.css`, `skills/assets/squad-web-css-css-design-library/assets/components/hero.css`, `skills/assets/squad-web-css-css-design-library/assets/components/masthead.css`, `skills/assets/squad-web-css-css-design-library/assets/components/page-title.css`, `skills/assets/squad-web-css-css-design-library/assets/components/pricing-table.css`, `skills/assets/squad-web-css-css-design-library/assets/components/product-grid.css`, `skills/assets/squad-web-css-css-design-library/assets/components/sidebar-nav.css`, `skills/assets/squad-web-css-css-design-library/assets/components/site-footer.css`, `skills/assets/squad-web-css-css-design-library/assets/components/site-header.css`, `skills/assets/squad-web-css-css-design-library/assets/components/stat-cards.css`, `skills/assets/squad-web-css-css-design-library/assets/components/tabs.css`, `skills/assets/squad-web-css-css-design-library/assets/components/testimonial-list.css`, `skills/assets/squad-web-css-css-design-library/assets/css-theme-examples/README.md`, `skills/assets/squad-web-css-css-design-library/assets/css-theme-examples/base.css`, `skills/assets/squad-web-css-css-design-library/assets/css-theme-examples/tokens.json`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/README.md`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/_frame.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/book.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/magazine.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/shop.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/sidebar.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/stacked.css`.

Execution: `copy`, timeout 60 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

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
