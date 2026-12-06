"""A small Mustache subset for the page templates. Standard library only.

- {{name}}: the value, HTML-escaped (braces too, so content can never look like a template slot).
- {{#name}}...{{/name}}: a list repeats the block once per item; a dict or another true value renders it once,
  with the value on top of the context.
- {{^name}}...{{/name}}: renders when the value is missing, false or empty.
- {{> name}}: a partial, rendered with the current context.
- {{! note }}: a comment.
- Dotted names (a.b) and {{.}} (the current item) work.

There is no raw output: every value is escaped. A tag alone on its line takes its line with it, so templates can
be laid out one tag per line without leaving blank lines in the page.
"""
import re

TAG = re.compile(r"\{\{\s*([#^/>!]?)\s*(.*?)\s*\}\}", re.S)
STANDALONE = re.compile(r"^[ \t]*(\{\{\s*[#^/>!][^}]*\}\})[ \t]*\r?\n", re.M)
MAX_DEPTH = 12


class TemplateError(ValueError):
    """A template that cannot be rendered: an unclosed or stray section, or a missing partial."""


def escape(value) -> str:
    text = "" if value is None or value is False else "true" if value is True else str(value)
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
            .replace("'", "&#39;").replace("{", "&#123;").replace("}", "&#125;"))


def parse(text: str) -> list:
    """The template as a tree: ("text", s), ("var", name), ("section", name, children, inverted), ("partial", name)."""
    text = STANDALONE.sub(r"\1", text)
    root: list = []
    stack = [("", root)]
    position = 0
    for match in TAG.finditer(text):
        if match.start() > position:
            stack[-1][1].append(("text", text[position:match.start()]))
        position = match.end()
        kind, name = match.group(1), match.group(2)
        if kind == "!":
            continue
        if kind in "#^" and kind:
            children: list = []
            stack[-1][1].append(("section", name, children, kind == "^"))
            stack.append((name, children))
        elif kind == "/":
            if len(stack) == 1 or stack[-1][0] != name:
                raise TemplateError(f"{{{{/{name}}}}} closes a section that is not open")
            stack.pop()
        elif kind == ">":
            stack[-1][1].append(("partial", name))
        else:
            stack[-1][1].append(("var", name))
    if len(stack) > 1:
        raise TemplateError(f"the section {{{{#{stack[-1][0]}}}}} is never closed")
    if position < len(text):
        root.append(("text", text[position:]))
    return root


def lookup(stack: list, name: str):
    if name == ".":
        return stack[-1]
    first, *rest = name.split(".")
    for context in reversed(stack):
        if isinstance(context, dict) and first in context:
            value = context[first]
            break
    else:
        return None
    for part in rest:
        value = value.get(part) if isinstance(value, dict) else None
    return value


def _render(nodes: list, stack: list, partials, depth: int) -> str:
    if depth > MAX_DEPTH:
        raise TemplateError("partials nest too deeply")
    out = []
    for node in nodes:
        kind = node[0]
        if kind == "text":
            out.append(node[1])
        elif kind == "var":
            out.append(escape(lookup(stack, node[1])))
        elif kind == "partial":
            out.append(_render(parse(partials(node[1])), stack, partials, depth + 1))
        else:
            _, name, children, inverted = node
            value = lookup(stack, name)
            if inverted:
                if not value:
                    out.append(_render(children, stack, partials, depth))
            elif isinstance(value, list):
                for item in value:
                    out.append(_render(children, stack + [item], partials, depth))
            elif value:
                out.append(_render(children, stack + [value], partials, depth))
    return "".join(out)


def render(template: str, view: dict, partials=None) -> str:
    """The template filled from view; partials(name) returns a partial's template text."""
    def missing(name):
        raise TemplateError(f"the template uses the partial {name!r}, which does not exist")
    return _render(parse(template), [view], partials or missing, 0)
