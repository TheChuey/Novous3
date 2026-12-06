# Design specification: The Lantern Fox

- **Page type:** Storybook (`storybook`)
- **Layout:** book: a book of pages shown one at a time, with extras after the story
- **Content:** the starter content (sample text to replace)

## Regions and components

### header
- `site-header` shows page chrome: the brand, the main links and the theme switch; on small screens the links fold into a menu button.

### pages
- `cover` shows the title and intro: the first page of a book: the title, the subtitle and the cover picture.
- `chapter` shows block b1, section 'Chapter One: The Dark Wood': one page of a story, shown one at a time.
- `chapter` shows block b2, section "Chapter Two: The Firefly's Promise": one page of a story, shown one at a time.
- `chapter` shows block b3, section 'Chapter Three: The Lost Hedgehog': one page of a story, shown one at a time.
- `chapter` shows block b4, section 'Chapter Four: The Owl Who Could Not Read': one page of a story, shown one at a time.
- `chapter` shows block b5, section 'Chapter Five: Home': one page of a story, shown one at a time.

### footer
- `site-footer` shows page chrome: the brand, the links and the footer text.

## Colours

| Token | Light | Dark |
| --- | --- | --- |
| bg | `#fdf6e9` | `#1d1712` |
| surface | `#fffbf3` | `#261e17` |
| surface-2 | `#f6ead2` | `#30261d` |
| text | `#3a2c22` | `#f5ead8` |
| muted | `#6b5848` | `#c8b8a2` |
| border | `#e9d9bd` | `#3d3125` |
| primary | `#9a3412` | `#fdba74` |
| primary-contrast | `#ffffff` | `#1d1712` |
| accent | `#4c3d91` | `#c4b5fd` |
| accent-contrast | `#ffffff` | `#1d1712` |
| success | `#3f6212` | `#bef264` |
| danger | `#9f1239` | `#fda4af` |

## Type

- Body: "Palatino Linotype", "Book Antiqua", Palatino, Georgia, serif
- Headings: "Palatino Linotype", "Book Antiqua", Palatino, Georgia, serif
- Base size 18 px, scale ratio 1.3, line height 1.7

## Breakpoints

md 720 px, lg 1080 px

## Behaviours

- `theme-toggle`
- `nav-toggle`
- `story-nav`

## Files

- `site/index.html`
- `site/css/base.css`
- `site/css/layout.css`
- `site/css/components.css`
- `site/js/main.js`
- `site/js/behaviours.js`

## Notes

- the page shows the starter content: replace it by running the squad with your own content folder
