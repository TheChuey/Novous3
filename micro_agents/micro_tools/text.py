"""Text and editing: catch edits that change facts, and results missing the required layout.

Each tool is one self-contained function: ``ctx`` (the run's evidence, given by the host and never
shown to the model) plus string arguments, returning JSON text. Standard library and
novous_steps.interface only.
"""
from __future__ import annotations

import json
import re

from novous_steps import interface as steps

CATEGORY = "Text and editing"


def diff_facts(ctx, original: str, edited: str) -> str:
    """List the links and numbers an edited text adds that the original (and this run's tool results) lack.

    original: the text before editing. edited: the text after editing. An edit may reword, but it may
    not add a fact. Returns JSON: {ok, added: [str], error?}.
    """
    original, edited = str(original or ""), str(edited or "")
    out = {"ok": False, "added": []}
    if not edited.strip():
        out["error"] = "Give the edited text."
        return json.dumps(out, ensure_ascii=False)
    sources = "\n".join([original] + [steps.evidence_text(r.content) for r in ctx.run if "scratchpad" not in r.tool])
    added = steps.new_facts(edited, sources, "the original")
    out.update(ok=not added, added=added)
    return json.dumps(out, ensure_ascii=False)


def check_required_sections(ctx, text: str, headings: str) -> str:
    """Check that a text has every required heading, and say which are missing or empty.

    text: the text to check. headings: the required headings, as a JSON list or one per line; a
    heading matches a line that is the heading alone (case ignored, Markdown # and a trailing
    colon allowed). Returns JSON: {missing: [str], empty: [str], found: [str], error?}.
    """
    text = str(text or "")
    try:
        parsed = json.loads(headings) if isinstance(headings, str) and headings.strip().startswith("[") else None
    except json.JSONDecodeError:
        parsed = None
    wanted = [str(h).strip() for h in (parsed if isinstance(parsed, list) else str(headings or "").splitlines()) if str(h).strip()]
    out = {"missing": [], "empty": [], "found": []}
    if not wanted:
        out["error"] = "Give the required headings."
        return json.dumps(out, ensure_ascii=False)
    lines = text.splitlines()
    clean = [re.sub(r"^[#\s]+|[:\s]+$", "", line).lower() for line in lines]
    for heading in wanted:
        key = re.sub(r"^[#\s]+|[:\s]+$", "", heading).lower()
        index = next((i for i, line in enumerate(clean) if line == key or line.startswith(key + ":")), -1)
        if index < 0:
            out["missing"].append(heading)
            continue
        out["found"].append(heading)
        after = [line for line in lines[index + 1:index + 6] if line.strip()]
        if not after or re.sub(r"^[#\s]+|[:\s]+$", "", after[0]).lower() in [re.sub(r"^[#\s]+|[:\s]+$", "", h).lower() for h in wanted]:
            out["empty"].append(heading)
    return json.dumps(out, ensure_ascii=False)


def text_stats(ctx, text: str) -> str:
    """Count a text's words, sentences and paragraphs, and list its heading lines.

    text: the text to measure. A heading is a Markdown # line or a short line in capital letters.
    Returns JSON: {words, sentences, paragraphs, headings: [str], error?}.
    """
    text = str(text or "")
    out = {"words": 0, "sentences": 0, "paragraphs": 0, "headings": []}
    if not text.strip():
        out["error"] = "Give the text to measure."
        return json.dumps(out, ensure_ascii=False)
    lines = [line.strip() for line in text.splitlines()]
    out["headings"] = [line for line in lines if line.startswith("#") or (line.isupper() and 2 < len(line) < 80)]
    body = "\n".join(line for line in lines if line not in out["headings"])
    out["words"] = len(re.findall(r"\b\w[\w'’-]*\b", body))
    out["sentences"] = len(re.findall(r"[.!?](?:\s|$)", body))
    out["paragraphs"] = len([block for block in re.split(r"\n\s*\n", body) if block.strip()])
    return json.dumps(out, ensure_ascii=False)


TOOLS = [
    (diff_facts, None),  # needs the edit too: the micro agent calls it on its own draft
    (check_required_sections, None),  # needs the required headings: the micro agent passes them
    (text_stats, lambda item: {"text": item.text} if item.text.strip() else None),
]
