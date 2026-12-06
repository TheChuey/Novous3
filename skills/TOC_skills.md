---
skills:
- id: micro-agents/web-validation/css-validation
  title: CSS validation
  description: Checks the page's stylesheets against the design spec, statically and in a headless browser at phone, tablet
    and desktop widths.
  doc: skills/skills-micro-agents-web-validation-css-validation.md
  scripts:
  - skills/scripts_skills/micro-agents-web-validation-css-validation/scripts/_render.py
  - skills/scripts_skills/micro-agents-web-validation-css-validation/scripts/check.py
  assets: []
  allowed_scripts:
  - skills/scripts_skills/micro-agents-web-validation-css-validation/scripts/check.py
  roles: &id001
  - microagent
  works_in: copy
  timeout_s: 150
  execution_notes: External project required; may write staged output copied back to it.
- id: micro-agents/web-validation/design-classification
  title: Design classification validation
  description: Checks that the project's design is the page type the user chose - the recorded answer, project.json and the
    full design profile all agree, and the profile has everything that type needs.
  doc: skills/skills-micro-agents-web-validation-design-classification.md
  scripts:
  - skills/scripts_skills/micro-agents-web-validation-design-classification/scripts/check.py
  assets:
  - skills/assets/micro-agents-web-validation-design-classification/assets/criteria.json
  allowed_scripts:
  - skills/scripts_skills/micro-agents-web-validation-design-classification/scripts/check.py
  roles: *id001
  works_in: copy
  timeout_s: 30
  execution_notes: External project required; may write staged output copied back to it.
- id: micro-agents/web-validation/design-specification
  title: Design specification validation
  description: Checks the design spec before anything is built - every content block placed once in an allowed component and
    region, complete tokens with readable contrast, ordered breakpoints and every behaviour the components need - and notes
    when the content fits another page type better.
  doc: skills/skills-micro-agents-web-validation-design-specification.md
  scripts:
  - skills/scripts_skills/micro-agents-web-validation-design-specification/scripts/check.py
  assets:
  - skills/assets/micro-agents-web-validation-design-specification/assets/criteria.json
  allowed_scripts:
  - skills/scripts_skills/micro-agents-web-validation-design-specification/scripts/check.py
  roles: *id001
  works_in: copy
  timeout_s: 30
  execution_notes: External project required; may write staged output copied back to it.
- id: micro-agents/web-validation/html-validation
  title: HTML validation
  description: Checks the built page against web standards, accessibility rules, the design spec's file plan and the content
    - every text of the content must be on the page.
  doc: skills/skills-micro-agents-web-validation-html-validation.md
  scripts:
  - skills/scripts_skills/micro-agents-web-validation-html-validation/scripts/check.py
  assets: []
  allowed_scripts:
  - skills/scripts_skills/micro-agents-web-validation-html-validation/scripts/check.py
  roles: *id001
  works_in: copy
  timeout_s: 60
  execution_notes: External project required; may write staged output copied back to it.
- id: micro-agents/web-validation/javascript-validation
  title: JavaScript validation
  description: Checks the page's scripts - syntax with Node, then every behaviour the spec needs is worked by hand in a headless
    browser - and saves desktop and mobile previews.
  doc: skills/skills-micro-agents-web-validation-javascript-validation.md
  scripts:
  - skills/scripts_skills/micro-agents-web-validation-javascript-validation/scripts/_render.py
  - skills/scripts_skills/micro-agents-web-validation-javascript-validation/scripts/check.py
  assets:
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/accordion.js
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/cart.js
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/category-filter.js
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/form-validate.js
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/nav-toggle.js
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/story-nav.js
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/table-filter.js
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/table-sort.js
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/tabs.js
  - skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/theme-toggle.js
  allowed_scripts:
  - skills/scripts_skills/micro-agents-web-validation-javascript-validation/scripts/check.py
  roles: *id001
  works_in: copy
  timeout_s: 150
  execution_notes: External project required; may write staged output copied back to it.
- id: squad/apps/pywebview-webpage
  title: pywebview web page
  description: Builds a desktop window that shows a web page with the given text, from a tested pywebview example, and checks
    the page really shows it.
  doc: skills/skills-squad-apps-pywebview-webpage.md
  scripts:
  - skills/scripts_skills/squad-apps-pywebview-webpage/scripts/webpage.py
  assets:
  - skills/assets/squad-apps-pywebview-webpage/assets/.gitkeep
  - skills/assets/squad-apps-pywebview-webpage/assets/example/README.md
  - skills/assets/squad-apps-pywebview-webpage/assets/example/app.py
  - skills/assets/squad-apps-pywebview-webpage/assets/example/index.html
  allowed_scripts:
  - skills/scripts_skills/squad-apps-pywebview-webpage/scripts/webpage.py
  roles: &id002
  - squad
  - agent
  - subagent
  - microagent
  works_in: output-folder
  timeout_s: 120
  execution_notes: External project required; may write directly to it.
- id: squad/documents/markdown-report
  title: Report from assets
  description: Builds report.md from the run's Markdown assets and checks that its required sections are there.
  doc: skills/skills-squad-documents-markdown-report.md
  scripts:
  - skills/scripts_skills/squad-documents-markdown-report/scripts/report.py
  assets:
  - skills/assets/squad-documents-markdown-report/assets/.gitkeep
  allowed_scripts:
  - skills/scripts_skills/squad-documents-markdown-report/scripts/report.py
  roles: *id002
  works_in: copy
  timeout_s: 60
  execution_notes: External project required; may write staged output copied back to it.
- id: squad/project/filesystem-organization
  title: Filesystem organization
  description: Creates a webpage project's folders and project.json in the confirmed project folder, never touching files
    already there.
  doc: skills/skills-squad-project-filesystem-organization.md
  scripts:
  - skills/scripts_skills/squad-project-filesystem-organization/scripts/structure.py
  assets:
  - skills/assets/squad-project-filesystem-organization/assets/folder-plan.json
  allowed_scripts:
  - skills/scripts_skills/squad-project-filesystem-organization/scripts/structure.py
  roles: *id002
  works_in: output-folder
  timeout_s: 60
  execution_notes: External project required; may write directly to it.
- id: squad/project/project-setup
  title: Project setup
  description: Starts a project in the run's project folder, with project.json for its name and requirements.txt for the Python
    packages it needs.
  doc: skills/skills-squad-project-project-setup.md
  scripts:
  - skills/scripts_skills/squad-project-project-setup/scripts/project.py
  assets:
  - skills/assets/squad-project-project-setup/assets/.gitkeep
  allowed_scripts:
  - skills/scripts_skills/squad-project-project-setup/scripts/project.py
  roles: *id002
  works_in: output-folder
  timeout_s: 30
  execution_notes: External project required; may write directly to it.
- id: squad/python-env/python-venv
  title: Python virtual environment
  description: Creates the project's own Python virtual environment, .venv, inside the run's project folder.
  doc: skills/skills-squad-python-env-python-venv.md
  scripts:
  - skills/scripts_skills/squad-python-env-python-venv/scripts/venv.py
  assets:
  - skills/assets/squad-python-env-python-venv/assets/.gitkeep
  allowed_scripts:
  - skills/scripts_skills/squad-python-env-python-venv/scripts/venv.py
  roles: *id002
  works_in: output-folder
  timeout_s: 180
  execution_notes: External project required; may write directly to it.
- id: squad/python-env/pywebview-install
  title: pywebview-install
  description: Install pywebview cleanly in a Python environment and verify that the platform webview backend imports properly.
  doc: skills/skills-squad-python-env-pywebview-install.md
  scripts:
  - skills/scripts_skills/squad-python-env-pywebview-install/scripts/pywebview_check.py
  assets:
  - skills/assets/squad-python-env-pywebview-install/assets/.gitkeep
  allowed_scripts:
  - skills/scripts_skills/squad-python-env-pywebview-install/scripts/pywebview_check.py
  roles: *id002
  works_in: output-folder
  timeout_s: 120
  execution_notes: External project required; may write directly to it.
- id: squad/python-env/requirements
  title: Project requirements
  description: Installs and verifies whatever the project's requirements.txt lists, in the project's .venv, and adds checked
    packages to that list.
  doc: skills/skills-squad-python-env-requirements.md
  scripts:
  - skills/scripts_skills/squad-python-env-requirements/scripts/requirements.py
  assets:
  - skills/assets/squad-python-env-requirements/assets/.gitkeep
  allowed_scripts:
  - skills/scripts_skills/squad-python-env-requirements/scripts/requirements.py
  roles: *id002
  works_in: output-folder
  timeout_s: 420
  execution_notes: External project required; may write directly to it.
- id: squad/web-css/css-design-library
  title: CSS design library
  description: Writes the page's stylesheets from the design spec with a tested CSS library - tokens for light and dark themes,
    a responsive layout per layout pattern and styles per component.
  doc: skills/skills-squad-web-css-css-design-library.md
  scripts:
  - skills/scripts_skills/squad-web-css-css-design-library/scripts/css_build.py
  assets:
  - skills/assets/squad-web-css-css-design-library/assets/components/activity-list.css
  - skills/assets/squad-web-css-css-design-library/assets/components/article-grid.css
  - skills/assets/squad-web-css-css-design-library/assets/components/bar-list.css
  - skills/assets/squad-web-css-css-design-library/assets/components/cart-drawer.css
  - skills/assets/squad-web-css-css-design-library/assets/components/category-bar.css
  - skills/assets/squad-web-css-css-design-library/assets/components/chapter.css
  - skills/assets/squad-web-css-css-design-library/assets/components/content-section.css
  - skills/assets/squad-web-css-css-design-library/assets/components/cover.css
  - skills/assets/squad-web-css-css-design-library/assets/components/cta-band.css
  - skills/assets/squad-web-css-css-design-library/assets/components/data-table.css
  - skills/assets/squad-web-css-css-design-library/assets/components/faq.css
  - skills/assets/squad-web-css-css-design-library/assets/components/feature-grid.css
  - skills/assets/squad-web-css-css-design-library/assets/components/featured-story.css
  - skills/assets/squad-web-css-css-design-library/assets/components/form-panel.css
  - skills/assets/squad-web-css-css-design-library/assets/components/gallery.css
  - skills/assets/squad-web-css-css-design-library/assets/components/hero.css
  - skills/assets/squad-web-css-css-design-library/assets/components/masthead.css
  - skills/assets/squad-web-css-css-design-library/assets/components/page-title.css
  - skills/assets/squad-web-css-css-design-library/assets/components/pricing-table.css
  - skills/assets/squad-web-css-css-design-library/assets/components/product-grid.css
  - skills/assets/squad-web-css-css-design-library/assets/components/sidebar-nav.css
  - skills/assets/squad-web-css-css-design-library/assets/components/site-footer.css
  - skills/assets/squad-web-css-css-design-library/assets/components/site-header.css
  - skills/assets/squad-web-css-css-design-library/assets/components/stat-cards.css
  - skills/assets/squad-web-css-css-design-library/assets/components/tabs.css
  - skills/assets/squad-web-css-css-design-library/assets/components/testimonial-list.css
  - skills/assets/squad-web-css-css-design-library/assets/css-theme-examples/README.md
  - skills/assets/squad-web-css-css-design-library/assets/css-theme-examples/base.css
  - skills/assets/squad-web-css-css-design-library/assets/css-theme-examples/tokens.json
  - skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/README.md
  - skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/_frame.css
  - skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/book.css
  - skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/magazine.css
  - skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/shop.css
  - skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/sidebar.css
  - skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/stacked.css
  allowed_scripts:
  - skills/scripts_skills/squad-web-css-css-design-library/scripts/css_build.py
  roles: *id002
  works_in: copy
  timeout_s: 60
  execution_notes: External project required; may write staged output copied back to it.
- id: squad/web-design/design-profiles
  title: Design profiles
  description: Records the page type the user chose (dashboard, storybook, landing, admin, magazine or e-commerce) and expands
    its design profile into the project's full design.
  doc: skills/skills-squad-web-design-design-profiles.md
  scripts:
  - skills/scripts_skills/squad-web-design-design-profiles/scripts/profiles.py
  assets:
  - skills/assets/squad-web-design-design-profiles/assets/profiles/admin.json
  - skills/assets/squad-web-design-design-profiles/assets/profiles/dashboard.json
  - skills/assets/squad-web-design-design-profiles/assets/profiles/e-commerce.json
  - skills/assets/squad-web-design-design-profiles/assets/profiles/landing.json
  - skills/assets/squad-web-design-design-profiles/assets/profiles/magazine.json
  - skills/assets/squad-web-design-design-profiles/assets/profiles/storybook.json
  - skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/README.md
  - skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/fonts.json
  - skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/layouts.json
  - skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/palettes.json
  - skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/type-scales.json
  allowed_scripts:
  - skills/scripts_skills/squad-web-design-design-profiles/scripts/profiles.py
  roles: *id002
  works_in: copy
  timeout_s: 30
  execution_notes: External project required; may write staged output copied back to it.
- id: squad/web-design/ui-ux-design-patterns
  title: UI/UX design patterns
  description: Reads the page's content (HTML/CSS, Markdown, text, CSV, JSON, images) into one content model, then plans the
    page as a design specification.
  doc: skills/skills-squad-web-design-ui-ux-design-patterns.md
  scripts:
  - skills/scripts_skills/squad-web-design-ui-ux-design-patterns/scripts/_readers.py
  - skills/scripts_skills/squad-web-design-ui-ux-design-patterns/scripts/content.py
  - skills/scripts_skills/squad-web-design-ui-ux-design-patterns/scripts/layout.py
  assets:
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/css-architecture/files.json
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/html-architecture/outline.json
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/admin/1-team-admin.md
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/admin/2-members.csv
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/admin/3-invite.json
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/dashboard/1-overview.md
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/dashboard/2-monthly-sales.csv
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/dashboard/3-sales-by-region.csv
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/1-shop.md
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/2-products.json
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/3-about.md
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/breakfast-bowl.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/carafe.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/dinner-plate.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/dripper.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/espresso-cups.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/morning-mug.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/serving-bowl.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/side-plates.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/landing/1-landing.md
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/landing/2-contact.json
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/1-this-issue.md
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/2-more-stories.json
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/images/bicycle.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/images/coast.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/images/market.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/images/night-train.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/storybook/images/cover-fox.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/storybook/images/dark-wood.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/storybook/images/home.svg
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/storybook/story.md
  - skills/assets/squad-web-design-ui-ux-design-patterns/assets/ui-ux-design-patterns/components.json
  allowed_scripts:
  - skills/scripts_skills/squad-web-design-ui-ux-design-patterns/scripts/content.py
  - skills/scripts_skills/squad-web-design-ui-ux-design-patterns/scripts/layout.py
  roles: *id002
  works_in: copy
  timeout_s: 60
  execution_notes: External project required; may write staged output copied back to it.
- id: squad/web-html/html-components
  title: HTML components
  description: Builds the page's HTML from the design spec and the content, with a tested library of semantic page shells
    and components; every text is escaped.
  doc: skills/skills-squad-web-html-html-components.md
  scripts:
  - skills/scripts_skills/squad-web-html-html-components/scripts/_mustache.py
  - skills/scripts_skills/squad-web-html-html-components/scripts/html_build.py
  assets:
  - skills/assets/squad-web-html-html-components/assets/components/_extras.html
  - skills/assets/squad-web-html-html-components/assets/components/_items.html
  - skills/assets/squad-web-html-html-components/assets/components/_open.html
  - skills/assets/squad-web-html-html-components/assets/components/_paragraphs.html
  - skills/assets/squad-web-html-html-components/assets/components/_picture.html
  - skills/assets/squad-web-html-html-components/assets/components/activity-list.html
  - skills/assets/squad-web-html-html-components/assets/components/article-grid.html
  - skills/assets/squad-web-html-html-components/assets/components/bar-list.html
  - skills/assets/squad-web-html-html-components/assets/components/cart-drawer.html
  - skills/assets/squad-web-html-html-components/assets/components/category-bar.html
  - skills/assets/squad-web-html-html-components/assets/components/chapter.html
  - skills/assets/squad-web-html-html-components/assets/components/content-section.html
  - skills/assets/squad-web-html-html-components/assets/components/cover.html
  - skills/assets/squad-web-html-html-components/assets/components/cta-band.html
  - skills/assets/squad-web-html-html-components/assets/components/data-table.html
  - skills/assets/squad-web-html-html-components/assets/components/faq.html
  - skills/assets/squad-web-html-html-components/assets/components/feature-grid.html
  - skills/assets/squad-web-html-html-components/assets/components/featured-story.html
  - skills/assets/squad-web-html-html-components/assets/components/form-panel.html
  - skills/assets/squad-web-html-html-components/assets/components/gallery.html
  - skills/assets/squad-web-html-html-components/assets/components/hero.html
  - skills/assets/squad-web-html-html-components/assets/components/masthead.html
  - skills/assets/squad-web-html-html-components/assets/components/page-title.html
  - skills/assets/squad-web-html-html-components/assets/components/pricing-table.html
  - skills/assets/squad-web-html-html-components/assets/components/product-grid.html
  - skills/assets/squad-web-html-html-components/assets/components/sidebar-nav.html
  - skills/assets/squad-web-html-html-components/assets/components/site-footer.html
  - skills/assets/squad-web-html-html-components/assets/components/site-header.html
  - skills/assets/squad-web-html-html-components/assets/components/stat-cards.html
  - skills/assets/squad-web-html-html-components/assets/components/tabs.html
  - skills/assets/squad-web-html-html-components/assets/components/testimonial-list.html
  - skills/assets/squad-web-html-html-components/assets/semantic-html/README.md
  - skills/assets/squad-web-html-html-components/assets/semantic-html/_head.html
  - skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/book.html
  - skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/magazine.html
  - skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/shop.html
  - skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/sidebar.html
  - skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/stacked.html
  allowed_scripts:
  - skills/scripts_skills/squad-web-html-html-components/scripts/html_build.py
  roles: *id002
  works_in: copy
  timeout_s: 60
  execution_notes: External project required; may write staged output copied back to it.
- id: squad/web-js/javascript-development
  title: JavaScript development
  description: Writes the page's scripts from the design spec with a tested library - DOM helpers that start each behaviour,
    and only the behaviours the page needs.
  doc: skills/skills-squad-web-js-javascript-development.md
  scripts:
  - skills/scripts_skills/squad-web-js-javascript-development/scripts/js_build.py
  assets:
  - skills/assets/squad-web-js-javascript-development/assets/dom-manipulation/README.md
  - skills/assets/squad-web-js-javascript-development/assets/dom-manipulation/core.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/README.md
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/accordion.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/behaviours.json
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/cart.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/category-filter.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/form-validate.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/nav-toggle.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/story-nav.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/table-filter.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/table-sort.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/tabs.js
  - skills/assets/squad-web-js-javascript-development/assets/event-handling/theme-toggle.js
  allowed_scripts:
  - skills/scripts_skills/squad-web-js-javascript-development/scripts/js_build.py
  roles: *id002
  works_in: copy
  timeout_s: 60
  execution_notes: External project required; may write staged output copied back to it.
- id: subagents/code-checks/python-project
  title: Python project checks
  description: Compiles every Python file in the output folder and runs the project's unit tests.
  doc: skills/skills-subagents-code-checks-python-project.md
  scripts:
  - skills/scripts_skills/subagents-code-checks-python-project/scripts/python_checks.py
  assets:
  - skills/assets/subagents-code-checks-python-project/assets/.gitkeep
  allowed_scripts:
  - skills/scripts_skills/subagents-code-checks-python-project/scripts/python_checks.py
  roles: &id003
  - squad
  - subagent
  works_in: copy
  timeout_s: 90
  execution_notes: External project required; may write staged output copied back to it.
- id: subagents/files/project-assets
  title: Files and assets
  description: Lists the run's assets, copies assets or template files into the output folder, and checks required files.
  doc: skills/skills-subagents-files-project-assets.md
  scripts:
  - skills/scripts_skills/subagents-files-project-assets/scripts/assets.py
  assets:
  - skills/assets/subagents-files-project-assets/assets/python-starter/greet.py
  - skills/assets/subagents-files-project-assets/assets/python-starter/tests/test_greet.py
  - skills/assets/subagents-files-project-assets/assets/readme/README.md
  allowed_scripts:
  - skills/scripts_skills/subagents-files-project-assets/scripts/assets.py
  roles: *id003
  works_in: copy
  timeout_s: 60
  execution_notes: External project required; may write staged output copied back to it.
---

# Flat skills index

Opt-in copies of the legacy skills. Run `python scripts/migrate_flat_skills.py` after changing legacy definitions or assets; this refreshes the copies and index.

[Example template](skills-example.md) (not a runnable skill).

| Skill ID / title | Description | Skill doc | Scripts and data | Assets | Allowed roles | Execution |
| --- | --- | --- | --- | --- | --- | --- |
| `micro-agents/web-validation/css-validation` / CSS validation | Checks the page's stylesheets against the design spec, statically and in a headless browser at phone, tablet and desktop widths. | [CSS validation](skills-micro-agents-web-validation-css-validation.md) | `skills/scripts_skills/micro-agents-web-validation-css-validation/scripts/_render.py`, `skills/scripts_skills/micro-agents-web-validation-css-validation/scripts/check.py` | none | microagent | copy; 150s; External project required; may write staged output copied back to it. |
| `micro-agents/web-validation/design-classification` / Design classification validation | Checks that the project's design is the page type the user chose - the recorded answer, project.json and the full design profile all agree, and the profile has everything that type needs. | [Design classification validation](skills-micro-agents-web-validation-design-classification.md) | `skills/scripts_skills/micro-agents-web-validation-design-classification/scripts/check.py` | `skills/assets/micro-agents-web-validation-design-classification/assets/criteria.json` | microagent | copy; 30s; External project required; may write staged output copied back to it. |
| `micro-agents/web-validation/design-specification` / Design specification validation | Checks the design spec before anything is built - every content block placed once in an allowed component and region, complete tokens with readable contrast, ordered breakpoints and every behaviour the components need - and notes when the content fits another page type better. | [Design specification validation](skills-micro-agents-web-validation-design-specification.md) | `skills/scripts_skills/micro-agents-web-validation-design-specification/scripts/check.py` | `skills/assets/micro-agents-web-validation-design-specification/assets/criteria.json` | microagent | copy; 30s; External project required; may write staged output copied back to it. |
| `micro-agents/web-validation/html-validation` / HTML validation | Checks the built page against web standards, accessibility rules, the design spec's file plan and the content - every text of the content must be on the page. | [HTML validation](skills-micro-agents-web-validation-html-validation.md) | `skills/scripts_skills/micro-agents-web-validation-html-validation/scripts/check.py` | none | microagent | copy; 60s; External project required; may write staged output copied back to it. |
| `micro-agents/web-validation/javascript-validation` / JavaScript validation | Checks the page's scripts - syntax with Node, then every behaviour the spec needs is worked by hand in a headless browser - and saves desktop and mobile previews. | [JavaScript validation](skills-micro-agents-web-validation-javascript-validation.md) | `skills/scripts_skills/micro-agents-web-validation-javascript-validation/scripts/_render.py`, `skills/scripts_skills/micro-agents-web-validation-javascript-validation/scripts/check.py` | `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/accordion.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/cart.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/category-filter.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/form-validate.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/nav-toggle.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/story-nav.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/table-filter.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/table-sort.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/tabs.js`, `skills/assets/micro-agents-web-validation-javascript-validation/assets/criteria/theme-toggle.js` | microagent | copy; 150s; External project required; may write staged output copied back to it. |
| `squad/apps/pywebview-webpage` / pywebview web page | Builds a desktop window that shows a web page with the given text, from a tested pywebview example, and checks the page really shows it. | [pywebview web page](skills-squad-apps-pywebview-webpage.md) | `skills/scripts_skills/squad-apps-pywebview-webpage/scripts/webpage.py` | `skills/assets/squad-apps-pywebview-webpage/assets/.gitkeep`, `skills/assets/squad-apps-pywebview-webpage/assets/example/README.md`, `skills/assets/squad-apps-pywebview-webpage/assets/example/app.py`, `skills/assets/squad-apps-pywebview-webpage/assets/example/index.html` | squad, agent, subagent, microagent | output-folder; 120s; External project required; may write directly to it. |
| `squad/documents/markdown-report` / Report from assets | Builds report.md from the run's Markdown assets and checks that its required sections are there. | [Report from assets](skills-squad-documents-markdown-report.md) | `skills/scripts_skills/squad-documents-markdown-report/scripts/report.py` | `skills/assets/squad-documents-markdown-report/assets/.gitkeep` | squad, agent, subagent, microagent | copy; 60s; External project required; may write staged output copied back to it. |
| `squad/project/filesystem-organization` / Filesystem organization | Creates a webpage project's folders and project.json in the confirmed project folder, never touching files already there. | [Filesystem organization](skills-squad-project-filesystem-organization.md) | `skills/scripts_skills/squad-project-filesystem-organization/scripts/structure.py` | `skills/assets/squad-project-filesystem-organization/assets/folder-plan.json` | squad, agent, subagent, microagent | output-folder; 60s; External project required; may write directly to it. |
| `squad/project/project-setup` / Project setup | Starts a project in the run's project folder, with project.json for its name and requirements.txt for the Python packages it needs. | [Project setup](skills-squad-project-project-setup.md) | `skills/scripts_skills/squad-project-project-setup/scripts/project.py` | `skills/assets/squad-project-project-setup/assets/.gitkeep` | squad, agent, subagent, microagent | output-folder; 30s; External project required; may write directly to it. |
| `squad/python-env/python-venv` / Python virtual environment | Creates the project's own Python virtual environment, .venv, inside the run's project folder. | [Python virtual environment](skills-squad-python-env-python-venv.md) | `skills/scripts_skills/squad-python-env-python-venv/scripts/venv.py` | `skills/assets/squad-python-env-python-venv/assets/.gitkeep` | squad, agent, subagent, microagent | output-folder; 180s; External project required; may write directly to it. |
| `squad/python-env/pywebview-install` / pywebview-install | Install pywebview cleanly in a Python environment and verify that the platform webview backend imports properly. | [pywebview-install](skills-squad-python-env-pywebview-install.md) | `skills/scripts_skills/squad-python-env-pywebview-install/scripts/pywebview_check.py` | `skills/assets/squad-python-env-pywebview-install/assets/.gitkeep` | squad, agent, subagent, microagent | output-folder; 120s; External project required; may write directly to it. |
| `squad/python-env/requirements` / Project requirements | Installs and verifies whatever the project's requirements.txt lists, in the project's .venv, and adds checked packages to that list. | [Project requirements](skills-squad-python-env-requirements.md) | `skills/scripts_skills/squad-python-env-requirements/scripts/requirements.py` | `skills/assets/squad-python-env-requirements/assets/.gitkeep` | squad, agent, subagent, microagent | output-folder; 420s; External project required; may write directly to it. |
| `squad/web-css/css-design-library` / CSS design library | Writes the page's stylesheets from the design spec with a tested CSS library - tokens for light and dark themes, a responsive layout per layout pattern and styles per component. | [CSS design library](skills-squad-web-css-css-design-library.md) | `skills/scripts_skills/squad-web-css-css-design-library/scripts/css_build.py` | `skills/assets/squad-web-css-css-design-library/assets/components/activity-list.css`, `skills/assets/squad-web-css-css-design-library/assets/components/article-grid.css`, `skills/assets/squad-web-css-css-design-library/assets/components/bar-list.css`, `skills/assets/squad-web-css-css-design-library/assets/components/cart-drawer.css`, `skills/assets/squad-web-css-css-design-library/assets/components/category-bar.css`, `skills/assets/squad-web-css-css-design-library/assets/components/chapter.css`, `skills/assets/squad-web-css-css-design-library/assets/components/content-section.css`, `skills/assets/squad-web-css-css-design-library/assets/components/cover.css`, `skills/assets/squad-web-css-css-design-library/assets/components/cta-band.css`, `skills/assets/squad-web-css-css-design-library/assets/components/data-table.css`, `skills/assets/squad-web-css-css-design-library/assets/components/faq.css`, `skills/assets/squad-web-css-css-design-library/assets/components/feature-grid.css`, `skills/assets/squad-web-css-css-design-library/assets/components/featured-story.css`, `skills/assets/squad-web-css-css-design-library/assets/components/form-panel.css`, `skills/assets/squad-web-css-css-design-library/assets/components/gallery.css`, `skills/assets/squad-web-css-css-design-library/assets/components/hero.css`, `skills/assets/squad-web-css-css-design-library/assets/components/masthead.css`, `skills/assets/squad-web-css-css-design-library/assets/components/page-title.css`, `skills/assets/squad-web-css-css-design-library/assets/components/pricing-table.css`, `skills/assets/squad-web-css-css-design-library/assets/components/product-grid.css`, `skills/assets/squad-web-css-css-design-library/assets/components/sidebar-nav.css`, `skills/assets/squad-web-css-css-design-library/assets/components/site-footer.css`, `skills/assets/squad-web-css-css-design-library/assets/components/site-header.css`, `skills/assets/squad-web-css-css-design-library/assets/components/stat-cards.css`, `skills/assets/squad-web-css-css-design-library/assets/components/tabs.css`, `skills/assets/squad-web-css-css-design-library/assets/components/testimonial-list.css`, `skills/assets/squad-web-css-css-design-library/assets/css-theme-examples/README.md`, `skills/assets/squad-web-css-css-design-library/assets/css-theme-examples/base.css`, `skills/assets/squad-web-css-css-design-library/assets/css-theme-examples/tokens.json`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/README.md`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/_frame.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/book.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/magazine.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/shop.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/sidebar.css`, `skills/assets/squad-web-css-css-design-library/assets/responsive-layouts/stacked.css` | squad, agent, subagent, microagent | copy; 60s; External project required; may write staged output copied back to it. |
| `squad/web-design/design-profiles` / Design profiles | Records the page type the user chose (dashboard, storybook, landing, admin, magazine or e-commerce) and expands its design profile into the project's full design. | [Design profiles](skills-squad-web-design-design-profiles.md) | `skills/scripts_skills/squad-web-design-design-profiles/scripts/profiles.py` | `skills/assets/squad-web-design-design-profiles/assets/profiles/admin.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/dashboard.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/e-commerce.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/landing.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/magazine.json`, `skills/assets/squad-web-design-design-profiles/assets/profiles/storybook.json`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/README.md`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/fonts.json`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/layouts.json`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/palettes.json`, `skills/assets/squad-web-design-design-profiles/assets/web-design-patterns/type-scales.json` | squad, agent, subagent, microagent | copy; 30s; External project required; may write staged output copied back to it. |
| `squad/web-design/ui-ux-design-patterns` / UI/UX design patterns | Reads the page's content (HTML/CSS, Markdown, text, CSV, JSON, images) into one content model, then plans the page as a design specification. | [UI/UX design patterns](skills-squad-web-design-ui-ux-design-patterns.md) | `skills/scripts_skills/squad-web-design-ui-ux-design-patterns/scripts/_readers.py`, `skills/scripts_skills/squad-web-design-ui-ux-design-patterns/scripts/content.py`, `skills/scripts_skills/squad-web-design-ui-ux-design-patterns/scripts/layout.py` | `skills/assets/squad-web-design-ui-ux-design-patterns/assets/css-architecture/files.json`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/html-architecture/outline.json`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/admin/1-team-admin.md`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/admin/2-members.csv`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/admin/3-invite.json`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/dashboard/1-overview.md`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/dashboard/2-monthly-sales.csv`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/dashboard/3-sales-by-region.csv`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/1-shop.md`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/2-products.json`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/3-about.md`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/breakfast-bowl.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/carafe.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/dinner-plate.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/dripper.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/espresso-cups.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/morning-mug.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/serving-bowl.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/e-commerce/images/side-plates.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/landing/1-landing.md`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/landing/2-contact.json`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/1-this-issue.md`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/2-more-stories.json`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/images/bicycle.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/images/coast.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/images/market.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/magazine/images/night-train.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/storybook/images/cover-fox.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/storybook/images/dark-wood.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/storybook/images/home.svg`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/starter-content/storybook/story.md`, `skills/assets/squad-web-design-ui-ux-design-patterns/assets/ui-ux-design-patterns/components.json` | squad, agent, subagent, microagent | copy; 60s; External project required; may write staged output copied back to it. |
| `squad/web-html/html-components` / HTML components | Builds the page's HTML from the design spec and the content, with a tested library of semantic page shells and components; every text is escaped. | [HTML components](skills-squad-web-html-html-components.md) | `skills/scripts_skills/squad-web-html-html-components/scripts/_mustache.py`, `skills/scripts_skills/squad-web-html-html-components/scripts/html_build.py` | `skills/assets/squad-web-html-html-components/assets/components/_extras.html`, `skills/assets/squad-web-html-html-components/assets/components/_items.html`, `skills/assets/squad-web-html-html-components/assets/components/_open.html`, `skills/assets/squad-web-html-html-components/assets/components/_paragraphs.html`, `skills/assets/squad-web-html-html-components/assets/components/_picture.html`, `skills/assets/squad-web-html-html-components/assets/components/activity-list.html`, `skills/assets/squad-web-html-html-components/assets/components/article-grid.html`, `skills/assets/squad-web-html-html-components/assets/components/bar-list.html`, `skills/assets/squad-web-html-html-components/assets/components/cart-drawer.html`, `skills/assets/squad-web-html-html-components/assets/components/category-bar.html`, `skills/assets/squad-web-html-html-components/assets/components/chapter.html`, `skills/assets/squad-web-html-html-components/assets/components/content-section.html`, `skills/assets/squad-web-html-html-components/assets/components/cover.html`, `skills/assets/squad-web-html-html-components/assets/components/cta-band.html`, `skills/assets/squad-web-html-html-components/assets/components/data-table.html`, `skills/assets/squad-web-html-html-components/assets/components/faq.html`, `skills/assets/squad-web-html-html-components/assets/components/feature-grid.html`, `skills/assets/squad-web-html-html-components/assets/components/featured-story.html`, `skills/assets/squad-web-html-html-components/assets/components/form-panel.html`, `skills/assets/squad-web-html-html-components/assets/components/gallery.html`, `skills/assets/squad-web-html-html-components/assets/components/hero.html`, `skills/assets/squad-web-html-html-components/assets/components/masthead.html`, `skills/assets/squad-web-html-html-components/assets/components/page-title.html`, `skills/assets/squad-web-html-html-components/assets/components/pricing-table.html`, `skills/assets/squad-web-html-html-components/assets/components/product-grid.html`, `skills/assets/squad-web-html-html-components/assets/components/sidebar-nav.html`, `skills/assets/squad-web-html-html-components/assets/components/site-footer.html`, `skills/assets/squad-web-html-html-components/assets/components/site-header.html`, `skills/assets/squad-web-html-html-components/assets/components/stat-cards.html`, `skills/assets/squad-web-html-html-components/assets/components/tabs.html`, `skills/assets/squad-web-html-html-components/assets/components/testimonial-list.html`, `skills/assets/squad-web-html-html-components/assets/semantic-html/README.md`, `skills/assets/squad-web-html-html-components/assets/semantic-html/_head.html`, `skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/book.html`, `skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/magazine.html`, `skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/shop.html`, `skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/sidebar.html`, `skills/assets/squad-web-html-html-components/assets/semantic-html/layouts/stacked.html` | squad, agent, subagent, microagent | copy; 60s; External project required; may write staged output copied back to it. |
| `squad/web-js/javascript-development` / JavaScript development | Writes the page's scripts from the design spec with a tested library - DOM helpers that start each behaviour, and only the behaviours the page needs. | [JavaScript development](skills-squad-web-js-javascript-development.md) | `skills/scripts_skills/squad-web-js-javascript-development/scripts/js_build.py` | `skills/assets/squad-web-js-javascript-development/assets/dom-manipulation/README.md`, `skills/assets/squad-web-js-javascript-development/assets/dom-manipulation/core.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/README.md`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/accordion.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/behaviours.json`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/cart.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/category-filter.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/form-validate.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/nav-toggle.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/story-nav.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/table-filter.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/table-sort.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/tabs.js`, `skills/assets/squad-web-js-javascript-development/assets/event-handling/theme-toggle.js` | squad, agent, subagent, microagent | copy; 60s; External project required; may write staged output copied back to it. |
| `subagents/code-checks/python-project` / Python project checks | Compiles every Python file in the output folder and runs the project's unit tests. | [Python project checks](skills-subagents-code-checks-python-project.md) | `skills/scripts_skills/subagents-code-checks-python-project/scripts/python_checks.py` | `skills/assets/subagents-code-checks-python-project/assets/.gitkeep` | squad, subagent | copy; 90s; External project required; may write staged output copied back to it. |
| `subagents/files/project-assets` / Files and assets | Lists the run's assets, copies assets or template files into the output folder, and checks required files. | [Files and assets](skills-subagents-files-project-assets.md) | `skills/scripts_skills/subagents-files-project-assets/scripts/assets.py` | `skills/assets/subagents-files-project-assets/assets/python-starter/greet.py`, `skills/assets/subagents-files-project-assets/assets/python-starter/tests/test_greet.py`, `skills/assets/subagents-files-project-assets/assets/readme/README.md` | squad, subagent | copy; 60s; External project required; may write staged output copied back to it. |
