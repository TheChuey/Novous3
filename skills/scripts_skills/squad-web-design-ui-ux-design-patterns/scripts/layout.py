"""UI/UX design patterns, step 2: plan the page (design/spec.json and the readable design/spec.md).

Reads the project's design/profile.json (the chosen design) and design/content.json (the content model), and
the skill's own patterns: assets/ui-ux-design-patterns/components.json (the component catalogue),
assets/html-architecture/outline.json and assets/css-architecture/files.json. Every content block is placed
in exactly one component by the profile's rules; derived components (bars, stat cards, a category bar, the cart)
are added next to their block. Commands run in the skill's output/ working folder (a copy of the project) and
print "RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first, and never raise. Standard library.
"""
import colorsys
import copy
import json
import os
import re
from pathlib import Path

PROFILE = "design/profile.json"
CONTENT = "design/content.json"
SPEC = "design/spec.json"
SPEC_MD = "design/spec.md"


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _assets() -> Path:
    skill = os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1]
    return Path(skill) / "assets"


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _luminance(hex_colour: str) -> float:
    value = hex_colour.lstrip("#")
    channels = [int(value[index:index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _facts(block: dict, index: int, blocks: list[dict]) -> dict:
    same = [other for other in blocks if other["kind"] == block["kind"]]
    items = block.get("items") or []
    return {
        "kind": block["kind"], "numeric": bool(block.get("numeric")), "subtype": block.get("subtype", ""),
        "items": len(items), "list": len(block.get("list") or []), "quotes": len(block.get("quotes") or []),
        "question_items": bool(items) and sum(1 for item in items if item["title"].rstrip().endswith("?")) * 2 >= len(items),
        "heading": block.get("heading") or "", "first": same[0] is block, "last": same[-1] is block,
        "link": bool(block.get("link")), "image": bool(block.get("images")),
        "categories": len(block.get("categories") or []),
    }


def _matches(when: dict, facts: dict) -> bool:
    for key, wanted in when.items():
        if key == "kind" and facts["kind"] != wanted:
            return False
        if key == "numeric" and facts["numeric"] != bool(wanted):
            return False
        if key == "subtype" and facts["subtype"] != wanted:
            return False
        if key == "items_min" and facts["items"] < wanted:
            return False
        if key == "items_max" and facts["items"] > wanted:
            return False
        if key == "list_min" and facts["list"] < wanted:
            return False
        if key == "quotes_min" and facts["quotes"] < wanted:
            return False
        if key == "question_items" and facts["question_items"] != bool(wanted):
            return False
        if key == "heading" and not re.search(str(wanted), facts["heading"], flags=re.I):
            return False
        if key in ("first", "last", "link", "image") and facts[key] != bool(wanted):
            return False
        if key == "categories_min" and facts["categories"] < wanted:
            return False
    return True


def _source_colour(colours: list[str], tokens: dict) -> tuple[dict, str]:
    """({primary, primary-contrast} from the user's own colour, or {}) and a note for people."""
    for colour in colours:
        red, green, blue = (int(colour[index:index + 2], 16) / 255 for index in (1, 3, 5))
        _, lightness, saturation = colorsys.rgb_to_hls(red, green, blue)
        if saturation < 0.3 or not 0.12 < lightness < 0.8:
            continue
        on_bg = min(contrast(colour, tokens["bg"]), contrast(colour, tokens["surface"]))
        if on_bg < 4.5:
            return {}, (f"your colour {colour} was not used: it reaches {on_bg:.1f}:1 on the page background, "
                        "and links need 4.5:1; the profile's colour is used instead")
        text = max(("#ffffff", "#111111"), key=lambda candidate: contrast(candidate, colour))
        return ({"primary": colour, "primary-contrast": text},
                f"uses your colour {colour} for buttons and links in the light theme ({on_bg:.1f}:1)")
    return {}, ""


def _source_font(fonts: list[str], safe: list[str], stacks: dict) -> tuple[str, str]:
    for font in fonts:
        if font.lower() in safe:
            return f"\"{font}\", {stacks['body']}", f"uses your font {font} for the body text"
    if fonts:
        return "", f"your font {fonts[0]} was not used: it may not be on the reader's computer"
    return "", ""


def _spec_markdown(spec: dict, content: dict, catalogue: dict) -> str:
    blocks = {block["id"]: block for block in content["blocks"]}
    lines = [f"# Design specification: {spec['title']}", "",
             f"- **Page type:** {spec['name']} (`{spec['page_type']}`)",
             f"- **Layout:** {spec['layout']['name']}: {spec['layout']['description']}",
             f"- **Content:** {'your content folder' if spec['content_source'] == 'user' else 'the starter content (sample text to replace)'}",
             "", "## Regions and components", ""]
    for region in spec["layout"]["regions"]:
        placed = [placement for placement in spec["placements"] if placement["region"] == region]
        if not placed:
            continue
        lines.append(f"### {region}")
        for placement in placed:
            block = blocks.get(placement["block"])
            what = ("the title and intro" if placement["block"] == "intro"
                    else f"block {block['id']}, {block['kind']} {block.get('heading')!r}" if block else "page chrome")
            note = " (derived)" if placement["role"] == "derived" else ""
            purpose = catalogue[placement["component"]]["purpose"]
            lines.append(f"- `{placement['component']}`{note} shows {what}: {purpose}.")
        lines.append("")
    lines += ["## Colours", "", "| Token | Light | Dark |", "| --- | --- | --- |"]
    for token in spec["tokens"]["light"]:
        if token != "shadow":
            lines.append(f"| {token} | `{spec['tokens']['light'][token]}` | `{spec['tokens']['dark'][token]}` |")
    typography = spec["typography"]
    lines += ["", "## Type", "",
              f"- Body: {spec['fonts']['body']}", f"- Headings: {spec['fonts']['heading']}",
              f"- Base size {typography['base_px']} px, scale ratio {typography['ratio']}, line height {typography['line_height']}",
              "", "## Breakpoints", "",
              ", ".join(f"{name} {width} px" for name, width in spec["breakpoints"].items()),
              "", "## Behaviours", ""]
    lines += [f"- `{name}`" for name in spec["behaviours"]]
    lines += ["", "## Files", ""] + [f"- `site/{path}`" for path in ["index.html", *spec["files"]["css"], *spec["files"]["js"]]]
    if spec["notes"]:
        lines += ["", "## Notes", ""] + [f"- {note}" for note in spec["notes"]]
    return "\n".join(lines) + "\n"


def plan_layout(overwrite="no"):
    """Plan the page: place every content block in a component and region, and settle colours, type and behaviours."""
    def work():
        folder = _output()
        for rel, step in ((PROFILE, "apply_profile"), (CONTENT, "analyze_content")):
            if not (folder / rel).is_file():
                return False, f"there is no {rel}; run {step} first", []
        profile, content = _read(folder / PROFILE), _read(folder / CONTENT)
        if content.get("page_type") != profile["page_type"]:
            return False, (f"the content was read for a {content.get('page_type')} page, but the design is for a "
                           f"{profile['page_type']} page; run analyze_content again"), []
        assets = _assets()
        catalogue = _read(assets / "ui-ux-design-patterns" / "components.json")
        outline = _read(assets / "html-architecture" / "outline.json")
        files = _read(assets / "css-architecture" / "files.json")
        regions = profile["layout"]["regions"]
        blocks = content["blocks"]
        problems, placements = [], []

        def place(component: str, region: str, block: str | None, role: str, options: dict | None = None):
            if component not in catalogue or component == "about":
                problems.append(f"the profile names the component {component!r}, which the catalogue does not have")
                return None
            if region not in regions:
                problems.append(f"{component} is placed in {region!r}, not a region of the {profile['layout']['name']} layout")
                return None
            placement = {"id": f"p{len(placements) + 1}", "component": component, "region": region, "block": block,
                         "role": role}
            if options:
                placement["options"] = options
            return placement

        for component in profile["chrome"]:
            made = place(component, catalogue.get(component, {}).get("region", "header"), None, "chrome")
            if made:
                placements.append(made)
        made = place(profile["title"]["component"], profile["title"]["region"], "intro", "title")
        if made:
            placements.append(made)
        kinds = {block["kind"] for block in blocks}
        once = set()
        for index, block in enumerate(blocks):
            facts = _facts(block, index, blocks)
            rule_number, rule = next(((number, rule) for number, rule in enumerate(profile["rules"])
                                      if _matches(rule["when"], facts)), (None, None))
            if rule is None:
                if block["kind"] != "section":
                    problems.append(f"no rule of the {profile['page_type']} profile places a {block['kind']} block "
                                    f"({block['id']} {block.get('heading')!r})")
                    continue
                rule = {"component": profile["fallback"], "region": "main"}
            component = rule["component"]
            if component not in catalogue:
                problems.append(f"the profile names the component {component!r}, which the catalogue does not have")
                continue
            if block["kind"] not in catalogue[component].get("accepts", []):
                problems.append(f"{component} cannot show a {block['kind']} block ({block['id']})")
                continue
            before, after = [], []
            for number, extra in enumerate(rule.get("also") or []):
                key = (rule_number, number)
                if (extra.get("once") and key in once) or extra.get("unless_kind") in kinds:
                    continue
                if extra.get("when") and not _matches(extra["when"], facts):
                    continue
                if extra["component"] not in catalogue:
                    problems.append(f"the profile names the component {extra['component']!r}, which the catalogue "
                                    "does not have")
                    continue
                if block["kind"] not in catalogue[extra["component"]].get("accepts", []):
                    problems.append(f"{extra['component']} cannot show a {block['kind']} block ({block['id']})")
                    continue
                once.add(key)
                made = place(extra["component"], extra.get("region", rule.get("region", "main")), block["id"], "derived")
                if made:
                    (before if extra.get("position") == "before" else after).append(made)
            for made in before:
                placements.append(made)
            made = place(component, rule.get("region", "main"), block["id"], "content", rule.get("options"))
            if made:
                placements.append(made)
            for made in after:
                placements.append(made)
        if problems:
            return False, problems[0], [f"problem: {problem}" for problem in problems]
        if {p["block"] for p in placements if p["role"] == "content"} != {block["id"] for block in blocks}:
            return False, "a content block was not placed; this is a bug in plan_layout", []
        for number, placement in enumerate(placements, 1):
            placement["id"] = f"p{number}"
        behaviours = list(profile["behaviours"])
        for placement in placements:
            entry = catalogue[placement["component"]]
            wanted = list(entry.get("behaviours", []))
            for option, extra in (entry.get("options") or {}).items():
                if (placement.get("options") or {}).get(option):
                    wanted += extra
            behaviours += [name for name in wanted if name not in behaviours]
        anchors = {(block.get("heading") or "").strip().lower(): block["anchor"] for block in blocks if block.get("heading")}
        known = {block["anchor"] for block in blocks}
        nav = []
        for entry in content.get("nav") or []:
            href = entry.get("href") or ""
            if not href or (href.startswith("#") and href[1:] not in known):   # an in-page link must reach a block
                anchor = anchors.get(entry.get("text", "").strip().lower())
                href = f"#{anchor}" if anchor else ""
            if href and entry.get("text"):
                nav.append({"text": entry["text"], "href": href})
        if not nav:
            unlisted = {p["block"] for p in placements if p["component"] in outline["not_in_nav"]}
            limit = outline["nav_max"] if "sidebar" in regions else outline["header_nav_max"]
            nav = [{"text": block["heading"], "href": f"#{block['anchor']}"} for block in blocks
                   if block.get("heading") and block["id"] not in unlisted][:limit]
        if not nav and "sidebar-nav" not in {p["component"] for p in placements}:
            # the header shows a menu button only for links: with none, the behaviours that open a menu go
            behaviours = [name for name in behaviours if name not in outline.get("needs_nav", [])]
        tokens, notes = copy.deepcopy(profile["tokens"]), []
        fonts = dict(profile["fonts"])
        if content.get("source") == "user":
            change, note = _source_colour(content.get("colours") or [], tokens["light"])
            tokens["light"].update(change)
            if note:
                notes.append(note)
            stack, note = _source_font(content.get("fonts") or [], files["safe_fonts"], fonts)
            if stack:
                fonts["body"] = stack
            if note:
                notes.append(note)
        else:
            notes.append("the page shows the starter content: replace it by running the squad with your own content folder")
        if content.get("ignored"):
            notes.append(f"{len(content['ignored'])} file(s) of the content folder were not used; see design/content.json")
        spec = {
            "page_type": profile["page_type"], "name": profile["name"], "title": content["title"],
            "lang": content.get("lang") or "en", "content_source": content.get("source", "user"),
            "layout": profile["layout"], "placements": placements, "nav": nav,
            "tokens": tokens, "fonts": fonts, "typography": profile["typography"], "shape": profile["shape"],
            "breakpoints": profile["breakpoints"], "behaviours": behaviours,
            "files": {"css": files["css"], "js": files["js"]}, "notes": notes,
        }
        text = json.dumps(spec, indent=2, ensure_ascii=False) + "\n"
        markdown = _spec_markdown(spec, content, catalogue)
        replace = str(overwrite or "").strip().lower() == "yes"
        lines = []
        for rel, body in ((SPEC, text), (SPEC_MD, markdown)):
            path = folder / rel
            if path.is_file() and path.read_text(encoding="utf-8") == body:
                lines.append(f"{rel}: unchanged")
                continue
            if path.is_file() and not replace:
                return False, f"{rel} already holds another plan; use a new project folder, or pass overwrite \"yes\"", []
            lines.append(f"{rel}: {'replaced' if path.is_file() else 'written'}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        for region in regions:
            placed = [p for p in placements if p["region"] == region]
            if placed:
                lines.append(f"{region}: " + ", ".join(p["component"] + (f" ({p['block']})" if p["block"] else "")
                                                       for p in placed))
        lines += [f"note: {note}" for note in notes]
        summary = (f"{profile['page_type']} page planned: {len(placements)} components in "
                   f"{len({p['region'] for p in placements})} regions, "
                   f"{'the one content block' if len(blocks) == 1 else f'all {len(blocks)} content blocks'} placed; "
                   f"behaviours {', '.join(behaviours)}")
        return True, summary, lines

    return _report("plan_layout", work)
