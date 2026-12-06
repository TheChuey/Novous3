# Design specification: Sales Overview

- **Page type:** Dashboard (`dashboard`)
- **Layout:** sidebar: a header across the top, a sidebar of links beside the main area, and a footer
- **Content:** the starter content (sample text to replace)

## Regions and components

### header
- `site-header` shows page chrome: the brand, the main links and the theme switch; on small screens the links fold into a menu button.

### sidebar
- `sidebar-nav` shows page chrome: the page's links in a sidebar; on small screens it slides in from the menu button.

### main
- `page-title` shows the title and intro: the page heading with its subtitle and call to action.
- `stat-cards` shows block b1, stats 'Key figures': big numbers with their labels; from a table it shows the rows and each numeric column's total.
- `activity-list` shows block b2, section 'Recent activity': a section's list shown as a timeline of recent events.
- `data-table` shows block b3, table 'Monthly sales': a table whose columns sort on click; with the filter option, a search box filters its rows.
- `bar-list` (derived) shows block b3, table 'Monthly sales': horizontal bars for a table's first numeric column.
- `data-table` shows block b4, table 'Sales by region': a table whose columns sort on click; with the filter option, a search box filters its rows.

### footer
- `site-footer` shows page chrome: the brand, the links and the footer text.

## Colours

| Token | Light | Dark |
| --- | --- | --- |
| bg | `#f3f5fa` | `#0d1220` |
| surface | `#ffffff` | `#151c2e` |
| surface-2 | `#eef1f7` | `#1c2539` |
| text | `#1b2232` | `#e7eaf3` |
| muted | `#556072` | `#a3acc0` |
| border | `#dde2ec` | `#2a3550` |
| primary | `#4338ca` | `#a5b4fc` |
| primary-contrast | `#ffffff` | `#10162a` |
| accent | `#0369a1` | `#7dd3fc` |
| accent-contrast | `#ffffff` | `#0d1220` |
| success | `#15803d` | `#4ade80` |
| danger | `#b91c1c` | `#f87171` |

## Type

- Body: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif
- Headings: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif
- Base size 15 px, scale ratio 1.2, line height 1.55

## Breakpoints

md 720 px, lg 1080 px

## Behaviours

- `theme-toggle`
- `nav-toggle`
- `table-sort`

## Files

- `site/index.html`
- `site/css/base.css`
- `site/css/layout.css`
- `site/css/components.css`
- `site/js/main.js`
- `site/js/behaviours.js`

## Notes

- the page shows the starter content: replace it by running the squad with your own content folder
