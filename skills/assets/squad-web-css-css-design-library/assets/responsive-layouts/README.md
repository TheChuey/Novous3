# Responsive layouts

`build_base_css` writes `site/css/layout.css` from `_frame.css` (the sticky header, the main area and the footer,
shared by every layout) and `<layout>.css` for the spec's layout. Media queries are written mobile first with
`min-width`; `{{md}}` and `{{lg}}` are replaced with the spec's breakpoints (for example 720px and 1080px).
Classes `np-js` (set on `<html>` by `js/main.js`) and `[data-open]` style the states the scripts switch.
