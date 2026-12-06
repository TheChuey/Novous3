# Design specification: Team Admin

- **Page type:** Admin panel (`admin`)
- **Layout:** sidebar: a header across the top, a sidebar of links beside the main area, and a footer
- **Content:** the starter content (sample text to replace)

## Regions and components

### header
- `site-header` shows page chrome: the brand, the main links and the theme switch; on small screens the links fold into a menu button.

### sidebar
- `sidebar-nav` shows page chrome: the page's links in a sidebar; on small screens it slides in from the menu button.

### main
- `page-title` shows the title and intro: the page heading with its subtitle and call to action.
- `tabs` shows block b1, section 'Settings': a section's items as tabs, one panel shown at a time.
- `activity-list` shows block b2, section 'Recent changes': a section's list shown as a timeline of recent events.
- `data-table` shows block b3, table 'Members': a table whose columns sort on click; with the filter option, a search box filters its rows.
- `form-panel` shows block b4, form 'Invite a teammate': a form whose fields are checked before it is sent.

### footer
- `site-footer` shows page chrome: the brand, the links and the footer text.

## Colours

| Token | Light | Dark |
| --- | --- | --- |
| bg | `#f4f6f7` | `#101315` |
| surface | `#ffffff` | `#181d20` |
| surface-2 | `#eceff1` | `#20272b` |
| text | `#1f2428` | `#e8ecee` |
| muted | `#566069` | `#a5b0b6` |
| border | `#dbe0e3` | `#2d363b` |
| primary | `#0f766e` | `#5eead4` |
| primary-contrast | `#ffffff` | `#0b1413` |
| accent | `#6d28d9` | `#c4b5fd` |
| accent-contrast | `#ffffff` | `#101315` |
| success | `#15803d` | `#4ade80` |
| danger | `#b42318` | `#fca5a5` |

## Type

- Body: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif
- Headings: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif
- Base size 15 px, scale ratio 1.2, line height 1.55

## Breakpoints

md 720 px, lg 1080 px

## Behaviours

- `theme-toggle`
- `nav-toggle`
- `tabs`
- `table-sort`
- `table-filter`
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
