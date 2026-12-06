# Design specification: The Weekly Ledger

- **Page type:** Magazine (`magazine`)
- **Layout:** magazine: a masthead, a featured story over a grid of articles, and a footer
- **Content:** the starter content (sample text to replace)

## Regions and components

### header
- `site-header` shows page chrome: the brand, the main links and the theme switch; on small screens the links fold into a menu button.

### main
- `masthead` shows the title and intro: a newspaper-style title with the issue's subtitle.
- `featured-story` shows block b1, section 'The Quiet Return of Night Trains': the lead story: a large picture over the full article.
- `content-section` shows block b2, section 'Why Libraries Are Getting Louder': a heading with its paragraphs, list, sub-sections, quotes, pictures and link.
- `content-section` shows block b3, section 'The Small Farms Feeding Big Cities': a heading with its paragraphs, list, sub-sections, quotes, pictures and link.
- `article-grid` shows block b4, records 'More from this issue': cards for a list of articles or items, with picture, title, text and byline.

### footer
- `site-footer` shows page chrome: the brand, the links and the footer text.

## Colours

| Token | Light | Dark |
| --- | --- | --- |
| bg | `#fbfaf6` | `#141312` |
| surface | `#ffffff` | `#1c1b19` |
| surface-2 | `#f1eee6` | `#252320` |
| text | `#1a1a1a` | `#efece6` |
| muted | `#555048` | `#b3ada3` |
| border | `#e2ddd2` | `#34312c` |
| primary | `#a61b1b` | `#f19999` |
| primary-contrast | `#ffffff` | `#1a0d0d` |
| accent | `#1f4e79` | `#9cc3e6` |
| accent-contrast | `#ffffff` | `#141312` |
| success | `#2f6b2f` | `#8fd18f` |
| danger | `#a61b1b` | `#f19999` |

## Type

- Body: Georgia, "Iowan Old Style", "Times New Roman", Times, serif
- Headings: Georgia, "Iowan Old Style", "Times New Roman", Times, serif
- Base size 18 px, scale ratio 1.3, line height 1.7

## Breakpoints

md 720 px, lg 1080 px

## Behaviours

- `theme-toggle`
- `nav-toggle`

## Files

- `site/index.html`
- `site/css/base.css`
- `site/css/layout.css`
- `site/css/components.css`
- `site/js/main.js`
- `site/js/behaviours.js`

## Notes

- the page shows the starter content: replace it by running the squad with your own content folder
