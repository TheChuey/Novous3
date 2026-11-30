"""Evidence: catch facts, numbers, quotes and links that the run's tools never returned.

Each tool is one self-contained function: ``ctx`` (the run's evidence, given by the host and never
shown to the model) plus string arguments, returning JSON text. Standard library and
novous_steps.interface only.
"""
from __future__ import annotations

import json
import re

from novous_steps import interface as steps

CATEGORY = "Evidence"


def search_evidence(ctx, phrase: str, scope: str = "turn") -> str:
    """Find a phrase in what the tools really returned, and show where.

    scope: turn (only the sub-agent's current turn, the default), or run (every tool result so far).
    A phrase matches when it appears as written (case, accents and spacing ignored) or when most of
    its words appear close together. Returns JSON:
    {phrase, scope, matches: [{tool, snippet}], error?}.
    """
    phrase = " ".join(str(phrase or "").split())
    out = {"phrase": phrase, "scope": scope, "matches": []}
    if not phrase:
        out["error"] = "Give a phrase to search for."
        return json.dumps(out, ensure_ascii=False)
    if scope not in ("turn", "run"):
        out["error"] = "scope is turn or run."
        return json.dumps(out, ensure_ascii=False)
    wanted = steps.normalise(phrase)
    words = re.findall(r"\w{3,}", wanted)
    for result in (ctx.turn if scope == "turn" else ctx.run):
        if "scratchpad" in result.tool:
            continue
        plain = steps.normalise(steps.evidence_text(result.content))
        at = plain.find(wanted)
        if at < 0 and words:  # most of its words within one window
            for match in re.finditer(re.escape(words[0]), plain):
                window = plain[match.start():match.start() + max(200, len(wanted) * 3)]
                if sum(word in window for word in words) >= max(1, round(len(words) * 0.7)):
                    at = match.start()
                    break
        if at >= 0:
            start = max(0, at - 60)
            out["matches"].append({"tool": result.tool, "snippet": plain[start:start + 220]})
            if len(out["matches"]) >= 8:
                break
    return json.dumps(out, ensure_ascii=False)


def verify_quotes(ctx, quotes: str) -> str:
    """Check that each quote really appears in what the tools returned in this run.

    quotes: a JSON list of quotes, or one quote per line. Case, accents, spacing and wrapping
    quotation marks are ignored, and "…" may stand for left-out words. Returns JSON:
    {results: [{quote, found, tool}], error?}.
    """
    items = quotes if isinstance(quotes, list) else []
    if isinstance(quotes, str):
        try:
            parsed = json.loads(quotes)
            items = parsed if isinstance(parsed, list) else [quotes]
        except json.JSONDecodeError:
            items = [line for line in quotes.splitlines() if line.strip()]
    items = [str(q).strip() for q in items if str(q).strip()]
    out = {"results": []}
    if not items:
        out["error"] = "Give at least one quote."
        return json.dumps(out, ensure_ascii=False)
    texts = [(r.tool, steps.normalise(steps.evidence_text(r.content))) for r in ctx.run if "scratchpad" not in r.tool]
    for quote in items[:20]:
        pieces = [steps.normalise(p) for p in re.split(r"\s*(?:…|\.\.\.)\s*", quote.strip("\"“”'‘’ ")) if p.strip()]
        tool = next((name for name, text in texts if pieces and all(p in text for p in pieces)), "")
        out["results"].append({"quote": quote, "found": bool(tool), "tool": tool})
    return json.dumps(out, ensure_ascii=False)


def verify_numbers(ctx, text: str) -> str:
    """Check that the numbers and years in a text appear in what the tools returned in this run.

    text: the text to check. Numbers of three digits or more, decimals and percentages count (links
    are left out); a count such as "3 papers" is check_result_counts' job. Returns JSON:
    {numbers: [{number, found, tool}], error?}.
    """
    text = str(text or "")
    out = {"numbers": []}
    if not text.strip():
        out["error"] = "Give the text to check."
        return json.dumps(out, ensure_ascii=False)
    plain = re.sub(r"https?://\S+|10\.\d{4,9}/\S+", " ", text)
    numbers = list(dict.fromkeys(re.findall(r"(?<![\w.])\d+(?:[.,]\d+)*%?|(?<![\w.])\d+\.\d+", plain)))
    numbers = [n for n in numbers if len(n.rstrip("%").replace(",", "").replace(".", "")) >= 3 or "." in n or n.endswith("%")]
    texts = [(r.tool, steps.evidence_text(r.content)) for r in ctx.run if "scratchpad" not in r.tool]
    for number in numbers[:30]:
        bare = number.rstrip("%")
        tool = next((name for name, source in texts if bare in source or bare.replace(",", "") in source), "")
        out["numbers"].append({"number": number, "found": bool(tool), "tool": tool})
    return json.dumps(out, ensure_ascii=False)


def check_links(ctx, text: str) -> str:
    """Check that every link and DOI in a text was returned by a tool in this run.

    text: the text to check. Links are compared without http(s)://, www. and a trailing slash;
    DOIs case-insensitively. Returns JSON: {links: [{link, found, tool}], error?}.
    """
    text = str(text or "")
    out = {"links": []}
    if not text.strip():
        out["error"] = "Give the text to check."
        return json.dumps(out, ensure_ascii=False)

    def plain(link: str) -> str:
        link = re.sub(r"^https?://(www\.)?", "", link.strip().rstrip(".,;:)").lower())
        return link.replace("doi.org/", "").rstrip("/")

    found_links = re.findall(r"https?://[^\s\"'<>()\[\]]+", text)
    found_links += [d for d in re.findall(r"\b10\.\d{4,9}/[^\s\"'<>()\[\]]+", text)
                    if not any(d in link for link in found_links)]
    sources = [(r.tool, steps.evidence_text(r.content).lower()) for r in ctx.run if "scratchpad" not in r.tool]
    for link in list(dict.fromkeys(found_links))[:30]:
        key = plain(link)
        tool = next((name for name, source in sources if key in re.sub(r"https?://(www\.)?", "", source)), "")
        out["links"].append({"link": link, "found": bool(tool), "tool": tool})
    return json.dumps(out, ensure_ascii=False)


def _quoted(text: str) -> list[str]:
    return [q for q in re.findall(r"[\"“]([^\"”\n]{8,300})[\"”]", text)]


TOOLS = [
    (search_evidence, lambda item: {"phrase": item.text[:200], "scope": "run"} if item.text.strip() else None),
    (verify_quotes, lambda item: {"quotes": json.dumps(_quoted(item.text))} if _quoted(item.text) else None),
    (verify_numbers, lambda item: {"text": item.text} if re.search(r"\d{3,}|\d\.\d|\d%", item.text) else None),
    (check_links, lambda item: {"text": item.text} if re.search(r"https?://|\b10\.\d{4,9}/", item.text) else None),
]
