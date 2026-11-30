"""Check citations: a reference list is accepted only when the tools back every entry.

The step fails when:
- a REFERENCES entry has a DOI or URL that no tool returned in this run (made up), or has neither;
- an entry is listed twice;
- an in-text citation has no entry in REFERENCES.

The evidence is the raw text the tools returned. Squad notepad reads are left out, because they
hold what models wrote. When the check fails, the Lead can send the writer back; the writer is
shown the list of problems.
"""
from __future__ import annotations

import re

from . import citations
from ..contract import StepInput, StepOutput

STEP_ID = "check-citations"
NAME = "Check citations"
KIND = "check"  # it judges the work; later steps look past it to the work itself
ROLE = ("Novous step: checks that every reference in the latest result carries a DOI or URL a tool returned in "
        "this run, that none is listed twice and that every in-text citation has a reference; when it fails, send "
        "the writer back (it is shown the problems), when it passes, move on")
SUMMARY = ("Novous step: checks every reference’s DOI or URL against what the tools returned in this run, finds "
           "references listed twice and in-text citations with no reference; on a failure the writer is sent "
           "back with the problems.")
PROBLEMS_TITLE = "Problems the citation check found in your last result"


def evidence_text(step: StepInput) -> str:
    """What the tools really returned in this run, without notepad reads (models wrote those)."""
    return "\n".join(result.content for result in step.tool_results
                     if "scratchpad" not in result.tool and str(result.content or "").strip())


def citation_problems(text: str, evidence: str) -> tuple[list[str], int]:
    """(problems, references checked)."""
    body, heading, block = citations.split_references(text)
    if not heading:
        return ["There is no REFERENCES section to check."], 0
    entries = citations.reference_entries(block)
    plain_evidence = re.sub(r"https?://(www\.)?", "", evidence.lower())
    problems: list[str] = []
    seen: dict[str, str] = {}
    for entry in entries:
        dois = [doi.rstrip(".,;:").lower() for doi in citations.DOI_RE.findall(entry)]
        urls = [citations.plain_url(url) for url in citations.URL_RE.findall(entry) if "doi.org/" not in url.lower()]
        label = entry[:110] + ("…" if len(entry) > 110 else "")
        identity = (dois or urls or [citations.fold(entry)])[0]
        if identity in seen:
            problems.append(f"- {label}: is listed twice; keep one entry.")
            continue
        seen[identity] = entry
        if not dois and not urls:
            problems.append(f"- {label}: has no DOI or URL, so it cannot be checked; remove it or use a listed source.")
            continue
        unknown = [d for d in dois if d not in plain_evidence] + [u for u in urls if u not in plain_evidence]
        if unknown:
            problems.append(f"- {label}: {', '.join(unknown)} was not returned by any tool in this run; "
                            "this reference is not one the earlier steps found.")
    _, found = citations.scan(body)
    for citation in dict.fromkeys(c.text for c in found if not any(citations.entry_matches(c, e) for e in entries)):
        problems.append(f"- The in-text citation {citation} has no entry in REFERENCES; cite only sources the earlier "
                        "steps found, exactly as listed.")
    return problems, len(entries)


def run(step: StepInput) -> StepOutput:
    if not step.work_text.strip():
        return StepOutput(False, "There is no result to check yet.")
    evidence = evidence_text(step)
    if not evidence.strip():
        return StepOutput(False, "No tool results were recorded in this run, so the references cannot be checked.")
    label = step.work_label or "the latest result"
    problems, checked = citation_problems(step.work_text, evidence)
    if problems:
        return StepOutput(False, f"The citation check found {len(problems)} problem{'s' if len(problems) != 1 else ''} "
                                 f"in {label} ({checked} reference{'s' if checked != 1 else ''} checked):\n"
                                 + "\n".join(problems))
    return StepOutput(True, f"Citation check passed: all {checked} references in {label} carry a DOI or URL that a "
                            "tool returned in this run, none is listed twice, and every in-text citation has a "
                            "reference.")
