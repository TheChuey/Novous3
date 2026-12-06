"""HTML components: build the page's HTML from the design spec, the content model and the component library.

build_structure() writes design/structure.html: the document shell of the spec's layout
(assets/semantic-html/layouts/<layout>.html) with its landmarks, a skip link, the planned stylesheet and script
links, and a marker <!-- region:NAME --> where each region's components go.
build_components() renders every placement of the spec from assets/components/<component>.html with its content,
puts each region's components at its marker, copies the pictures the page shows to site/images/ and writes
site/index.html.

Every text of the content is escaped by the template engine (_mustache.py); no agent writes HTML. Commands run
in the skill's output/ working folder (a copy of the project) and print "RESULT: PASS <command>: ..." or
"RESULT: BLOCKED <command>: ..." first, and never raise. Standard library only.
"""
import json
import os
import re
from pathlib import Path, PurePosixPath

import _mustache as mustache

SPEC = "design/spec.json"
CONTENT = "design/content.json"
STRUCTURE = "design/structure.html"
PAGE = "site/index.html"
MARKER = re.compile(r"<!-- region:([a-z][a-z0-9-]*) -->")
LANDMARKS = (("header", "header"), ("nav", "nav"), ("aside", "aside"), ("main", "main"), ("footer", "footer"))
AUTOCOMPLETE = {"email": "email", "tel": "tel", "url": "url"}
WIDE_LINKS, WIDE_TEXT = 5, 72   # more header links, or more letters, than fit beside the brand: they take their own row


class Refused(Exception):
    """A file of the project that holds other content, and overwrite was not "yes"."""


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _assets() -> Path:
    skill = os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1]
    return Path(skill) / "assets"


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Refused as exc:
        ok, summary, lines = False, str(exc), []
    except mustache.TemplateError as exc:
        ok, summary, lines = False, f"the component library has a broken template: {exc}", []
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _partial(name: str) -> str:
    for folder in ("components", "semantic-html"):
        path = _assets() / folder / f"_{name}.html"
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise mustache.TemplateError(f"the template uses the partial {name!r}, which does not exist")


def _load(folder: Path):
    """(spec, content, problem)."""
    for rel, step in ((SPEC, "plan_layout"), (CONTENT, "analyze_content")):
        if not (folder / rel).is_file():
            return None, None, f"there is no {rel}; run {step} first"
    spec, content = _read(folder / SPEC), _read(folder / CONTENT)
    if spec.get("page_type") != content.get("page_type"):
        return None, None, ("the design spec and the content model are for different page types; run plan_layout "
                            "again")
    return spec, content, ""


def _state(path: Path, data: bytes, replace: bool, what: str) -> str:
    """written, unchanged or replaced; raises Refused when the file holds other content and replace is off."""
    if not path.is_file():
        return "written"
    if path.read_bytes() == data:
        return "unchanged"
    if not replace:
        raise Refused(f"{what} already holds other content; use a new project folder, or pass overwrite \"yes\"")
    return "replaced"


def _yes(value) -> bool:
    return str(value or "").strip().lower() == "yes"


# --- numbers ---------------------------------------------------------------------------------------------------
def _like(samples: list[str], value: float) -> str:
    """value written the way the column's cells are: the same currency sign or unit, decimals and separators."""
    sample = next((text for text in samples if re.search(r"\d", text)), "")
    before = re.match(r"^[^\d\-+.]*", sample).group(0).strip()
    after = re.search(r"[^\d.,]*$", sample).group(0).strip()
    decimals = max((len(match.group(1)) for text in samples for match in [re.search(r"\.(\d+)", text)] if match),
                   default=0)
    grouped = any(re.search(r"\d,\d{3}", text) for text in samples) or abs(value) >= 10000
    number = f"{value:,.{decimals}f}" if grouped else f"{value:.{decimals}f}"
    return f"{before}{number}{'' if not after else after if after == '%' else ' ' + after}"


# --- the views: what each component template is filled with ---------------------------------------------------
class Views:
    def __init__(self, spec: dict, content: dict, pictures: "Pictures"):
        self.spec, self.content, self.pictures = spec, content, pictures
        self.blocks = {block["id"]: block for block in content["blocks"]}
        self.placed = {placement["component"] for placement in spec["placements"]}
        self.anchors = {block["anchor"] for block in content["blocks"]}
        self.first_form = next((block["anchor"] for block in content["blocks"] if block["kind"] == "form"), "")

    # links and pictures
    def href(self, href: str) -> str:
        if href.startswith("#") and href[1:] not in self.anchors | {"np-main", "np-top"}:
            return f"#{self.first_form or 'np-main'}"
        return href

    def link(self, link):
        if not link or not link.get("text"):
            return None
        return {"text": link["text"], "href": self.href(link["href"]) if link.get("href") else ""}

    def nav(self) -> list[dict]:
        return [{"text": entry["text"], "href": self.href(entry["href"])} for entry in self.spec["nav"]]

    def pic(self, image, caption: str = ""):
        if not image or not image.get("src"):
            return None
        return {"src": self.pictures.use(image["src"]), "alt": image.get("alt") or "", "caption": caption}

    # parts of a section
    def item(self, item: dict) -> dict:
        return {"title": item["title"], "text": item.get("text") or "", "list": item.get("list") or [],
                "has_list": bool(item.get("list")), "image": self.pic(item.get("image"))}

    def extras(self, block: dict, shown: tuple, images=None) -> dict:
        images = block.get("images") or [] if images is None else images
        pictures = [self.pic(image, image.get("alt", "")) for image in images] if "images" not in shown else []
        return {"has_list": bool(block.get("list")) and "list" not in shown,
                "list": block.get("list") or [] if "list" not in shown else [],
                "quotes": block.get("quotes") or [] if "quotes" not in shown else [],
                "has_images": bool(pictures), "images": pictures,
                "link": self.link(block.get("link")) if "link" not in shown else None}

    def section(self, placement: dict, block: dict, shown=("paragraphs", "items"), images=None) -> dict:
        return {"component": placement["component"], "anchor": block["anchor"], "heading": block.get("heading") or "",
                "paragraphs": block.get("paragraphs") or [] if "paragraphs" in shown else [],
                "items": [self.item(item) for item in block.get("items") or []] if "items" in shown else [],
                "extras": self.extras(block, shown, images)}

    # chrome
    def site_header(self, placement, block):
        links = self.nav()
        sidebar = "sidebar-nav" in self.placed
        wide = len(links) > WIDE_LINKS or sum(len(link["text"]) for link in links) > WIDE_TEXT
        return {"brand": self.content["title"], "links": links, "header_nav": bool(links) and not sidebar, "wide": wide,
                "menu": sidebar or bool(links), "menu_target": "np-sidebar" if sidebar else "np-nav",
                "cart": "cart-drawer" in self.placed}

    def sidebar_nav(self, placement, block):
        return {"brand": self.content["title"], "links": self.nav()}

    def site_footer(self, placement, block):
        links = self.nav()
        return {"brand": self.content["title"], "text": self.content.get("footer") or "", "links": links,
                "has_links": bool(links)}

    # the title and intro
    def intro(self, placement, block):
        return {"title": self.content["title"], "subtitle": self.content.get("subtitle") or "",
                "cta": self.link(self.content.get("cta")), "image": self.pic(self.content.get("hero_image"))}

    hero = masthead = cover = page_title = intro

    # sections
    def content_section(self, placement, block):
        return self.section(placement, block)

    def feature_grid(self, placement, block):
        return self.section(placement, block)

    def activity_list(self, placement, block):
        return {**self.section(placement, block, ("paragraphs", "items", "list")), "events": block.get("list") or []}

    def testimonial_list(self, placement, block):
        return {**self.section(placement, block, ("paragraphs", "items", "quotes")), "quotes": block.get("quotes") or []}

    def cta_band(self, placement, block):
        return {**self.section(placement, block, ("paragraphs", "items", "link")), "action": self.link(block.get("link"))}

    def featured_story(self, placement, block):
        images = block.get("images") or []
        paragraphs = block.get("paragraphs") or []
        view = self.section(placement, block, images=images[1:])
        view.update({"lead_image": self.pic(images[0]) if images else None,
                     "standfirst": paragraphs[0] if paragraphs else "", "paragraphs": paragraphs[1:]})
        return view

    def chapter(self, placement, block):
        images = block.get("images") or []
        return {**self.section(placement, block, images=images[1:]), "art": self.pic(images[0]) if images else None}

    def faq(self, placement, block):
        view = self.section(placement, block)
        for number, item in enumerate(view["items"], 1):
            item.update({"button_id": f"{block['anchor']}-q{number}", "panel_id": f"{block['anchor']}-a{number}"})
        return view

    def tabs(self, placement, block):
        view = self.section(placement, block)
        for number, item in enumerate(view["items"], 1):
            item.update({"tab_id": f"{block['anchor']}-tab{number}", "panel_id": f"{block['anchor']}-panel{number}",
                         "selected": "true" if number == 1 else "false", "tabindex": "0" if number == 1 else "-1"})
        view["label"] = block.get("heading") or "Sections"
        return view

    # tables and numbers
    def data_table(self, placement, block):
        columns = block["columns"]
        rows = [{"cells": [{"text": cell["text"], "numeric": columns[index]["numeric"],
                            "value": "" if cell.get("number") is None else repr(cell["number"])}
                           for index, cell in enumerate(row["cells"])]} for row in block["rows"]]
        return {"component": "data-table", "anchor": block["anchor"], "heading": block.get("heading") or "",
                "label": block.get("heading") or "Table", "filter": bool((placement.get("options") or {}).get("filter")),
                "columns": [{"index": str(index), "name": column["name"], "numeric": column["numeric"]}
                            for index, column in enumerate(columns)],
                "rows": rows}

    def _value_columns(self, block):
        columns = block["columns"]
        label = next((index for index, column in enumerate(columns) if not column["numeric"]), 0)
        values = [index for index, column in enumerate(columns) if column["numeric"] and index != label]
        return label, values

    def bar_list(self, placement, block):
        label, values = self._value_columns(block)
        if not values:
            return None
        column = values[0]
        numbers = [row["cells"][column].get("number") or 0 for row in block["rows"]]
        top = max([abs(number) for number in numbers] + [0]) or 1
        bars = [{"label": row["cells"][label]["text"], "value": row["cells"][column]["text"],
                 "percent": f"{max(number, 0) / top * 100:.1f}"} for row, number in zip(block["rows"], numbers)]
        name = block["columns"][column]["name"]
        return {"component": "bar-list", "anchor": f"{block['anchor']}-bars",
                "heading": f"{name} by {block['columns'][label]['name'].lower()}", "bars": bars}

    def stat_cards(self, placement, block):
        if block["kind"] == "stats":
            return {"component": "stat-cards", "anchor": block["anchor"], "heading": block.get("heading") or "",
                    "cards": block["stats"]}
        _, values = self._value_columns(block)
        cards = []
        for column in values[:4]:
            texts = [row["cells"][column]["text"] for row in block["rows"]]
            numbers = [row["cells"][column]["number"] for row in block["rows"] if row["cells"][column].get("number") is not None]
            name = block["columns"][column]["name"]
            if any(text.strip().endswith("%") for text in texts):
                cards.append({"label": f"Average {name.lower()}", "value": _like(texts, sum(numbers) / max(len(numbers), 1))})
            else:
                cards.append({"label": f"Total {name.lower()}", "value": _like(texts, sum(numbers))})
        heading = block.get("heading") or ""
        return {"component": "stat-cards", "anchor": f"{block['anchor']}-totals",
                "heading": f"{heading} at a glance" if heading else "At a glance", "cards": cards}

    # records
    def records(self, placement, block, **extra):
        records = []
        for number, record in enumerate(block["records"], 1):
            records.append({"title": record["title"], "text": record.get("text") or "", "price": record.get("price") or "",
                            "category": record.get("category") or "", "meta": record.get("meta") or "",
                            "link": record.get("link") or "", "image": self.pic(record.get("image")),
                            "key": f"{block['anchor']}-{number}", "initial": record["title"][:1].upper(),
                            "price_value": "" if record.get("price_value") is None else f"{record['price_value']:.2f}",
                            "buyable": record.get("price_value") is not None, "featured": False, "choose": None})
        return {"component": placement["component"], "anchor": block["anchor"], "heading": block.get("heading") or "",
                "intro": block.get("intro") or "", "records": records, **extra}

    def article_grid(self, placement, block):
        return self.records(placement, block)

    def product_grid(self, placement, block):
        return self.records(placement, block)

    def pricing_table(self, placement, block):
        view = self.records(placement, block)
        target = f"#{self.first_form}" if self.first_form else (self.href(self.content["cta"]["href"])
                                                                 if (self.content.get("cta") or {}).get("href") else "")
        for number, record in enumerate(view["records"]):
            record["featured"] = len(view["records"]) >= 3 and number == len(view["records"]) // 2
            record["choose"] = {"text": f"Choose {record['title']}", "href": target} if target else None
        return view

    def category_bar(self, placement, block):
        return {"anchor": block["anchor"], "categories": block.get("categories") or []}

    def cart_drawer(self, placement, block):
        sample = next((record["price"] for record in block["records"] if record.get("price")), "")
        before = re.match(r"^[^\d\-+.]*", sample).group(0).strip() if sample else ""
        after = re.search(r"[^\d.,]*$", sample).group(0).strip() if sample and not before else ""
        after = after if len(after) <= 3 else ""
        return {"before": before, "after": after, "zero": f"{before}0.00{(' ' + after) if after else ''}"}

    # forms and pictures
    def form_panel(self, placement, block):
        fields = []
        for field in block["fields"]:
            kind = field.get("type") or "text"
            fields.append({"id": f"{block['anchor']}-{field['name']}", "name": field["name"], "label": field["label"],
                           "type": kind, "required": bool(field.get("required")),
                           "is_check": kind == "checkbox", "is_select": kind == "select",
                           "is_textarea": kind == "textarea", "is_input": kind not in ("checkbox", "select", "textarea"),
                           "choices": field.get("options") or [], "autocomplete": AUTOCOMPLETE.get(kind, "")})
        return {"component": "form-panel", "anchor": block["anchor"], "heading": block.get("heading") or "",
                "intro": block.get("intro") or "", "fields": fields, "submit": block.get("submit") or "Send"}

    def gallery(self, placement, block):
        return {"component": "gallery", "anchor": block["anchor"], "heading": block.get("heading") or "",
                "images": [self.pic(image, image.get("alt", "")) for image in block.get("images") or []]}

    def view(self, placement: dict):
        block = self.blocks.get(placement["block"]) if placement.get("block") not in (None, "intro") else None
        if placement.get("block") not in (None, "intro") and block is None:
            raise ValueError(f"the spec places {placement['component']} with block {placement['block']}, which the "
                             "content model does not have; run plan_layout again")
        maker = getattr(self, placement["component"].replace("-", "_"), None)
        if maker is None:
            raise ValueError(f"this skill cannot build the component {placement['component']!r} yet")
        return maker(placement, block)


class Pictures:
    """The pictures the page shows: each content picture is copied from the project's content/ snapshot to
    site/images/, under its own name (with its folder's name in front when two pictures share a name)."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.names: dict[str, str] = {}
        self.missing: list[str] = []

    def use(self, src: str) -> str:
        if src.lower().startswith(("http://", "https://")):
            return src
        if src not in self.names:
            path = PurePosixPath(src)
            name = path.name
            if name in self.names.values():
                name = f"{path.parent.name}-{name}" if path.parent.name else f"{len(self.names)}-{name}"
            self.names[src] = name
            if not (self.folder / "content" / src).is_file():
                self.missing.append(src)
        return f"images/{self.names[src]}"


# --- commands ---------------------------------------------------------------------------------------------------
def build_structure(overwrite="no"):
    """Write design/structure.html: the page shell of the spec's layout, with a marker for each region."""
    def work():
        folder = _output()
        spec, content, problem = _load(folder)
        if problem:
            return False, problem, []
        layout = spec["layout"]["name"]
        shell = _assets() / "semantic-html" / "layouts" / f"{layout}.html"
        if not shell.is_file():
            return False, f"the component library has no shell for the {layout} layout", []
        used = {placement["region"] for placement in spec["placements"]}
        description = content.get("subtitle") or f"{content['title']}: a {spec['name'].lower()} page"
        view = {"lang": spec.get("lang") or "en", "title": spec["title"], "description": description,
                "page_type": spec["page_type"], "layout": layout, "css": spec["files"]["css"], "js": spec["files"]["js"],
                "has": {region: region in used for region in spec["layout"]["regions"]}}
        text = mustache.render(shell.read_text(encoding="utf-8"), view, _partial)
        markers = MARKER.findall(text)
        twice = sorted({region for region in markers if markers.count(region) > 1})
        if twice:
            return False, f"the {layout} shell marks the {twice[0]} region twice", []
        missing = [region for region in spec["layout"]["regions"] if region in used and region not in markers]
        if missing:
            return False, f"the {layout} shell has no place for the {missing[0]} region", []
        state = _state(folder / STRUCTURE, text.encode("utf-8"), _yes(overwrite), STRUCTURE)
        if state != "unchanged":
            (folder / STRUCTURE).parent.mkdir(parents=True, exist_ok=True)
            (folder / STRUCTURE).write_bytes(text.encode("utf-8"))
        landmarks = [name for tag, name in LANDMARKS if re.search(rf"<{tag}[\s>]", text)]
        lines = [f"{STRUCTURE}: {state}", f"landmarks: skip link, {', '.join(landmarks)}",
                 f"regions marked: {', '.join(markers)}",
                 f"stylesheets: {', '.join(spec['files']['css'])}", f"scripts: {', '.join(spec['files']['js'])}"]
        summary = (f"page structure for the {layout} layout: {len(markers)} regions marked ({', '.join(markers)}), "
                   f"{len(spec['files']['css'])} stylesheets and {len(spec['files']['js'])} scripts linked")
        return True, summary, lines

    return _report("build_structure", work)


def build_components(overwrite="no"):
    """Fill design/structure.html with the spec's components and the content, and write site/index.html."""
    def work():
        folder = _output()
        spec, content, problem = _load(folder)
        if problem:
            return False, problem, []
        if not (folder / STRUCTURE).is_file():
            return False, f"there is no {STRUCTURE}; run build_structure first", []
        shell = (folder / STRUCTURE).read_text(encoding="utf-8")
        markers = MARKER.findall(shell)
        missing = sorted({placement["region"] for placement in spec["placements"]} - set(markers))
        if missing:
            return False, (f"{STRUCTURE} has no <!-- region:{missing[0]} --> marker; run build_structure again with "
                           "overwrite \"yes\""), []
        pictures = Pictures(folder)
        views = Views(spec, content, pictures)
        library = _assets() / "components"
        regions: dict[str, list[str]] = {region: [] for region in markers}
        built = {region: [] for region in markers}
        for placement in spec["placements"]:
            template = library / f"{placement['component']}.html"
            if not template.is_file():
                return False, f"the component library has no template for {placement['component']}", []
            view = views.view(placement)
            if view is None:
                continue
            regions[placement["region"]].append(
                mustache.render(template.read_text(encoding="utf-8"), view, _partial).strip())
            built[placement["region"]].append(placement["component"])
        if pictures.missing:
            return False, (f"the picture content/{pictures.missing[0]} is not in the project; run analyze_content "
                           "again"), []
        page = MARKER.sub(lambda match: "\n".join(regions.get(match.group(1), [])), shell)
        page = re.sub(r"\n{3,}", "\n\n", page)
        if "{{" in page or "}}" in page:
            return False, "a template left an unfilled {{slot}} in the page", []
        replace = _yes(overwrite)
        copies = []
        for src, name in pictures.names.items():
            data = (folder / "content" / src).read_bytes()
            target = folder / "site" / "images" / name
            copies.append((target, data, _state(target, data, replace, f"site/images/{name}")))
        state = _state(folder / PAGE, page.encode("utf-8"), replace, PAGE)
        for target, data, picture_state in copies:
            if picture_state != "unchanged":
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        if state != "unchanged":
            (folder / PAGE).parent.mkdir(parents=True, exist_ok=True)
            (folder / PAGE).write_bytes(page.encode("utf-8"))
        copied = sum(1 for _, _, picture_state in copies if picture_state != "unchanged")
        lines = [f"{PAGE}: {state}"]
        lines += [f"{region}: {', '.join(names)}" for region, names in built.items() if names]
        lines.append(f"site/images/: {len(copies)} picture{'s' if len(copies) != 1 else ''} "
                     f"({copied} copied, {len(copies) - copied} unchanged)" if copies else "site/images/: no pictures")
        count = sum(len(names) for names in built.values())
        summary = (f"{count} components built into {PAGE} for the {spec['page_type']} page "
                   f"({', '.join(region for region, names in built.items() if names)}); "
                   f"{len(copies)} picture{'s' if len(copies) != 1 else ''} in site/images/")
        return True, summary, lines

    return _report("build_components", work)
