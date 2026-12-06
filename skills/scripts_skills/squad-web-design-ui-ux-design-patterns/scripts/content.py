"""UI/UX design patterns, step 1: read the page's content into one content model (design/content.json).

The content folder is the run's assets folder (NOVOUS_INPUT_DIR), chosen by the user with
choose_assets_folder. It may hold one HTML page (with its CSS), Markdown, plain text, CSV and JSON files, and
images. With no content folder, the chosen page type's starter content (assets/starter-content/<type>/) is
used, and the result says so. A snapshot of the content is copied into the project's content/ folder; the
content folder itself is only read. Commands run in the skill's output/ working folder (a copy of the project);
every command prints "RESULT: PASS <command>: ..." or "RESULT: BLOCKED <command>: ..." first and never raises.
Standard library only.
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _readers as readers  # noqa: E402

PROJECT_FILE = "project.json"
CONTENT = "design/content.json"
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "env", "node_modules", ".idea", ".vscode"}
PROJECT_DIRS = {"content", "design", "site"}
MAX_FILES = 300
MAX_TEXT_BYTES = 5 * 1024 * 1024
KIND_NAMES = {"html": "HTML", "markdown": "Markdown", "text": "text", "csv": "CSV", "json": "JSON", "image": "image"}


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


def _natural(path: str):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path)]


def _files(source: Path) -> list[str]:
    """Content-relative paths of the files in the content folder, in natural order."""
    is_project = (source / PROJECT_FILE).is_file()
    found = []
    for root, dirs, names in os.walk(source):
        rel_root = Path(root).relative_to(source)
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS and not name.startswith(".")
                         and not (is_project and rel_root == Path(".") and name in PROJECT_DIRS))
        for name in names:
            if name.startswith(".") or (is_project and rel_root == Path(".") and name == PROJECT_FILE):
                continue
            found.append((rel_root / name).as_posix())
    return sorted(found, key=_natural)


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _text_digest(text: str) -> bytes:
    normalized = text.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).digest()


def _project() -> tuple[dict, str]:
    path = _output() / PROJECT_FILE
    if not path.is_file():
        return {}, "there is no project.json in the project; run create_structure first"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("page_type"):
        return {}, "project.json records no page type yet; run select_profile first"
    return data, ""


def _all_images(content: dict):
    """Every image entry of the content model (dicts with src), wherever it sits."""
    if content.get("hero_image"):
        yield content, "hero_image"
    for block in content["blocks"]:
        for key in ("images",):
            for index in range(len(block.get(key) or [])):
                yield block[key], index
        for item in block.get("items") or []:
            if item.get("image"):
                yield item, "image"
        for record in block.get("records") or []:
            if record.get("image"):
                yield record, "image"


def _check_images(content: dict, available: set[str], ignored: list[dict]) -> None:
    """Drop images that point to a file the content folder does not hold."""
    for holder, key in list(_all_images(content)):
        src = holder[key]["src"]
        if src.lower().startswith(("http://", "https://")) or src in available:
            continue
        ignored.append({"path": src, "reason": "an image the content refers to, but the content folder does not hold"})
        if isinstance(holder, list):
            holder[key] = None
        else:
            holder[key] = None
    for block in content["blocks"]:
        if "images" in block:
            block["images"] = [image for image in block["images"] if image]


def _unused_images(builder, content: dict, images: list[str]) -> list[str]:
    """Images nothing referred to: matched to records by name, else the hero image, else a gallery."""
    unused = [path for path in images if path not in builder.references]
    by_name = {readers.slug(Path(path).stem): path for path in unused}
    for block in content["blocks"]:
        for record in block.get("records") or []:
            if record.get("image") is None and readers.slug(record["title"]) in by_name:
                path = by_name.pop(readers.slug(record["title"]))
                record["image"] = {"src": path, "alt": record["title"]}
                unused.remove(path)
    if unused and content.get("hero_image") is None:
        path = unused.pop(0)
        content["hero_image"] = {"src": path, "alt": readers.pretty(Path(path).name)}
    return unused


def analyze_content(overwrite="no"):
    """Read the content folder the user chose (or the page type's starter content) into design/content.json.

    overwrite: "yes" to replace content files or a content model that hold other content from an earlier run.
    """
    def work():
        project, problem = _project()
        if problem:
            return False, problem, []
        folder = _output()
        given = os.environ.get("NOVOUS_INPUT_DIR") or ""
        page_type = project["page_type"]
        if given:
            source, origin = Path(given), "user"
            if not source.is_dir():
                return False, f"the content folder {given} is not there", []
        else:
            source, origin = _assets() / "starter-content" / page_type, "starter"
            if not source.is_dir():
                return False, f"there is no starter content for the {page_type} page type", []
        paths = _files(source)
        if len(paths) > MAX_FILES:
            return False, (f"the content folder holds {len(paths)} files; it may hold at most {MAX_FILES}. Give a "
                           "folder with only the page's content"), []
        kinds, ignored = {}, []
        for rel in paths:
            suffix = Path(rel).suffix.lower()
            if suffix in readers.IMAGE_KINDS:
                kinds[rel] = "image"
            elif suffix in readers.TEXT_KINDS:
                kinds[rel] = readers.TEXT_KINDS[suffix]
            else:
                ignored.append({"path": rel, "reason": "not a content type this skill reads"})
        pages = [rel for rel, kind in kinds.items() if kind == "html"]
        if len(pages) > 1:
            main = next((rel for rel in pages if rel.lower() in ("index.html", "index.htm")), pages[0])
            for rel in pages:
                if rel != main:
                    kinds.pop(rel)
                    ignored.append({"path": rel, "reason": f"only one HTML page is read; {main} is the main page"})
        if not kinds:
            return False, ("the content folder holds no HTML, Markdown, text, CSV, JSON or image files; give another "
                           "folder, or choose No content to start from the starter content"), [
                f"ignored: {item['path']} ({item['reason']})" for item in ignored[:10]]
        builder = readers.ContentBuilder()
        order = sorted(kinds, key=lambda rel: (kinds[rel] == "image", kinds[rel] != "html", _natural(rel)))
        used = []
        duplicates = []
        plain_text = {}
        if "json" in kinds.values():
            for rel in order:
                path = source / rel
                if kinds[rel] == "text" and path.stat().st_size <= MAX_TEXT_BYTES:
                    plain_text.setdefault(_text_digest(_read_text(path)), rel)

        def read_css(href: str, base: str) -> str:
            target = (source / base / href.split("?")[0]).resolve()
            if not target.is_relative_to(source.resolve()) or target.suffix.lower() != ".css" or not target.is_file():
                return ""
            if target.relative_to(source.resolve()).as_posix() not in used:
                used.append(target.relative_to(source.resolve()).as_posix())
            return _read_text(target)

        for rel in order:
            kind = kinds[rel]
            if kind == "image":
                continue
            path = source / rel
            if path.stat().st_size > MAX_TEXT_BYTES:
                ignored.append({"path": rel, "reason": f"larger than {MAX_TEXT_BYTES // (1024 * 1024)} MB"})
                continue
            builder.source, builder.base = rel, Path(rel).parent.as_posix()
            try:
                text = _read_text(path)
                if kind == "html":
                    readers.read_html(builder, text, builder.base, read_css)
                elif kind == "markdown":
                    readers.read_markdown(builder, text, builder.base)
                elif kind == "text":
                    readers.read_text(builder, text)
                elif kind == "csv":
                    readers.read_csv(builder, text, Path(rel).name)
                elif kind == "json":
                    data = json.loads(text)
                    fields = {str(key).lower(): value for key, value in data.items()} if isinstance(data, dict) else {}
                    embedded = fields.get("content")
                    duplicate = plain_text.get(_text_digest(embedded)) if isinstance(embedded, str) else None
                    readers.read_json(builder, text, Path(rel).name, include_content=duplicate is None)
                    if duplicate:
                        duplicates.append((rel, duplicate))
            except (ValueError, UnicodeError) as exc:
                ignored.append({"path": rel, "reason": f"could not be read: {exc}"[:200]})
                continue
            used.append(rel)
        fallback = readers.pretty(project["name"]).title()
        try:  # the page type's content rule (design/profile.json, written by apply_profile), if any
            rules = json.loads((_output() / "design" / "profile.json").read_text(encoding="utf-8")).get("content") or {}
        except (OSError, ValueError, AttributeError):
            rules = {}
        content = builder.finish(fallback, int(rules.get("split_untitled") or 0))
        images = [rel for rel in order if kinds[rel] == "image"]
        _check_images(content, set(images), ignored)
        spare = _unused_images(builder, content, images)
        if spare:
            pictures = [{"src": rel, "alt": readers.pretty(Path(rel).name)} for rel in spare]
            content["blocks"].append({"kind": "gallery", "heading": "Gallery", "images": pictures, "source": "",
                                      "id": f"b{len(content['blocks']) + 1}", "anchor": "gallery"})
        shown = set()
        for holder, key in _all_images(content):
            if holder[key] and not holder[key]["src"].lower().startswith(("http://", "https://")):
                shown.add(holder[key]["src"])
        used += [rel for rel in images if rel in shown]
        if not content["blocks"] and not content["subtitle"]:
            return False, "the content folder's files hold no text this skill could read", [
                f"ignored: {item['path']} ({item['reason']})" for item in ignored[:10]]
        ignored = [item for item in ignored if item["path"] not in used]   # a stylesheet the page links is used
        content = {"source": origin, "page_type": page_type, **content,
                   "files": [{"path": rel, "kind": kinds.get(rel, "css"), "used": True} for rel in used],
                   "ignored": ignored}
        replace = str(overwrite or "").strip().lower() == "yes"
        copies = []
        for rel in used:
            target = folder / "content" / rel
            data = (source / rel).read_bytes()
            if target.is_file() and target.read_bytes() != data and not replace:
                return False, (f"content/{rel} already holds other content from an earlier run; use a new project "
                               "folder, or pass overwrite \"yes\""), []
            if not target.is_file() or target.read_bytes() != data:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                copies.append(rel)
        text = json.dumps(content, indent=2, ensure_ascii=False) + "\n"
        target = folder / CONTENT
        if target.is_file() and target.read_text(encoding="utf-8") != text and not replace:
            return False, (f"{CONTENT} already holds another content model; use a new project folder, or pass "
                           "overwrite \"yes\""), []
        state = ("written" if not target.is_file() else "unchanged" if target.read_text(encoding="utf-8") == text
                 else "replaced")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        if project.get("content_source") != origin:
            project["content_source"] = origin
            (folder / PROJECT_FILE).write_text(json.dumps(project, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        counts = {}
        for rel in used:
            name = KIND_NAMES.get(kinds.get(rel, ""), "CSS")
            counts[name] = counts.get(name, 0) + 1
        made = {}
        for block in content["blocks"]:
            made[block["kind"]] = made.get(block["kind"], 0) + 1
        read = ", ".join(f"{count} {name}{'s' if name == 'image' and count != 1 else ''}" for name, count in counts.items())
        names = {"section": ("section", "sections"), "table": ("table", "tables"), "records": ("record list", "record lists"),
                 "stats": ("stats group", "stats groups"), "form": ("form", "forms"), "gallery": ("gallery", "galleries")}
        blocks = ", ".join(f"{count} {names[kind][count != 1]}" for kind, count in made.items())
        where = (f"the content folder ({len(used)} file{'s' if len(used) != 1 else ''}: {read})" if origin == "user"
                 else f"the {page_type} starter content, since no content folder was given (sample text to replace)")
        summary = f"read {where}; title {content['title']!r}; {len(content['blocks'])} block{'' if len(content['blocks']) == 1 else 's'}: {blocks or 'none'}"
        if duplicates:
            summary += (f"; {len(duplicates)} JSON text source{'s' if len(duplicates) != 1 else ''} "
                        f"matched plain text and {'were' if len(duplicates) != 1 else 'was'} not repeated")
        lines = [f"{CONTENT}: {state}", f"content/: {len(copies)} file{'s' if len(copies) != 1 else ''} copied, "
                 f"{len(used) - len(copies)} unchanged"]
        lines += [f"block {block['id']}: {block['kind']} {block.get('heading')!r} (from {block.get('source') or 'images'})"
                  for block in content["blocks"]]
        lines += [f"ignored: {item['path']} ({item['reason']})" for item in ignored[:12]]
        lines += [f"duplicate text: {rel} matches {plain}" for rel, plain in duplicates[:12]]
        return True, summary, lines

    return _report("analyze_content", work)
