"""Citations: catch references and in-text citations that the run's tools never returned.

These reuse the Check citations and Build references code of novous_steps, offered as tools.
Each tool is one self-contained function: ``ctx`` (the run's evidence, given by the host and never
shown to the model) plus string arguments, returning JSON text. Standard library and
novous_steps.interface only.
"""
from __future__ import annotations

import json

from novous_steps import interface as steps

CATEGORY = "Citations"


def check_citations(ctx, text: str) -> str:
    """Check a text's references and in-text citations against what the tools returned in this run.

    text: the text with a REFERENCES section. A reference fails when its DOI or URL was not returned
    by a tool (or it has neither) or it is listed twice; an in-text citation fails when it has no
    reference. Squad notepad reads do not count as evidence. Returns JSON:
    {references_checked, problems: [str], error?}.
    """
    text = str(text or "")
    out = {"references_checked": 0, "problems": []}
    if not text.strip():
        out["error"] = "Give the text to check."
        return json.dumps(out, ensure_ascii=False)
    problems, checked = steps.citation_problems(text, ctx.run)
    out.update(references_checked=checked, problems=problems)
    return json.dumps(out, ensure_ascii=False)


def list_citable_sources(ctx) -> str:
    """List the sources the tools returned in this run, each with the exact in-text citation to use.

    Only factual_lookup and scrape_urls results are sources (search hits were not read).
    Returns JSON: {sources: [{citation, reference, title, url}], error?}.
    """
    sources = steps.citable_sources(ctx.run)
    out = {"sources": sources}
    if not sources:
        out["error"] = "No sources were returned in this run (factual_lookup or scrape_urls)."
    return json.dumps(out, ensure_ascii=False)


TOOLS = [
    (check_citations, lambda item: {"text": item.text} if item.text.strip() else None),
    (list_citable_sources, lambda item: {}),
]
