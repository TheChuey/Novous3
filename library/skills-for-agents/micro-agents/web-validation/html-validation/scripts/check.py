"""HTML validation: check the built page against web standards, the design spec and the content.

check_html() reads site/index.html, design/spec.json and design/content.json, and checks, in this order, that:
- the page is well formed: every element that is opened is closed, in order;
- it has a doctype, <html lang> (the spec's language), a UTF-8 charset, a viewport and a title;
- it has one <h1> and no heading level is skipped; one <main>, a <header> and a <footer>;
- every image has alt text, every form field a label, and every id is unique and every id the page points to
  (#links, for, aria-controls, aria-labelledby, aria-describedby) exists;
- every local picture is in site/, and its stylesheets and scripts are exactly the spec's file plan;
- no region marker or {{slot}} is left, and there are no inline event handlers, inline scripts or
  javascript: links;
- every text of design/content.json (headings, paragraphs, list items, table cells, figures, records, form
  labels) and every picture's alt text appears on the page.
It changes no file. It prints "RESULT: PASS check_html: ..." or "RESULT: BLOCKED check_html: ..." first, and
never raises.
"""
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path

SPEC = "design/spec.json"
CONTENT = "design/content.json"
PAGE = "site/index.html"
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
FIELDS = {"input", "select", "textarea"}
UNLABELLED = {"hidden", "submit", "button", "reset", "image"}
REFERENCES = ("for", "aria-controls", "aria-labelledby", "aria-describedby")
TEXT_KEYS = ("heading", "title", "subtitle", "text", "label", "value", "price", "intro", "submit", "cite", "name")
SKIP_KEYS = {"src", "href", "source", "id", "anchor", "kind", "subtype", "path", "type", "meta", "link", "category",
             "categories", "price_value", "number", "numeric", "required", "used", "image", "images", "hero_image"}


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


class _Page(HTMLParser):
    """Everything check_html needs from the page, in one pass."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.doctype = False
        self.stack: list[tuple[str, int]] = []
        self.problems: list[str] = []
        self.elements: list[tuple[str, dict, int]] = []
        self.ids: dict[str, int] = {}
        self.labels_for: set[str] = set()
        self.label_depth = 0
        self.wrapped: set[int] = set()  # indexes of fields inside a <label>
        self.headings: list[tuple[int, int]] = []
        self.text: list[str] = []
        self.title = ""
        self.in_title = False
        self.inline_scripts = 0
        self.in_script = False
        self.comments: list[str] = []

    def handle_decl(self, decl):
        if decl.lower().startswith("doctype"):
            self.doctype = True

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        values = {name: (value if value is not None else "") for name, value in attrs}
        self.elements.append((tag, values, line))
        if "id" in values:
            self.ids[values["id"]] = self.ids.get(values["id"], 0) + 1
        if tag == "label":
            self.label_depth += 1
            if values.get("for"):
                self.labels_for.add(values["for"])
        if tag in FIELDS and self.label_depth:
            self.wrapped.add(len(self.elements) - 1)
        if re.fullmatch(r"h[1-6]", tag):
            self.headings.append((int(tag[1]), line))
        if tag == "title":
            self.in_title = True
        if tag == "script":
            self.in_script = True
        if tag not in VOID:
            self.stack.append((tag, line))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.stack and self.stack[-1][0] == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        line = self.getpos()[0]
        if tag in VOID:
            return
        if not self.stack:
            self.problems.append(f"</{tag}> on line {line} closes nothing")
            return
        open_tag, opened = self.stack[-1]
        if open_tag != tag:
            self.problems.append(f"<{open_tag}> from line {opened} is closed by </{tag}> on line {line}")
            if any(name == tag for name, _ in self.stack):
                while self.stack and self.stack[-1][0] != tag:
                    self.stack.pop()
                self.stack.pop()
            return
        self.stack.pop()
        if tag == "label":
            self.label_depth -= 1
        if tag == "title":
            self.in_title = False
        if tag == "script":
            self.in_script = False

    def handle_data(self, data):
        if self.in_script:
            if data.strip():
                self.inline_scripts += 1
            return
        if self.in_title:
            self.title += data
        self.text.append(data)

    def handle_comment(self, data):
        self.comments.append(data)


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _texts(value, key: str = "", found=None) -> list[str]:
    """The visible texts of a content block (or of the whole content), in order."""
    found = [] if found is None else found
    if key in SKIP_KEYS:
        return found
    if isinstance(value, str):
        if value.strip() and (key in TEXT_KEYS or key in ("paragraphs", "list", "item")):
            found.append(value.strip())
    elif isinstance(value, list):
        for item in value:
            _texts(item, key if key in ("paragraphs", "list") else "item" if isinstance(item, str) else "", found)
    elif isinstance(value, dict):
        for name, item in value.items():
            if name == "fields" and isinstance(item, list):  # a field's name is not shown, its label is
                for field in item:
                    _texts(field.get("label", ""), "label", found)
                continue
            if name == "columns" and isinstance(item, list):
                for column in item:
                    _texts(column.get("name", ""), "heading", found)
                continue
            _texts(item, name, found)
    return found


def _alts(content: dict) -> list[str]:
    alts = []

    def walk(value):
        if isinstance(value, dict):
            if isinstance(value.get("src"), str) and isinstance(value.get("alt"), str) and value["alt"].strip():
                alts.append(value["alt"].strip())
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
    walk(content.get("blocks") or [])
    walk(content.get("hero_image"))
    return alts


def _local(url: str) -> bool:
    return bool(url) and not re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", url, re.I)


def check_html():
    """Check the built page: standards, accessibility, links, the file plan and every content text."""
    def work():
        folder = _output()
        if not (folder / SPEC).is_file():
            return False, f"there is no {SPEC}; the design was not planned", []
        if not (folder / PAGE).is_file():
            return False, f"there is no {PAGE}; the page was not built", []
        if not (folder / CONTENT).is_file():
            return False, f"there is no {CONTENT}; the content was not analysed", []
        spec = json.loads((folder / SPEC).read_text(encoding="utf-8"))
        content = json.loads((folder / CONTENT).read_text(encoding="utf-8"))
        source = (folder / PAGE).read_text(encoding="utf-8")
        page = _Page()
        page.feed(source)
        page.close()

        # well formed
        if page.problems:
            return False, f"the page is not well formed: {page.problems[0]}", []
        if page.stack:
            tag, line = page.stack[-1]
            return False, f"the page is not well formed: <{tag}> from line {line} is never closed", []

        # the document
        first = {tag: values for tag, values, _ in reversed(page.elements)}
        if not page.doctype:
            return False, "the page has no <!DOCTYPE html>", []
        lang = first.get("html", {}).get("lang", "")
        if not lang:
            return False, "<html> has no lang attribute", []
        if spec.get("lang") and lang != spec["lang"]:
            return False, f"<html lang> is {lang}, not the spec's {spec['lang']}", []
        metas = [values for tag, values, _ in page.elements if tag == "meta"]
        if not any(values.get("charset", "").lower() == "utf-8" for values in metas):
            return False, "the page does not declare <meta charset=\"utf-8\">", []
        if not any(values.get("name") == "viewport" and "width=device-width" in values.get("content", "")
                   for values in metas):
            return False, "the page has no viewport <meta> (width=device-width), so phones would zoom out", []
        if not page.title.strip():
            return False, "the page has no <title>", []

        # headings and landmarks
        ones = [line for level, line in page.headings if level == 1]
        if len(ones) != 1:
            return False, f"the page has {len(ones)} <h1> headings; it needs exactly one", []
        previous = 0
        for level, line in page.headings:
            if previous and level > previous + 1:
                return False, f"the heading on line {line} skips from <h{previous}> to <h{level}>", []
            previous = level
        tags = [tag for tag, _, _ in page.elements]
        if tags.count("main") != 1:
            return False, f"the page has {tags.count('main')} <main> elements; it needs exactly one", []
        for landmark in ("header", "footer"):
            if landmark not in tags:
                return False, f"the page has no <{landmark}>", []

        # accessibility and ids
        images = [(values, line) for tag, values, line in page.elements if tag == "img"]
        for values, line in images:
            if "alt" not in values:
                return False, f"the picture {values.get('src', '')} on line {line} has no alt text", []
        fields = 0
        for index, (tag, values, line) in enumerate(page.elements):
            if tag not in FIELDS or values.get("type", "").lower() in UNLABELLED:
                continue
            fields += 1
            if not (values.get("id") in page.labels_for or index in page.wrapped or values.get("aria-label")
                    or values.get("aria-labelledby")):
                return False, f"the <{tag}> {values.get('name', '')} on line {line} has no label", []
        twice = sorted(ident for ident, count in page.ids.items() if count > 1)
        if twice:
            return False, f"the id {twice[0]} is used {page.ids[twice[0]]} times; ids must be unique", []
        for tag, values, line in page.elements:
            pointers = [(name, ident) for name in REFERENCES for ident in values.get(name, "").split()]
            href = values.get("href", "") if tag == "a" else ""
            if href.startswith("#") and len(href) > 1:
                pointers.append(("href", href[1:]))
            for name, ident in pointers:
                if ident not in page.ids:
                    shown_as = f"#{ident}" if name == "href" else ident
                    return False, (f"<{tag} {name}=\"{shown_as}\"> on line {line} points to an id the page does not "
                                   f"have"), []

        # files
        site = folder / "site"
        pictures = [values.get("src", "") for values, _ in images] + \
                   [values.get("src", "") for tag, values, _ in page.elements if tag == "source"]
        for src in pictures:
            if _local(src) and not (site / src.split("?")[0].split("#")[0]).is_file():
                return False, f"the page shows {src}, which is not in site/", []
        sheets = [values.get("href", "") for tag, values, _ in page.elements
                  if tag == "link" and "stylesheet" in values.get("rel", "").split()]
        if sheets != spec["files"]["css"]:
            return False, (f"the page links the stylesheets {', '.join(sheets) or 'none'}, not the spec's "
                           f"{', '.join(spec['files']['css'])}"), []
        scripts = [values for tag, values, _ in page.elements if tag == "script"]
        sources = [values.get("src", "") for values in scripts]
        if sources != spec["files"]["js"]:
            return False, (f"the page loads the scripts {', '.join(source for source in sources if source) or 'none'}, "
                           f"not the spec's {', '.join(spec['files']['js'])}"), []
        if any("defer" not in values for values in scripts):
            return False, "a script is not deferred, so it would hold up the page", []
        # the CSS and JS files are built by later steps; check_css and check_js load them in a browser

        # leftovers and unsafe markup
        markers = [comment.strip() for comment in page.comments if comment.strip().startswith("region:")]
        if markers:
            return False, f"the region marker <!-- {markers[0]} --> was never filled", []
        slot = re.search(r"\{\{[^}]*\}?\}?", source)
        if slot:
            return False, f"the page still holds the template slot {slot.group(0)[:40]}", []
        for tag, values, line in page.elements:
            handler = next((name for name in values if name.startswith("on")), "")
            if handler:
                return False, f"<{tag}> on line {line} has the inline handler {handler}; behaviours belong in the scripts", []
            for name in ("href", "src", "action", "formaction"):
                if values.get(name, "").strip().lower().startswith("javascript:"):
                    return False, f"<{tag}> on line {line} has a javascript: link", []
        if page.inline_scripts:
            return False, "the page holds an inline script; scripts belong in site/js", []

        # the content
        shown = _squash("".join(page.text))
        texts = _texts({"title": content.get("title", ""), "subtitle": content.get("subtitle", "")}) + \
            _texts(content.get("blocks") or [], "")
        missing = [text for text in texts if _squash(text) not in shown]
        if missing:
            return False, (f"{len(missing)} of the content's {len(texts)} texts "
                           f"{'is' if len(missing) == 1 else 'are'} not on the page, "
                           f"first: \"{missing[0][:80]}\""), []
        alts = {values.get("alt", "").strip() for values, _ in images}
        lost = [alt for alt in _alts(content) if alt not in alts]
        if lost:
            return False, f"the content's picture \"{lost[0][:60]}\" is not on the page with its alt text", []

        landmarks = [tag for tag in ("header", "nav", "main", "aside", "footer") if tag in tags]
        summary = (f"the {spec['page_type']} page is sound: well formed, one h1 and {len(page.headings) - 1} more "
                   f"heading{'' if len(page.headings) == 2 else 's'} in order, landmarks {', '.join(landmarks)}; {len(images)} "
                   f"picture{'' if len(images) == 1 else 's'} with alt text, {fields} labelled "
                   f"field{'' if fields == 1 else 's'}, {len(page.ids)} unique ids; all {len(texts)} content texts "
                   f"are on the page")
        lines = [f"files: {', '.join(sheets + sources)} as the spec plans; every local picture is in site/",
                 "no leftover markers or slots, no inline handlers, inline scripts or javascript: links"]
        return True, summary, lines
    return _report("check_html", work)
