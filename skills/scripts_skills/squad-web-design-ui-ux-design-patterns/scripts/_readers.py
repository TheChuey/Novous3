"""Content readers for analyze_content: HTML, Markdown, plain text, CSV, JSON and images -> one content model.

Every reader feeds a ContentBuilder, which keeps the order of the content and decides where each piece goes:
the title, the intro (subtitle, call to action, hero image) and the blocks (section, table, records, stats,
form, gallery). Nothing here runs code from the content: scripts, styles, inline handlers and javascript: links
are dropped, and every text is stored as plain text (the HTML builder escapes it). Standard library only.
"""
from __future__ import annotations

import csv
import html
import io
import json
import re
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

TEXT_KINDS = {".html": "html", ".htm": "html", ".md": "markdown", ".markdown": "markdown", ".txt": "text",
              ".csv": "csv", ".json": "json"}
IMAGE_KINDS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif"}
SAFE_SCHEMES = ("http://", "https://", "mailto:", "tel:")
PRICE_RE = re.compile(r"(?:(?P<sym>[$€£¥₹])\s?(?P<num>\d[\d,]*(?:\.\d+)?))|"
                      r"(?:(?P<num2>\d[\d,]*(?:\.\d+)?)\s?(?P<code>USD|EUR|GBP|€|£|\$))", re.I)
NUMBER_RE = re.compile(r"^[^\d\-+]{0,3}[-+]?\d[\d,]*(?:\.\d+)?\s?(%|[A-Za-z]{0,3})?$")
FIELD_NAMES = {
    "title": ("title", "name", "product", "headline", "heading", "item"),
    "text": ("description", "summary", "text", "body", "excerpt", "details", "content", "blurb"),
    "price": ("price", "cost", "amount"),
    "image": ("image", "photo", "picture", "img", "thumbnail", "image_url", "imageurl"),
    "category": ("category", "type", "collection", "section", "tag", "department"),
    "meta": ("author", "byline", "date", "published", "reading_time", "read_time"),
    "link": ("url", "link", "href"),
}


def tidy(text) -> str:
    return " ".join(html.unescape(str(text or "")).split())


def slug(text: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", tidy(text).lower()).strip("-")
    return value[:60].strip("-")


def safe_href(href: str) -> str:
    """A link the new page may keep: http(s), mailto, tel or an anchor; anything else is dropped ("")."""
    value = str(href or "").strip()
    if value.startswith("#") and len(value) > 1:
        return value
    if value.lower().startswith(SAFE_SCHEMES):
        return value
    return ""


def parse_price(text: str):
    """(display, number) for the first price in the text, or ("", None)."""
    match = PRICE_RE.search(str(text or ""))
    if not match:
        return "", None
    raw = match.group("num") or match.group("num2")
    try:
        number = float(raw.replace(",", ""))
    except ValueError:
        return "", None
    return match.group(0).strip(), number


def number_of(text: str):
    """The number a table cell or stat holds ("$12,300" -> 12300.0, "4.5%" -> 4.5), or None."""
    value = tidy(text)
    if not value or not NUMBER_RE.match(value):
        return None
    digits = re.sub(r"[^\d.\-+]", "", value)
    try:
        return float(digits)
    except ValueError:
        return None


def pretty(name: str) -> str:
    """A title made from a file or project name: monthly-sales_2026 -> Monthly sales 2026."""
    text = re.sub(r"[-_]+", " ", Path(str(name)).stem if "." in str(name) else str(name))
    text = re.sub(r"^\d+\s+", "", text).strip()
    return text[:1].upper() + text[1:] if text else ""


class ContentBuilder:
    """Collects the content in reading order and files every piece where it belongs."""

    def __init__(self):
        self.title = ""
        self.subtitle = ""
        self.cta = None
        self.hero_image = None
        self.nav: list[dict] = []
        self.footer = ""
        self.lang = ""
        self.colours: dict[str, int] = {}
        self.fonts: dict[str, int] = {}
        self.blocks: list[dict] = []
        self.section = None
        self.item = None
        self.source = ""
        self.base = ""
        self.references: set[str] = set()
        self.heading_ids: dict[str, str] = {}   # a heading's own id in the source page, kept as its anchor

    # --- sections and items -----------------------------------------------------------------------
    def _new_section(self, heading: str = "") -> dict:
        self.section = {"kind": "section", "heading": heading, "paragraphs": [], "list": [], "items": [],
                        "quotes": [], "images": [], "link": None, "source": self.source}
        self.item = None
        self.blocks.append(self.section)
        return self.section

    def _in_intro(self) -> bool:
        """Before the first section or block: the subtitle, call to action and hero image are found here."""
        return self.section is None and not self.blocks

    def _current(self) -> dict:
        return self.section if self.section is not None else self._new_section("")

    def heading(self, level: int, text: str, ident: str = "") -> None:
        text = tidy(text)
        if not text:
            return
        if slug(ident):
            self.heading_ids.setdefault(text, slug(ident))
        if level <= 1 and not self.title:
            self.title = text
            return
        if level <= 2 or self.section is None or self.section.get("kind") != "section":
            self._new_section(text)
            return
        self.item = {"title": text, "text": "", "list": [], "image": None}
        self.section["items"].append(self.item)

    def paragraph(self, text: str) -> None:
        text = tidy(text)
        if not text:
            return
        if self._in_intro() and not self.subtitle:
            self.subtitle = text
            return
        if self.item is not None:
            self.item["text"] = f"{self.item['text']} {text}".strip()
            return
        self._current()["paragraphs"].append(text)

    def link(self, text: str, href: str) -> None:
        """A paragraph or button that is only a link: the intro's call to action, or a section's link."""
        text, href = tidy(text), safe_href(href)
        if not text:
            return
        if not href:
            self.paragraph(text)
            return
        if self._in_intro() and self.cta is None:
            self.cta = {"text": text, "href": href}
            return
        section = self._current()
        if section.get("link") is None:
            section["link"] = {"text": text, "href": href}
        else:
            section["paragraphs"].append(text)

    def bullet_list(self, entries: list[str]) -> None:
        entries = [tidy(entry) for entry in entries if tidy(entry)]
        if not entries:
            return
        if self.item is not None:
            self.item["list"].extend(entries)
            return
        self._current()["list"].extend(entries)

    def quote(self, text: str, cite: str = "") -> None:
        text, cite = tidy(text).strip("\"“”"), tidy(cite).lstrip("—–- ").strip()
        if not text:
            return
        if not cite:
            match = re.match(r"^(.*?)[\"”]?\s+[—–]\s*([^—–]{2,60})$", text)
            if match:
                text, cite = match.group(1).strip().strip("\"“”"), match.group(2).strip()
        self.item = None
        self._current()["quotes"].append({"text": text, "cite": cite})

    def image(self, src: str, alt: str = "", base: str | None = None) -> None:
        found = self.resolve_image(src, base)
        if not found:
            return
        picture = {"src": found, "alt": tidy(alt) or pretty(PurePosixPath(found).name)}
        if self._in_intro() and self.hero_image is None:
            self.hero_image = picture
            return
        if self.item is not None and self.item.get("image") is None:
            self.item["image"] = picture
            return
        self._current()["images"].append(picture)

    def resolve_image(self, src: str, base: str | None = None) -> str:
        """A content-relative image path (recorded as used) or a safe absolute URL, or "" to drop it."""
        base = self.base if base is None else base
        value = str(src or "").strip()
        if not value or value.lower().startswith(("data:", "javascript:")):
            return ""
        if value.lower().startswith(("http://", "https://")):
            return value
        rel = PurePosixPath(base) / value.split("?")[0].split("#")[0].replace("\\", "/")
        parts = []
        for part in rel.parts:
            if part == "..":
                if not parts:
                    return ""
                parts.pop()
            elif part not in (".", ""):
                parts.append(part)
        path = "/".join(parts)
        if Path(path).suffix.lower() not in IMAGE_KINDS:
            return ""
        self.references.add(path)
        return path

    def _claim_heading(self) -> str:
        """A block that follows a section with only a heading takes over that heading (the empty section goes)."""
        section = self.section
        if (section is not None and section.get("kind") == "section" and section["heading"]
                and not any(section[key] for key in ("paragraphs", "list", "items", "quotes", "images"))
                and not section["link"] and self.blocks and self.blocks[-1] is section):
            self.blocks.pop()
            self.section = None
            return section["heading"]
        return ""

    def add_block(self, block: dict) -> None:
        heading = self._claim_heading()
        if heading and not block.get("heading"):
            block["heading"] = heading
        block.setdefault("heading", "")
        block["source"] = self.source
        self.blocks.append(block)
        self.section, self.item = None, None

    def table(self, caption: str, columns: list[str], rows: list[list[str]]) -> None:
        columns = [tidy(column) or f"Column {number}" for number, column in enumerate(columns, 1)]
        rows = [[tidy(cell) for cell in row] + [""] * (len(columns) - len(row)) for row in rows if any(tidy(c) for c in row)]
        rows = [row[:len(columns)] for row in rows]
        if not columns or not rows:
            return
        numeric = []
        for index in range(len(columns)):
            values = [row[index] for row in rows if row[index]]
            numeric.append(bool(values) and all(number_of(value) is not None for value in values))
        self.add_block({
            "kind": "table", "heading": tidy(caption),
            "columns": [{"name": name, "numeric": numeric[index]} for index, name in enumerate(columns)],
            "rows": [{"cells": [{"text": cell, "number": number_of(cell) if numeric[index] else None}
                                for index, cell in enumerate(row)]} for row in rows],
            "numeric": any(numeric),
        })

    def records(self, heading: str, rows: list[dict], intro: str = "") -> bool:
        """Records (products with prices, or articles) from rows of named fields; False if they are neither."""
        def pick(row: dict, role: str) -> str:
            lowered = {str(key).strip().lower().replace(" ", "_"): value for key, value in row.items()}
            for name in FIELD_NAMES[role]:
                if name in lowered and lowered[name] not in (None, ""):
                    value = lowered[name]
                    return tidy(", ".join(map(str, value)) if isinstance(value, list) else value)
            return ""
        made = []
        for row in rows:
            if not isinstance(row, dict):
                return False
            title = pick(row, "title")
            if not title:
                return False
            price_text = pick(row, "price")
            display, number = parse_price(price_text) if price_text else ("", None)
            if price_text and number is None:
                number = number_of(price_text)
                display = price_text if number is not None else ""
            image = pick(row, "image")
            lowered = {str(key).strip().lower(): value for key, value in row.items()}
            meta = [tidy(lowered[name]) for name in FIELD_NAMES["meta"] if lowered.get(name) not in (None, "")]
            link = safe_href(pick(row, "link"))
            made.append({"title": title, "text": pick(row, "text"), "price": display, "price_value": number,
                         "image": ({"src": self.resolve_image(image), "alt": title} if image and self.resolve_image(image)
                                   else None),
                         "category": pick(row, "category"), "meta": " · ".join(meta), "link": link})
        if not made:
            return False
        priced = sum(1 for record in made if record["price_value"] is not None)
        texted = sum(1 for record in made if record["text"])
        if priced * 2 >= len(made):
            subtype = "products"
        elif texted * 2 >= len(made):
            subtype = "articles"
        else:
            return False
        categories = sorted({record["category"] for record in made if record["category"]})
        self.add_block({"kind": "records", "heading": tidy(heading), "intro": tidy(intro), "subtype": subtype,
                        "records": made, "categories": categories})
        return True

    def stats(self, heading: str, pairs: list[tuple[str, str]]) -> None:
        pairs = [(tidy(label), tidy(value)) for label, value in pairs if tidy(label) and tidy(value)]
        if pairs:
            self.add_block({"kind": "stats", "heading": tidy(heading),
                            "stats": [{"label": label, "value": value} for label, value in pairs]})

    def form(self, heading: str, intro: str, fields: list[dict], submit: str) -> None:
        if fields:
            self.add_block({"kind": "form", "heading": tidy(heading), "intro": tidy(intro), "fields": fields,
                            "submit": tidy(submit) or "Send"})

    # --- the result -------------------------------------------------------------------------------
    def finish(self, fallback_title: str, split_untitled: int = 0) -> dict:
        """The content model. split_untitled (from the page type's profile, for example 2 on a storybook) cuts a
        section with no heading and only paragraphs into sections of that many paragraphs: one page each."""
        blocks = []
        for block in self.blocks:
            if block["kind"] == "section":
                block = self._section_as_data(block)
                if block is None:
                    continue
            blocks.extend(block if isinstance(block, list) else [block])
        if split_untitled and split_untitled > 0:
            cut = []
            for block in blocks:
                plain = (block["kind"] == "section" and not block.get("heading") and not block.get("list")
                         and not block.get("items") and not block.get("quotes") and not block.get("images")
                         and not block.get("link"))
                paragraphs = block.get("paragraphs") or []
                if plain and len(paragraphs) > split_untitled:
                    cut += [{**block, "paragraphs": paragraphs[start:start + split_untitled]}
                            for start in range(0, len(paragraphs), split_untitled)]
                else:
                    cut.append(block)
            blocks = cut
        anchors = set()
        for number, block in enumerate(blocks, 1):
            block["id"] = f"b{number}"
            heading = block.get("heading") or ""
            base = self.heading_ids.get(heading) or slug(heading) or f"{block['kind']}-{number}"
            if base.startswith("np-"):   # ids starting np- belong to the page builder's own elements
                base = f"s-{base}"
            anchor, count = base, 2
            while anchor in anchors:
                anchor, count = f"{base}-{count}", count + 1
            anchors.add(anchor)
            block["anchor"] = anchor
        colours = [colour for colour, _ in sorted(self.colours.items(), key=lambda pair: (-pair[1], pair[0]))][:6]
        fonts = [font for font, _ in sorted(self.fonts.items(), key=lambda pair: (-pair[1], pair[0]))][:4]
        return {"title": self.title or fallback_title, "subtitle": self.subtitle, "cta": self.cta,
                "hero_image": self.hero_image, "nav": self.nav, "footer": self.footer, "lang": self.lang or "en",
                "colours": colours, "fonts": fonts, "blocks": blocks}

    def _section_as_data(self, section: dict):
        """A section of priced items becomes product records; a list of "Label: number" lines becomes stats."""
        has_text = any(section[key] for key in ("paragraphs", "items", "quotes", "images")) or section["link"]
        if not has_text and not section["list"]:
            return None if not section["heading"] else section
        items = section["items"]
        priced = [parse_price(f"{item['title']} {item['text']}") for item in items]
        if len(items) >= 2 and sum(1 for _, number in priced if number is not None) * 2 >= len(items):
            records = []
            for item, (display, number) in zip(items, priced):
                title, text = item["title"], item["text"]
                parts = re.split(r"\s+[—–-]\s+|\s*:\s+|\s+\|\s+", title, maxsplit=1)
                if display and len(parts) == 2 and display in parts[1]:
                    title, display = parts[0].strip(), parts[1].strip()
                elif display and display in title:
                    title = " ".join(title.replace(display, " ").split()).strip(" —–-:|·")
                elif display and display in text:
                    text = " ".join(text.replace(display, " ").split()).strip(" —–-:|·")
                text = " ".join([text, *item["list"]]).strip() if item["list"] else text
                records.append({"title": title, "text": text, "price": display, "price_value": number,
                                "image": item["image"], "category": section["heading"], "meta": "", "link": ""})
            block = {"kind": "records", "heading": section["heading"], "intro": " ".join(section["paragraphs"]),
                     "subtype": "products", "records": records,
                     "categories": [section["heading"]] if section["heading"] else [], "source": section["source"]}
            return block
        pairs = [re.match(r"^(.+?):\s*(.+)$", entry) for entry in section["list"]]
        if (len(section["list"]) >= 2 and all(pairs) and all(number_of(match.group(2)) is not None for match in pairs)
                and not items):
            stats = {"kind": "stats", "heading": section["heading"],
                     "stats": [{"label": match.group(1).strip(), "value": match.group(2).strip()} for match in pairs],
                     "source": section["source"]}
            rest = {key: section[key] for key in ("paragraphs", "quotes", "images")}
            if any(rest.values()) or section["link"]:
                section = {**section, "list": [], "heading": section["heading"]}
                stats["heading"] = ""
                return [section, stats]
            return stats
        return section


# --- HTML -----------------------------------------------------------------------------------------
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "object", "embed", "canvas", "button"}
INLINE = {"a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "dfn", "em", "i", "kbd", "mark", "q", "s", "samp",
          "small", "span", "strong", "sub", "sup", "time", "u", "var", "br", "label", "del", "ins"}
AUTO_CLOSE = {"p": {"p"}, "li": {"li"}, "tr": {"tr"}, "td": {"td", "th"}, "th": {"td", "th"}, "option": {"option"},
              "dt": {"dt", "dd"}, "dd": {"dt", "dd"}}


class Node:
    def __init__(self, tag: str, attrs: dict, parent=None):
        self.tag, self.attrs, self.parent, self.children = tag, attrs, parent, []

    def text(self) -> str:
        parts = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag == "br":
                parts.append(" ")
            elif child.tag not in SKIP and child.tag not in ("style", "script"):
                parts.append(" " + child.text() + " " if child.tag not in INLINE else child.text())
        return " ".join("".join(parts).split())

    def find_all(self, tag: str) -> list:
        found = []
        for child in self.children:
            if isinstance(child, Node):
                if child.tag == tag:
                    found.append(child)
                found.extend(child.find_all(tag))
        return found

    def first(self, tag: str):
        found = self.find_all(tag)
        return found[0] if found else None


class TreeParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {})
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        closes = AUTO_CLOSE.get(tag)
        if closes:
            for index in range(len(self.stack) - 1, 0, -1):
                open_tag = self.stack[index].tag
                if open_tag in closes:
                    del self.stack[index:]
                    break
                if open_tag in ("ul", "ol", "table", "tbody", "thead", "div", "section", "select", "dl"):
                    break
        node = Node(tag, {key.lower(): (value or "") for key, value in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag.lower(), {key.lower(): (value or "") for key, value in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def css_style(builder: ContentBuilder, text: str) -> None:
    """Count the colours and fonts a stylesheet uses (to offer the user's own colours and font)."""
    text = re.sub(r"/\*.*?\*/", "", str(text or ""), flags=re.S)
    for match in re.finditer(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", text):
        value = match.group(1).lower()
        value = "".join(ch * 2 for ch in value) if len(value) == 3 else value
        builder.colours[f"#{value}"] = builder.colours.get(f"#{value}", 0) + 1
    for match in re.finditer(r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})", text):
        value = "#" + "".join(f"{min(int(part), 255):02x}" for part in match.groups())
        builder.colours[value] = builder.colours.get(value, 0) + 1
    for match in re.finditer(r"font-family\s*:\s*([^;}{]+)", text, flags=re.I):
        first = match.group(1).split(",")[0].strip().strip("\"'")
        if first:
            builder.fonts[first] = builder.fonts.get(first, 0) + 1


def read_html(builder: ContentBuilder, text: str, base: str, read_css) -> None:
    parser = TreeParser()
    parser.feed(text)
    parser.close()
    root = parser.root
    page = root.first("html")
    if page is not None and page.attrs.get("lang") and not builder.lang:
        builder.lang = page.attrs["lang"].strip()[:12]
    head_title = root.first("title")
    for style in root.find_all("style"):
        css_style(builder, "".join(child for child in style.children if isinstance(child, str)))
    for link in root.find_all("link"):
        if "stylesheet" in link.attrs.get("rel", "").lower() and link.attrs.get("href"):
            css_style(builder, read_css(link.attrs["href"], base))
    body = root.first("body") or root
    description = next((meta.attrs.get("content", "") for meta in root.find_all("meta")
                        if meta.attrs.get("name", "").lower() == "description"), "")
    if not body.first("h1") and head_title is not None and not builder.title:
        builder.title = tidy(head_title.text())
    walker = _HtmlWalker(builder, base)
    walker.walk(body)
    if description and not builder.subtitle:
        builder.subtitle = tidy(description)


class _HtmlWalker:
    def __init__(self, builder: ContentBuilder, base: str):
        self.builder, self.base = builder, base
        self.in_header = False

    def walk(self, node: Node) -> None:
        buffer: list = []
        for child in node.children:
            if isinstance(child, Node) and child.tag == "a" and self.in_header:
                continue  # a brand or menu link in the page header is not content
            if isinstance(child, str) or (child.tag in INLINE and child.tag != "a" and not child.first("img")):
                buffer.append(child)
                continue
            if isinstance(child, Node) and child.tag == "a" and not child.find_all("img"):
                if self._text_of(buffer):
                    buffer.append(child)
                    continue
                self._flush(buffer)
                self.builder.link(child.text(), child.attrs.get("href", ""))
                continue
            self._flush(buffer)
            self.element(child)
        self._flush(buffer)

    @staticmethod
    def _text_of(parts: list) -> str:
        return " ".join((part if isinstance(part, str) else part.text()) for part in parts).strip()

    def _flush(self, buffer: list) -> None:
        text = tidy(self._text_of(buffer))
        buffer.clear()
        if text:
            self.builder.paragraph(text)

    def element(self, node: Node) -> None:
        tag, builder = node.tag, self.builder
        if tag in SKIP or tag in ("head", "title", "meta", "link"):
            return
        if tag == "nav":
            if not builder.nav:
                builder.nav = [{"text": tidy(a.text()), "href": safe_href(a.attrs.get("href", ""))}
                               for a in node.find_all("a") if tidy(a.text())][:8]
            return
        if tag == "footer":
            builder.footer = builder.footer or tidy(node.text())[:300]
            return
        if tag == "header":
            self.in_header = True
            try:
                self.walk(node)
            finally:
                self.in_header = False
            return
        if re.fullmatch(r"h[1-6]", tag):
            builder.heading(int(tag[1]), node.text(), node.attrs.get("id") or "")
            return
        if tag == "p":
            links = node.find_all("a")
            for picture in node.find_all("img"):
                builder.image(picture.attrs.get("src", ""), picture.attrs.get("alt", ""), self.base)
            text = tidy(node.text())
            if len(links) == 1 and tidy(links[0].text()) == text and text:
                builder.link(text, links[0].attrs.get("href", ""))
            else:
                builder.paragraph(text)
            return
        if tag in ("ul", "ol"):
            entries = [li.text() for li in node.children if isinstance(li, Node) and li.tag == "li"]
            builder.bullet_list(entries)
            return
        if tag == "blockquote":
            cite_node = node.first("cite") or node.first("footer")
            cite = tidy(cite_node.text()) if cite_node is not None else ""
            text = tidy(node.text())
            if cite and text.endswith(cite):
                text = text[: -len(cite)].strip(" —–-")
            builder.quote(text, cite)
            return
        if tag == "img":
            builder.image(node.attrs.get("src", ""), node.attrs.get("alt", ""), self.base)
            return
        if tag == "figure":
            picture = node.first("img")
            caption = node.first("figcaption")
            if picture is not None:
                builder.image(picture.attrs.get("src", ""),
                              picture.attrs.get("alt", "") or (caption.text() if caption is not None else ""), self.base)
            return
        if tag == "table":
            self.table(node)
            return
        if tag == "form":
            self.form(node)
            return
        if tag in ("dl",):
            terms = [child for child in node.children if isinstance(child, Node) and child.tag in ("dt", "dd")]
            pairs, label = [], ""
            for child in terms:
                if child.tag == "dt":
                    label = child.text()
                elif label:
                    pairs.append((label, child.text()))
                    label = ""
            if pairs and all(number_of(value) is not None for _, value in pairs):
                builder.stats("", pairs)
            else:
                builder.bullet_list([f"{a}: {b}" for a, b in pairs])
            return
        self.walk(node)

    def table(self, node: Node) -> None:
        caption = node.first("caption")
        rows = [tr for tr in node.find_all("tr")]
        if not rows:
            return
        head = [cell.text() for cell in rows[0].children if isinstance(cell, Node) and cell.tag in ("th", "td")]
        body = [[cell.text() for cell in tr.children if isinstance(cell, Node) and cell.tag in ("th", "td")]
                for tr in rows[1:]]
        self.builder.table(caption.text() if caption is not None else "", head, body)

    def form(self, node: Node) -> None:
        labels = {label.attrs.get("for"): tidy(label.text()) for label in node.find_all("label") if label.attrs.get("for")}
        fields = []
        for control in [n for n in _walk_nodes(node) if n.tag in ("input", "select", "textarea")]:
            kind = control.attrs.get("type", "text").lower() if control.tag == "input" else control.tag
            if kind in ("hidden", "submit", "button", "reset", "image", "password", "file"):
                continue
            name = control.attrs.get("name") or control.attrs.get("id") or ""
            label = labels.get(control.attrs.get("id")) or ""
            parent = control.parent
            while not label and parent is not None and parent is not node:
                if parent.tag == "label":
                    label = tidy(parent.text())
                parent = parent.parent
            label = label or control.attrs.get("placeholder") or pretty(name) or "Field"
            field = {"label": label, "name": slug(name or label) or f"field-{len(fields) + 1}",
                     "type": kind if kind in ("text", "email", "tel", "number", "date", "url", "select", "textarea",
                                              "checkbox") else "text",
                     "required": "required" in control.attrs}
            if control.tag == "select":
                field["options"] = [tidy(option.text()) for option in control.find_all("option") if tidy(option.text())]
            fields.append(field)
        submit = next((tidy(button.text()) or button.attrs.get("value", "") for button in node.find_all("button")), "")
        submit = submit or next((n.attrs.get("value", "") for n in node.find_all("input")
                                 if n.attrs.get("type", "").lower() == "submit"), "")
        legend = node.first("legend")
        self.builder.form(legend.text() if legend is not None else "", "", fields, submit)


def _walk_nodes(node: Node):
    for child in node.children:
        if isinstance(child, Node):
            yield child
            yield from _walk_nodes(child)


# --- Markdown -------------------------------------------------------------------------------------
MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
MD_LINK = re.compile(r"\[([^\]]+)\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
MD_LIST = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")


def md_inline(text: str) -> str:
    text = MD_IMAGE.sub("", text)
    text = MD_LINK.sub(lambda match: match.group(1), text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", text)
    text = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"\1", text)
    text = text.replace("`", "")
    return re.sub(r"<[^>]+>", "", text)


def read_markdown(builder: ContentBuilder, text: str, base: str) -> None:
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[0].strip() == "---":
        end = next((number for number in range(1, len(lines)) if lines[number].strip() == "---"), 0)
        lines = lines[end + 1:] if end else lines
    index, paragraph = 0, []

    def flush():
        if not paragraph:
            return
        raw = " ".join(line.strip() for line in paragraph)
        paragraph.clear()
        for match in MD_IMAGE.finditer(raw):
            builder.image(match.group(2), match.group(1), base)
        rest = MD_IMAGE.sub("", raw).strip()
        only_link = MD_LINK.fullmatch(rest)
        if only_link:
            builder.link(md_inline(only_link.group(1)), only_link.group(2))
        elif rest:
            builder.paragraph(md_inline(rest))

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped or re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
            flush()
            index += 1
            continue
        heading = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", stripped)
        if heading:
            flush()
            builder.heading(len(heading.group(1)), md_inline(heading.group(2)))
            index += 1
            continue
        if stripped.startswith("```"):
            flush()
            index += 1
            code = []
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code.append(lines[index].strip())
                index += 1
            builder.paragraph(" ".join(code))
            index += 1
            continue
        if stripped.startswith("|") and index + 1 < len(lines) and re.match(r"^\|?\s*:?-{2,}", lines[index + 1].strip()):
            flush()
            rows = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                cells = [md_inline(cell.strip()) for cell in lines[index].strip().strip("|").split("|")]
                rows.append(cells)
                index += 1
            builder.table("", rows[0], [row for row in rows[2:]])
            continue
        if stripped.startswith(">"):
            flush()
            quoted = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quoted.append(lines[index].strip()[1:].strip())
                index += 1
            cite = ""
            if len(quoted) > 1 and re.match(r"^[—–-]{1,2}\s*\S", quoted[-1]):
                cite = quoted.pop()
            builder.quote(md_inline(" ".join(quoted)), md_inline(cite))
            continue
        if MD_LIST.match(line):
            flush()
            entries = []
            while index < len(lines) and (MD_LIST.match(lines[index]) or (lines[index].startswith(("  ", "\t"))
                                                                          and lines[index].strip() and entries)):
                match = MD_LIST.match(lines[index])
                if match:
                    entries.append(match.group(1))
                else:
                    entries[-1] += " " + lines[index].strip()
                index += 1
            builder.bullet_list([md_inline(entry) for entry in entries])
            continue
        paragraph.append(line)
        index += 1
    flush()


# --- Plain text -----------------------------------------------------------------------------------
def read_text(builder: ContentBuilder, text: str) -> None:
    chunks = [chunk.strip("\n") for chunk in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if chunk.strip()]
    for number, chunk in enumerate(chunks):
        lines = [line.strip() for line in chunk.split("\n") if line.strip()]
        if all(re.match(r"^[-*•]\s+", line) for line in lines):
            builder.bullet_list([re.sub(r"^[-*•]\s+", "", line) for line in lines])
            continue
        single = len(lines) == 1 and len(lines[0]) <= 70 and not re.search(r"[.!,;]$", lines[0])
        if single and number == 0 and not builder.title:
            builder.heading(1, lines[0])
        elif single and number + 1 < len(chunks):
            builder.heading(2, lines[0])
        else:
            builder.paragraph(" ".join(lines))


# --- CSV and JSON ---------------------------------------------------------------------------------
def read_csv(builder: ContentBuilder, text: str, name: str) -> None:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [row for row in csv.reader(io.StringIO(text), dialect) if any(cell.strip() for cell in row)]
    if len(rows) < 2:
        return
    heading = pretty(name)
    named = [dict(zip(rows[0], row)) for row in rows[1:]]
    if builder.records(heading, named):
        return
    builder.table(heading, rows[0], rows[1:])


def read_json(builder: ContentBuilder, text: str, name: str, include_content: bool = True) -> None:
    data = json.loads(text)
    heading = pretty(name)
    if isinstance(data, list):
        _json_list(builder, heading, data)
        return
    if not isinstance(data, dict):
        return
    lowered = {str(key).lower(): value for key, value in data.items()}
    heading = tidy(lowered.get("heading")) or heading
    if lowered.get("title") and not builder.title:
        builder.title = tidy(lowered["title"])
    elif lowered.get("title"):
        builder.heading(2, lowered["title"])
    for key in ("subtitle", "tagline", "description", "intro"):
        if isinstance(lowered.get(key), str):
            builder.paragraph(lowered[key])
            break
    if include_content and isinstance(lowered.get("content"), str):
        read_text(builder, lowered["content"])
    if isinstance(lowered.get("nav") or lowered.get("menu"), list) and not builder.nav:
        entries = lowered.get("nav") or lowered.get("menu")
        builder.nav = [{"text": tidy(entry.get("text") or entry.get("label") or ""),
                        "href": safe_href(entry.get("href") or entry.get("url") or "")}
                       if isinstance(entry, dict) else {"text": tidy(entry), "href": ""} for entry in entries][:8]
    if isinstance(lowered.get("stats"), dict):
        builder.stats(heading if not builder.blocks else "", list(lowered["stats"].items()))
    elif isinstance(lowered.get("stats"), list):
        builder.stats("", [(entry.get("label", ""), entry.get("value", "")) for entry in lowered["stats"]
                           if isinstance(entry, dict)])
    for entry in lowered.get("sections") or []:
        if not isinstance(entry, dict):
            continue
        builder.heading(2, entry.get("heading") or entry.get("title") or "")
        body = entry.get("paragraphs") or entry.get("text") or entry.get("body") or []
        for paragraph in [body] if isinstance(body, str) else body:
            builder.paragraph(paragraph)
        for item in entry.get("items") or []:
            if isinstance(item, dict):
                builder.heading(3, item.get("title") or item.get("question") or "")
                builder.paragraph(item.get("text") or item.get("answer") or "")
        if entry.get("image"):
            builder.image(entry["image"], entry.get("alt", ""))
        if isinstance(entry.get("link"), dict):
            builder.link(entry["link"].get("text", ""), entry["link"].get("href", ""))
    for key in ("products", "items", "articles", "posts", "records", "stories"):
        if isinstance(lowered.get(key), list):
            _json_list(builder, heading if lowered.get("heading") or key in ("items", "records") else pretty(key),
                       lowered[key])
    quotes = lowered.get("testimonials") or lowered.get("quotes") or lowered.get("reviews")
    if isinstance(quotes, list):
        builder.heading(2, "Testimonials" if "testimonials" in lowered else "Reviews" if "reviews" in lowered else "Quotes")
        for entry in quotes:
            if isinstance(entry, dict):
                builder.quote(entry.get("text") or entry.get("quote") or "",
                              entry.get("author") or entry.get("cite") or entry.get("name") or "")
            elif isinstance(entry, str):
                builder.quote(entry)
    faq = lowered.get("faq") or lowered.get("questions")
    if isinstance(faq, list):
        builder.heading(2, "Questions")
        for entry in faq:
            if isinstance(entry, dict):
                builder.heading(3, entry.get("question") or entry.get("q") or "")
                builder.paragraph(entry.get("answer") or entry.get("a") or "")
    form = lowered.get("form")
    if isinstance(form, dict):
        fields = []
        for number, field in enumerate(form.get("fields") or [], 1):
            if isinstance(field, str):
                field = {"label": field}
            if not isinstance(field, dict) or not tidy(field.get("label")):
                continue
            kind = str(field.get("type") or "text").lower()
            made = {"label": tidy(field["label"]), "name": slug(field.get("name") or field["label"]) or f"field-{number}",
                    "type": kind if kind in ("text", "email", "tel", "number", "date", "url", "select", "textarea",
                                             "checkbox") else "text",
                    "required": bool(field.get("required"))}
            if made["type"] == "select":
                made["options"] = [tidy(option) for option in field.get("options") or [] if tidy(option)]
            fields.append(made)
        builder.form(form.get("heading") or form.get("title") or "", form.get("intro") or "", fields,
                     form.get("submit") or "")


def _json_list(builder: ContentBuilder, heading: str, entries: list) -> None:
    rows = [entry for entry in entries if isinstance(entry, dict)]
    if not rows:
        strings = [tidy(entry) for entry in entries if isinstance(entry, (str, int, float))]
        if strings:
            builder.heading(2, heading)
            builder.bullet_list(strings)
        return
    if builder.records(heading, rows):
        return
    columns = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    builder.table(heading, [pretty(str(column)) for column in columns],
                  [[tidy(row.get(column, "")) for column in columns] for row in rows])
