# Design specification: Hearth & Kiln

- **Page type:** E-commerce (`e-commerce`)
- **Layout:** shop: a header with a cart button, a category bar over a product grid, and a cart drawer
- **Content:** the starter content (sample text to replace)

## Regions and components

### header
- `site-header` shows page chrome: the brand, the main links and the theme switch; on small screens the links fold into a menu button.

### main
- `page-title` shows the title and intro: the page heading with its subtitle and call to action.
- `category-bar` (derived) shows block b1, records 'The collection': buttons that show one category of products at a time.
- `product-grid` shows block b1, records 'The collection': product cards with picture, price and an add-to-cart button.
- `feature-grid` shows block b2, section 'Why Hearth & Kiln': a grid of cards, one per item of a section.
- `testimonial-list` shows block b3, section 'Reviews': a section's quotes as testimonial cards.

### footer
- `site-footer` shows page chrome: the brand, the links and the footer text.

### aside
- `cart-drawer` (derived) shows block b1, records 'The collection': the shopping cart: a drawer with the items, the total and a remove button.

## Colours

| Token | Light | Dark |
| --- | --- | --- |
| bg | `#ffffff` | `#0c0d0e` |
| surface | `#f7f7f8` | `#151719` |
| surface-2 | `#efeff1` | `#1d2023` |
| text | `#111111` | `#f4f4f5` |
| muted | `#52525b` | `#a1a1aa` |
| border | `#e4e4e7` | `#2a2d31` |
| primary | `#047857` | `#6ee7b7` |
| primary-contrast | `#ffffff` | `#062b1f` |
| accent | `#be123c` | `#fda4af` |
| accent-contrast | `#ffffff` | `#2a0a12` |
| success | `#047857` | `#6ee7b7` |
| danger | `#be123c` | `#fda4af` |

## Type

- Body: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif
- Headings: "Segoe UI", "Gill Sans", "Trebuchet MS", Candara, system-ui, sans-serif
- Base size 16 px, scale ratio 1.25, line height 1.6

## Breakpoints

md 720 px, lg 1080 px

## Behaviours

- `theme-toggle`
- `nav-toggle`
- `category-filter`
- `cart`

## Files

- `site/index.html`
- `site/css/base.css`
- `site/css/layout.css`
- `site/css/components.css`
- `site/js/main.js`
- `site/js/behaviours.js`

## Notes

- the page shows the starter content: replace it by running the squad with your own content folder
