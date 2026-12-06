"""Design specification validation: check design/spec.json against the profile, the content and this
checker's own criteria (assets/criteria.json), before any of the page is built.

check_spec() reads design/profile.json, design/content.json and design/spec.json, and checks, in this order:
- the spec is for the profile's page type and layout, and plans the standard stylesheets and scripts;
- every placement uses a component the profile allows, in one of the layout's regions, with a block the
  component accepts; the profile's chrome is placed; there is exactly one title;
- every content block is placed exactly once as content, and no placement names a block the content lacks;
- every nav link points to a placed block;
- the light and dark tokens are complete hex colours, and every text and background pair reaches 4.5:1;
- the fonts are set, and the breakpoints are in order and in range;
- the behaviours are known, include the profile's, and cover every component that needs one.
It also notes (never fails) when the content fits another page type better. It changes no file. It prints
"RESULT: PASS check_spec: ..." or "RESULT: BLOCKED check_spec: ..." first, and never raises.
"""
import json
import os
import re
from pathlib import Path

SPEC = "design/spec.json"
PROFILE = "design/profile.json"
CONTENT = "design/content.json"
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _output() -> Path:
    return Path(os.environ.get("NOVOUS_OUTPUT_DIR") or Path.cwd()).resolve()


def _skill() -> Path:
    return Path(os.environ.get("NOVOUS_SKILL_DIR") or Path(__file__).resolve().parents[1])


def _a(word) -> str:
    """"a dashboard", "an admin": the word with its article."""
    word = str(word)
    return f"a{'n' if word[:1] in 'aeiou' else ''} {word}"


def _report(command, work):
    try:
        ok, summary, lines = work()
    except Exception as exc:  # a command never crashes the agent's call
        ok, summary, lines = False, f"{type(exc).__name__}: {exc}", []
    print(f"RESULT: {'PASS' if ok else 'BLOCKED'} {command}: {summary}")
    for line in lines:
        print(line)
    return ok


def _luminance(colour: str) -> float:
    channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _ratio(first: str, second: str) -> float:
    light, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _signals(content: dict) -> dict:
    """How many of each signal the content holds."""
    counts = {"stats": 0, "tables": 0, "numeric_tables": 0, "forms": 0, "products": 0, "plans": 0, "article_records": 0,
              "pictures": 0, "story_sections": 0, "lists": 0, "links": 1 if content.get("cta") else 0}
    for block in content.get("blocks") or []:
        kind = block.get("kind")
        counts["pictures"] += len(block.get("images") or [])
        if kind == "stats":
            counts["stats"] += 1
        elif kind == "table":
            counts["tables"] += 1
            counts["numeric_tables"] += 1 if block.get("numeric") else 0
        elif kind == "form":
            counts["forms"] += 1
        elif kind == "records":
            records = block.get("records") or []
            priced = [record for record in records if str(record.get("price") or "").strip()]
            categories = {str(record.get("category") or "").strip() for record in priced} - {""}
            shop = priced if len(categories) > 1 else [record for record in priced if record.get("image")]
            counts["products"] += len(shop)  # priced things with a picture, or sorted into categories
            counts["plans"] += len(priced) - len(shop)  # priced and bare: plans on a pricing table
            counts["article_records"] += len(records) - len(priced)
            counts["pictures"] += sum(1 for record in records if record.get("image"))
        elif kind == "gallery":
            counts["pictures"] += len(block.get("images") or [])
        elif kind == "section":
            if block.get("list") or block.get("items"):
                counts["lists"] += 1
            elif block.get("paragraphs"):
                counts["story_sections"] += 1
            if block.get("link"):
                counts["links"] += 1
    if content.get("hero_image"):
        counts["pictures"] += 1
    return counts


def _named(signal: str, count: int) -> str:
    """"stats" -> "stats block(s)" and so on: how a signal reads in a note."""
    words = {"stats": "stats block", "tables": "table", "numeric_tables": "table of figures", "forms": "form",
             "products": "product", "plans": "priced plan", "article_records": "article", "pictures": "picture",
             "story_sections": "story section", "lists": "list", "links": "call to action"}
    word = words.get(signal, signal.replace("_", " "))
    if count == 1:
        return word
    return "tables of figures" if signal == "numeric_tables" else word + "s"


def _fit_note(page_type: str, content: dict, fit: dict) -> str:
    counts = _signals(content)
    scores = {kind: sum(weight * min(counts.get(signal, 0), 4) for signal, weight in signals.items())
              for kind, signals in fit["signals"].items()}
    chosen = scores.get(page_type, 0)
    best = max(scores, key=lambda kind: scores[kind])
    if best == page_type or scores[best] < chosen + fit["margin"] or scores[best] < 2 * chosen:
        return ""
    facts = [f"{counts[signal]} {_named(signal, counts[signal])}" for signal in fit["signals"][best] if counts.get(signal)]
    missing = [_named(signal, 2) for signal in fit["signals"].get(page_type, {}) if not counts.get(signal)]
    return (f"note: {', '.join(facts)}{' and no ' + ' or '.join(missing) if missing else ''}: the content fits "
            f"{_a(best)} page better than {page_type}")


def check_spec():
    """Check the design spec against the profile, the content and this checker's criteria."""
    def work():
        folder = _output()
        for rel, step in ((PROFILE, "apply_profile"), (CONTENT, "analyze_content"), (SPEC, "plan_layout")):
            if not (folder / rel).is_file():
                return False, f"there is no {rel}; {step} has not run", []
        profile = json.loads((folder / PROFILE).read_text(encoding="utf-8"))
        content = json.loads((folder / CONTENT).read_text(encoding="utf-8"))
        spec = json.loads((folder / SPEC).read_text(encoding="utf-8"))
        criteria = json.loads((_skill() / "assets" / "criteria.json").read_text(encoding="utf-8"))
        catalogue = criteria["components"]

        # the plan as a whole
        page_type = spec.get("page_type")
        if page_type != profile.get("page_type"):
            return False, f"the spec is for {_a(page_type)} page, but the profile is for {profile.get('page_type')}", []
        if spec.get("layout") != profile.get("layout"):
            return False, (f"the spec's layout {(spec.get('layout') or {}).get('name')} is not the profile's "
                           f"{profile['layout']['name']}"), []
        if spec.get("files") != criteria["files"]:
            return False, "the spec's file plan is not the standard base, layout and components CSS and main and behaviours JS", []

        # placements
        regions = set(spec["layout"]["regions"])
        allowed = set(profile.get("components") or [])
        placements = spec.get("placements") or []
        blocks = {block["id"]: block for block in content.get("blocks") or []}
        for placement in placements:
            name, where = placement.get("component"), placement.get("id")
            if name not in catalogue:
                return False, f"placement {where} uses {name}, which this checker does not know", []
            if name not in allowed:
                return False, f"placement {where} uses {name}, which the {page_type} profile does not allow", []
            if placement.get("region") not in regions:
                return False, (f"placement {where} puts {name} in the region {placement.get('region')}, which the "
                               f"{spec['layout']['name']} layout does not have"), []
            rule = catalogue[name]
            derived_view = rule["role"] == "content" and placement.get("role") == "derived"  # a second view of a block
            if placement.get("role") != rule["role"] and not derived_view:
                return False, f"placement {where} gives {name} the role {placement.get('role')}, not {rule['role']}", []
            block = placement.get("block")
            if rule["role"] == "chrome":
                if block:
                    return False, f"placement {where}: {name} is page chrome and takes no content block", []
                continue
            kind = "intro" if block == "intro" else (blocks.get(block) or {}).get("kind")
            if kind is None:
                return False, f"placement {where} names the block {block}, which the content does not have", []
            if kind not in rule["accepts"]:
                return False, f"placement {where}: {name} cannot show a {kind} block ({block})", []
        placed = [placement["component"] for placement in placements]
        for chrome in profile.get("chrome") or []:
            if chrome not in placed:
                return False, f"the profile's {chrome} is not placed", []
        titles = [placement for placement in placements if placement.get("role") == "title"]
        if len(titles) != 1:
            return False, f"the spec places {len(titles)} titles; it needs exactly one", []
        for ident in blocks:
            count = sum(1 for placement in placements if placement.get("block") == ident and placement.get("role") == "content")
            if count != 1:
                heading = blocks[ident].get("heading") or ident
                return False, (f"the content block {ident} (\"{heading[:50]}\") is placed {count} times; every block "
                               f"needs exactly one place"), []

        # nav
        anchors = {block.get("anchor") for block in blocks.values()}
        for link in spec.get("nav") or []:
            href = link.get("href", "")
            if href.startswith("#") and href[1:] not in anchors:
                return False, f"the nav link \"{link.get('text')}\" points to {href}, which no placed block has", []

        # tokens, contrast, fonts, breakpoints
        lowest = None
        for theme in ("light", "dark"):
            tokens = (spec.get("tokens") or {}).get(theme) or {}
            absent = [name for name in criteria["tokens"] if name not in tokens]
            if absent:
                return False, f"the {theme} theme has no {', '.join(absent)} token", []
            odd = [name for name in criteria["tokens"] if not HEX.match(str(tokens[name]))]
            if odd:
                return False, f"the {theme} theme's {odd[0]} token is {tokens[odd[0]]}, not a #rrggbb colour", []
            for front, back in criteria["contrast"]["pairs"]:
                ratio = _ratio(tokens[front], tokens[back])
                if ratio < criteria["contrast"]["minimum"]:
                    return False, (f"in the {theme} theme, {front} ({tokens[front]}) on {back} ({tokens[back]}) has a "
                                   f"contrast of {ratio:.2f}:1; text needs {criteria['contrast']['minimum']}:1"), []
                if lowest is None or ratio < lowest[0]:
                    lowest = (ratio, f"{front} on {back}, {theme}")
        fonts = spec.get("fonts") or {}
        empty = [role for role in criteria["fonts"] if not str(fonts.get(role) or "").strip()]
        if empty:
            return False, f"the spec sets no {empty[0]} font", []
        points = spec.get("breakpoints") or {}
        bounds = criteria["breakpoints"]
        if not all(isinstance(points.get(name), int) for name in ("md", "lg")):
            return False, "the spec's breakpoints md and lg are not both whole numbers of pixels", []
        if not bounds["min"] <= points["md"] < points["lg"] <= bounds["max"]:
            return False, (f"the breakpoints md {points['md']}px and lg {points['lg']}px are not in order between "
                           f"{bounds['min']}px and {bounds['max']}px"), []

        # behaviours
        behaviours = spec.get("behaviours") or []
        unknown = [name for name in behaviours if name not in criteria["behaviours"]]
        if unknown:
            return False, f"the spec asks for the behaviour {unknown[0]}, which this checker does not know", []
        # a page with no nav links and no sidebar shows no menu button, so it needs no menu behaviour
        menu = bool(spec.get("nav")) or any(p.get("component") == "sidebar-nav" for p in placements)
        excused = set() if menu else set(criteria.get("needs_nav") or [])
        for name in profile.get("behaviours") or []:
            if name not in behaviours and name not in excused:
                return False, f"the profile's behaviour {name} is not in the spec", []
        for placement in placements:
            rule = catalogue[placement["component"]]
            needs = list(rule["behaviours"])
            for option, on in (placement.get("options") or {}).items():
                if on:
                    needs += (rule.get("options") or {}).get(option, [])
            for name in needs:
                if name not in behaviours and name not in excused:
                    return False, f"{placement['component']} ({placement['id']}) needs the behaviour {name}, which the spec lacks", []

        used_regions = sorted({placement["region"] for placement in placements}, key=spec["layout"]["regions"].index)
        pairs = len(criteria["contrast"]["pairs"]) * 2
        summary = (f"the {page_type} spec is sound: {len(placements)} components in {len(used_regions)} regions, "
                   f"{'the one content block' if len(blocks) == 1 else f'all {len(blocks)} content blocks'} placed once; {pairs} colour pairs "
                   f"reach {criteria['contrast']['minimum']}:1 (lowest {lowest[0]:.2f}:1, {lowest[1]}); breakpoints "
                   f"{points['md']}px and {points['lg']}px; {len(behaviours)} behaviours cover every component")
        lines = [f"regions: {', '.join(used_regions)}", f"behaviours: {', '.join(behaviours)}"]
        note = _fit_note(page_type, content, criteria["fit"])
        if note:  # in the RESULT line too, so the Lead (who sees only RESULT lines) can pass it on
            summary += f"; {note}"
            lines.append(note)
        lines += [f"note: {text}" for text in spec.get("notes") or []]
        return True, summary, lines
    return _report("check_spec", work)
