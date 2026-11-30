"""Build references: the REFERENCES list is written in code from the tools' data, not by the writer.

The writer cites sources in the text. This step finds those citations and matches each one to a
source a tool returned in this run (factual_lookup or scrape_urls). It corrects the in-text form
where it is off: "Blackburn, 2022" for a three-author paper becomes "Blackburn et al., 2022". Then
it writes the REFERENCES list in APA 7 from the tool data. A model never writes a reference, so
none can be invented, listed twice or have its authors the wrong way round.

Citations that match no source are left as they are and listed in the message. Check citations,
the next step, fails them so the Lead can send the writer back.

The agent whose pipeline edge leads here is given ``brief()`` in its task: the sources it may
cite, each with the exact in-text citation to use.
"""
from __future__ import annotations

from . import citations
from ..contract import StepInput, StepOutput, ToolResult

STEP_ID = "build-references"
NAME = "Build references"
KIND = "rewrite"  # its result is a new version of the work, which later steps act on
ROLE = ("Novous step: rewrites the latest result's REFERENCES list in code (APA 7) from the sources the tools "
        "returned in this run, and corrects its in-text citations; a short task such as 'Build the references' "
        "is enough")
SUMMARY = ("Novous step: writes the REFERENCES list in code from the tools’ data (APA 7) and corrects the "
           "in-text citations to match it.")
BRIEF_TITLE = "Sources you can cite (Novous built this list from the tools' results in this run):"
PROBLEMS_TITLE = "Problems the Build references step found in your last result"
BRIEF_CHARS = 4500


def brief(tool_results: tuple[ToolResult, ...]) -> str:
    """For the writer: every source it may cite, with the in-text citation to use for each."""
    sources = citations.collect_sources(tool_results)
    if not sources:
        return ""
    head = (f"Cite a source in the text only with its citation exactly as shown in brackets, for example "
            f"{sources[0].citation}. Cite only these sources. After your last section write the line REFERENCES "
            "and nothing after it: Novous writes the list from these sources' data.")
    about = citations.ABOUT_CHARS
    while True:
        lines = [head]
        for source in sources:
            line = f"- {source.citation} {citations._sentence(source.title)}"
            if source.container:
                line += f" {citations._sentence(source.container)}"
            if source.about and about:
                line += f" About: {source.about[:about].rstrip()}" + ("…" if len(source.about) > about else "")
            lines.append(line)
        text = "\n".join(lines)
        if len(text) <= BRIEF_CHARS or about == 0:
            return text
        about = max(0, about - 60)


def run(step: StepInput) -> StepOutput:
    if not step.work_text.strip():
        return StepOutput(False, "There is no result to build the references for yet.")
    sources = citations.collect_sources(step.tool_results)
    if not sources:
        return StepOutput(False, "No sources were recorded in this run (factual_lookup or scrape_urls results), so "
                                 "the references cannot be built.")
    body, heading, _ = citations.split_references(step.work_text)
    new_body, found = citations.scan(body, citations.resolver(sources))
    used: list[citations.Source] = []
    for citation in found:
        if citation.source is not None and citation.source not in used:
            used.append(citation.source)
    label = step.work_label or "the latest result"
    if not used:
        return StepOutput(False, f"{label} cites none of the sources the tools returned in this run. Cite them in "
                                 f"the text as the source list shows, for example {sources[0].citation}.")
    unmatched = list(dict.fromkeys(c.text for c in found if c.source is None))
    corrected = sum(1 for c in found if c.source is not None and citations.fold(c.text) != citations.fold(
        c.source.citation if c.form == "parenthetical" else c.source.narrative()))
    entries = "\n\n".join(citations.reference(source) for source in sorted(used, key=citations.sort_key))
    text = f"{new_body.rstrip()}\n\n{heading or 'REFERENCES'}\n{entries}"
    message = (f"Built the REFERENCES list of {label} in code: {len(used)} reference{'s' if len(used) != 1 else ''} "
               "from this run's tool data")
    if corrected:
        message += f"; corrected {corrected} in-text citation{'s' if corrected != 1 else ''} to match the sources"
    if unmatched:
        message += (f". {len(unmatched)} in-text citation{'s match' if len(unmatched) != 1 else ' matches'} no source found "
                    f"in this run, so no reference was written for {'them' if len(unmatched) != 1 else 'it'}: "
                    + ", ".join(unmatched[:10]))
    return StepOutput(True, message + ".", text)
