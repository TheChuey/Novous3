# Design specification: Fieldnote

- **Page type:** Landing page (`landing`)
- **Layout:** stacked: a header, full-width sections one under another, and a footer
- **Content:** the starter content (sample text to replace)

## Regions and components

### header
- `site-header` shows page chrome: the brand, the main links and the theme switch; on small screens the links fold into a menu button.

### main
- `hero` shows the title and intro: a bold opening: the title, the subtitle, the call to action and the hero image.
- `feature-grid` shows block b1, section 'Why teams choose Fieldnote': a grid of cards, one per item of a section.
- `testimonial-list` shows block b2, section 'What people say': a section's quotes as testimonial cards.
- `pricing-table` shows block b3, records 'Pricing': plans side by side, each with its price and what it includes.
- `faq` shows block b4, section 'Questions': questions that open to show their answers.
- `cta-band` shows block b5, section 'Ready for a calmer week?': a full-width band with a heading, a sentence and the call-to-action button.
- `form-panel` shows block b6, form 'Talk to us': a form whose fields are checked before it is sent.

### footer
- `site-footer` shows page chrome: the brand, the links and the footer text.

## Colours

| Token | Light | Dark |
| --- | --- | --- |
| bg | `#ffffff` | `#0b1020` |
| surface | `#f5f7fc` | `#121a30` |
| surface-2 | `#e9effb` | `#1a2442` |
| text | `#111827` | `#f1f5f9` |
| muted | `#4b5563` | `#a9b4c8` |
| border | `#e3e7ef` | `#26304d` |
| primary | `#1d4ed8` | `#93c5fd` |
| primary-contrast | `#ffffff` | `#0b1020` |
| accent | `#b45309` | `#fbbf24` |
| accent-contrast | `#ffffff` | `#1a1206` |
| success | `#15803d` | `#4ade80` |
| danger | `#b91c1c` | `#f87171` |

## Type

- Body: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif
- Headings: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif
- Base size 17 px, scale ratio 1.28, line height 1.6

## Breakpoints

md 720 px, lg 1080 px

## Behaviours

- `theme-toggle`
- `nav-toggle`
- `accordion`
- `form-validate`

## Files

- `site/index.html`
- `site/css/base.css`
- `site/css/layout.css`
- `site/css/components.css`
- `site/js/main.js`
- `site/js/behaviours.js`

## Notes

- the page shows the starter content: replace it by running the squad with your own content folder
