# Semantic HTML: the page shells

One shell per layout in `layouts/<layout>.html`, sharing `_head.html` (the document head). A shell holds the
landmarks (a skip link, `header`, `main`, `footer`, a sidebar `aside` and a drawer region where the layout has
them) and one marker, `<!-- region:NAME -->`, where each region's components go. `build_structure` fills the
values; `build_components` replaces each marker with the region's components.

Values: `lang`, `title`, `description`, `page_type`, `layout`, `css` and `js` (the planned file links), and
`has.<region>` (true when the spec places a component in that region; a shell leaves out an optional
region's wrapper when it is false). Every value is escaped.
