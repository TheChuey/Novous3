# DOM manipulation

`core.js` becomes the page's `js/main.js`. It marks the page as scripted (`np-js` on `<html>`), applies the
remembered theme, and offers the helpers every behaviour uses through `window.NovousPage`: `$` and `$$`
(query one or all), `on` (add a listener), `store` (the browser's storage, when it allows it) and
`register(name, start)`. When the page has loaded it starts each behaviour the spec needs, in order, logs a
console error for one that is missing or fails, and records the started ones in `data-np-started` on `<html>`.
`build_core_js` writes the list of behaviours in place of `/*BEHAVIOURS*/[]`.
