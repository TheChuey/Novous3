# CSS theme examples

`build_base_css` turns the spec's tokens into custom properties at the top of `site/css/base.css`:

```css
:root { color-scheme: light; --np-bg: #ffffff; --np-primary: #4338ca; /* ... */ }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { color-scheme: dark; --np-bg: #0f1117; /* ... */ } }
:root[data-theme="dark"] { color-scheme: dark; --np-bg: #0f1117; /* ... */ }
```

The theme switch (`theme-toggle`) sets `data-theme` on `<html>`. Fonts become `--np-font-body`, `--np-font-heading`
and `--np-font-mono`; the type scale becomes `--np-step--1` to `--np-step-5` and `--np-leading`; the shape
becomes `--np-radius`. `base.css` here is the rest of the base stylesheet: spacing, the reset, the elements and
the patterns shared by several components (buttons, inputs, cards, lists, figures and quotes). `tokens.json`
lists the token names every stylesheet relies on.
