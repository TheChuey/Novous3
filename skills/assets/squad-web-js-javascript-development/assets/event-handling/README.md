# Event handling

One file per behaviour, `<name>.js`; `build_behaviours` writes the ones the spec needs into `js/behaviours.js`
and describes them in `design/behaviours.json`. Each registers itself with
`NovousPage.register("<name>", function (NP) { ... })` and finds its elements by the hooks listed in
`behaviours.json` (data attributes and ARIA roles that html-components writes). Every behaviour is progressive:
the page reads fully without scripts, and a control that only works with a script stays `hidden` until its
behaviour shows it. Text from the page is only ever set with `textContent`.
