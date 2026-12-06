# Web design patterns

The data every design profile is built from. `apply_profile` reads a profile from `../profiles/` and resolves
the names it uses here into the full design in the project's `design/profile.json`.

| File | Holds |
| --- | --- |
| `layouts.json` | the page layouts and their regions |
| `palettes.json` | colour palettes, each with a light and a dark theme of the same tokens |
| `fonts.json` | font stacks (only fonts already on the reader's computer) |
| `type-scales.json` | body size, step ratio and line height |

## Component rules (in each profile)

A profile's `rules` place each content block in a component. The first rule whose `when` matches wins; a
section no rule matches goes to the profile's `fallback`. `when` may test:

| Key | Matches |
| --- | --- |
| `kind` | the block kind: `section`, `table`, `records`, `stats`, `form` or `gallery` |
| `numeric` | a table with at least one numeric column |
| `subtype` | records that are `products` (they have prices) or `articles` |
| `items_min`, `items_max` | a section with at least / at most this many items (sub-headings) |
| `list_min` | a section with at least this many list entries |
| `quotes_min` | a section with at least this many quotes |
| `question_items` | a section whose item titles are mostly questions |
| `heading` | a regular expression the block's heading matches (case is ignored) |
| `first`, `last` | the first or last block of its kind |
| `link` | a section with a link (a call to action) |
| `image` | a section with an image |
| `categories_min` | records with at least this many categories |

`also` adds derived components next to the placed one (`position`: `before` or `after`, `region`, `once`,
`unless_kind`, and its own `when`), such as bars and stat cards made from a numeric table.
