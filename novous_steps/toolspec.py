"""Read what a tool promises from its signature and docstring.

The host passes the docstring and the parameters (from ``inspect.signature``), so this module never
imports a tool. Two things are read from the docstring:

- **choices:** a line such as ``source: wikipedia (article intros), wikidata (...), scholar (...)``
  or ``search picks the sites: factual (...), wikipedia, news, or general (...).`` The single words
  outside brackets, before the sentence ends, are the values the parameter accepts;
- **the return shape:** ``Returns JSON: {query, source, results: [{title, url, text, data?}], error?}``.
  A ``?`` marks an optional key; ``key: [{...}]`` is a list whose items have that shape.
"""
from __future__ import annotations

import re
from typing import Iterable

from .contract import Field, ToolSpec

CHOICE_WORD = re.compile(r"^[a-z][a-z0-9_-]*$")


def _without_brackets(text: str) -> str:
    """Text with every (...) group removed, nested ones too."""
    out, depth = [], 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def choices_for(param: str, doc: str) -> list[str]:
    """The values the docstring lists for ``param``; [] when it lists none."""
    match = re.search(rf"(?m)(?:^|(?<=\.\s))[ \t]*{re.escape(param)}\b[^:\n.]{{0,40}}:", doc)
    if not match:
        return []
    rest = _without_brackets(doc[match.end():])
    sentence = re.split(r"\.(?:\s|$)", rest, maxsplit=1)[0]
    words = []
    for part in re.split(r",", " ".join(sentence.split())):
        part = re.sub(r"^(?:or|and)\s+", "", part.strip()).strip()
        if not part:
            continue
        if not CHOICE_WORD.match(part):
            return []  # prose such as "a JSON list", not a list of values
        words.append(part)
    return words if len(words) >= 2 else []


def _shape_text(doc: str) -> str | None:
    """The {...} after "Returns JSON:", with balanced braces; None when the docstring has none."""
    match = re.search(r"Returns JSON:\s*", doc)
    if not match or match.end() >= len(doc) or doc[match.end()] != "{":
        return None
    depth = 0
    for index in range(match.end(), len(doc)):
        depth += {"{": 1, "}": -1}.get(doc[index], 0)
        if depth == 0:
            return doc[match.end():index + 1]
    return None


def parse_shape(text: str) -> dict[str, Field]:
    """'{a, b?, c: [{d, e?}]}' -> {'a': Field(), 'b': Field(optional=True), 'c': Field(is_list=True, items=...)}."""
    pos = 0

    def skip() -> None:
        nonlocal pos
        while pos < len(text) and text[pos] in " \t\r\n":
            pos += 1

    def obj() -> dict[str, Field]:
        nonlocal pos
        skip()
        if pos >= len(text) or text[pos] != "{":
            raise ValueError("expected {")
        pos += 1
        keys: dict[str, Field] = {}
        while True:
            skip()
            if pos < len(text) and text[pos] == "}":
                pos += 1
                return keys
            match = re.compile(r"[A-Za-z_][\w-]*").match(text, pos)
            if not match:
                raise ValueError(f"expected a key at {pos}")
            name, pos = match.group(), match.end()
            optional = pos < len(text) and text[pos] == "?"
            pos += optional
            skip()
            items, is_list = None, False
            if pos < len(text) and text[pos] == ":":
                pos += 1
                skip()
                if text.startswith("[", pos):
                    is_list, pos = True, pos + 1
                    skip()
                    if text.startswith("{", pos):
                        items = obj()
                    depth = 1  # skip to the list's closing bracket
                    while pos < len(text) and depth:
                        depth += {"[": 1, "]": -1}.get(text[pos], 0)
                        pos += 1
                elif text.startswith("{", pos):
                    obj()  # a nested object: its keys are not checked
                else:
                    while pos < len(text) and text[pos] not in ",}":
                        pos += 1
            keys[name] = Field(optional=optional, items=items, is_list=is_list)
            skip()
            if pos < len(text) and text[pos] == ",":
                pos += 1

    return obj()


def spec_from(name: str, doc: str, params: Iterable[tuple[str, bool]]) -> ToolSpec:
    """A ToolSpec from a tool's docstring and its (parameter name, required) pairs."""
    doc = str(doc or "")
    shape_text = _shape_text(doc)
    try:
        returns = parse_shape(shape_text) if shape_text else None
    except ValueError:
        returns = None
    return ToolSpec(
        name=name,
        summary=doc.strip().splitlines()[0] if doc.strip() else "",
        params={param: {"required": bool(required), "choices": choices_for(param, doc)} for param, required in params},
        returns=returns,
    )
