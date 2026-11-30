"""Novous steps (novous_steps/): the standalone Python that builds and checks citations, the rule
that keeps the package portable, how a Lead squad runs the steps, and "View Python code"."""

import ast
import json
import sys
from pathlib import Path

import pytest

import novous_steps
from novous_steps import StepInput, ToolResult
from novous_steps.steps import build_references, check_citations, citations
from orchestration import logic_orchestration
from orchestration.logic_orchestration import LEAD_NOVOUS_STEPS, WORK_CHECK_STEPS, subagent_runner
from squads.logic_squads import NOVOUS_STEP_INFO, squad_architect
from squads.schemas_squad_folders import PipelineDraft, SquadFolderSave
from tests.test_lead_pattern import FINAL, delegate, entries, finish, lead, library, run  # noqa: F401  (fixtures)
from tests.test_required_tools_and_save_file import expected_name, files  # noqa: F401  (fixtures)

SCHOLAR = json.dumps({"query": "microplastics", "source": "scholar", "results": [
    {"title": "The potential effects of microplastics on human health", "url": "https://doi.org/10.1007/s13280-021-01589-9",
     "text": "Microplastics are everywhere.",
     "data": {"year": 2021, "authors": "Kirsty J. Blackburn, Dion Green", "author_count": 2, "journal": "AMBIO",
              "volume": "51", "issue": "3", "pages": "518-530", "doi": "https://doi.org/10.1007/s13280-021-01589-9"}},
    {"title": "Microplastics in <i>human</i> blood", "url": "https://doi.org/10.1016/j.envint.2022.107199",
     "text": "Plastic particles in blood.",
     "data": {"year": 2022, "authors": "Heather A. Leslie, Martin J. M. van Velzen, Sicco H. Brandsma", "author_count": 3,
              "journal": "Environment International", "volume": "163", "pages": "107199",
              "doi": "https://doi.org/10.1016/j.envint.2022.107199"}},
    # The same paper listed a second time by the database (no DOI this time).
    {"title": "Microplastics in human blood", "url": "https://openalex.org/W1", "text": "",
     "data": {"year": 2022, "authors": "Heather A. Leslie", "author_count": 3}},
]})
PAGES = json.dumps({"pages": [
    {"url": "https://en.wikipedia.org/wiki/Microplastics", "source": "en.wikipedia.org",
     "title": "Microplastics - Wikipedia", "text": "Microplastics are fragments of plastic."},
    {"url": "https://www.encyclopedia.com/plastic-pollution", "source": "encyclopedia.com",
     "title": "Plastic pollution | Encyclopedia.com", "text": "Plastic pollution harms oceans."},
    {"url": "https://news.example.org/blood", "source": "news.example.org", "title": "Plastic found in blood",
     "author": "Jane Doe", "date": "2023-05-04", "site": "Example News", "text": "A new study."},
], "failed": []})
WIKI = json.dumps({"query": "microplastics", "source": "wikipedia", "results": [
    {"title": "Microplastics", "url": "https://en.wikipedia.org/wiki/Microplastics", "text": "Fragments."}]})
RESULTS = (ToolResult("factual_lookup", SCHOLAR), ToolResult("scrape_urls", PAGES), ToolResult("factual_lookup", WIKI),
           ToolResult("internet_Search_URL_finder", json.dumps({"results": [{"url": "https://unread.org/x"}]})),
           ToolResult("read_squad_scratchpad", "Smith (2019) https://doi.org/10.9999/made-up"))
REVIEW = """TITLE: Microplastics and health

INTRODUCTION
Microplastics are everywhere ("Microplastics", n.d.). They reach the body (Blackburn, 2021; Leslie et al., 2022, p. 3).

THEMES IN THE LITERATURE
Leslie (2022) found plastic in blood, as did Doe (2023). Blackburn and Green (2021) review the risks.
In the United States (2019) use grew. A made-up claim (Smith et al., 2019).

REFERENCES
Blackburn, K. (2021). A wrong entry the writer wrote. https://doi.org/10.1/fake
"""


# --- The rule that keeps the package portable ---------------------------------------------------

def test_step_modules_use_only_the_standard_library_and_each_other():
    allowed = set(sys.stdlib_module_names) | {"__future__"}
    for path in Path(novous_steps.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            else:
                continue
            outside = [name for name in names if name.split(".")[0] not in allowed]
            assert not outside, f"{path.name} imports {outside}: steps must stay standalone (stdlib only)"


def test_every_step_follows_the_contract_and_novous_lists_it():
    for step_id, module in novous_steps.STEPS.items():
        assert module.STEP_ID == step_id and module.KIND in ("check", "rewrite") and callable(module.run)
        assert LEAD_NOVOUS_STEPS[step_id] == module.ROLE, "the Lead reads the step's own words"
        assert NOVOUS_STEP_INFO[step_id] == (module.NAME, module.SUMMARY)
    assert "check-citations" in WORK_CHECK_STEPS and "build-references" not in WORK_CHECK_STEPS


# --- Sources and APA references, from the tools' data only ---------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("Kirsty J. Blackburn", ("Blackburn", "K. J.", "")),
    ("Martin J. M. van Velzen", ("van Velzen", "M. J. M.", "")),
    ("Jean-Paul Sartre", ("Sartre", "J.-P.", "")),
    ("Martin Luther King Jr.", ("King", "M. L.", "Jr.")),
    ("KJ Blackburn", ("Blackburn", "K. J.", "")),
    ("Blackburn, Kirsty J.", ("Blackburn", "K. J.", "")),
    ("Plato", ("Plato", "", "")),
    # Family names in capitals, as OpenAlex returned them in a live run.
    ("ZHENG Wei-Ran", ("Zheng", "W.-R.", "")),
    ("LI Shuang-Yan", ("Li", "S.-Y.", "")),
    ("Kirsty J. BLACKBURN", ("Blackburn", "K. J.", "")),
    ("Torbjörn Åkerstedt", ("Åkerstedt", "T.", "")),
])
def test_names_are_split_into_surname_and_initials(name, expected):
    assert citations.split_name(name) == expected


def test_author_lists_follow_apa_7():
    def authors(count, listed=None):
        names = [f"Ann {chr(65 + i)} Person{i}" for i in range(listed or count)]
        return citations.apa_authors(citations.Source("article", "T", "u", names, count))
    assert authors(1) == "Person0, A. A."
    assert authors(2) == "Person0, A. A., & Person1, A. B."
    assert authors(3) == "Person0, A. A., Person1, A. B., & Person2, A. C."
    long = authors(25, listed=20)  # the tool gives the first 19 and the last
    assert long.count(",") > 30 and ", . . . Person19, A. T." in long and "&" not in long


def test_sources_are_merged_keyed_and_written_as_apa_references():
    sources = citations.collect_sources(RESULTS)
    refs = {source.citation: citations.reference(source) for source in sources}
    assert list(refs) == ["(Blackburn & Green, 2021)", "(Doe, 2023)", "(Leslie et al., 2022)",
                          '("Microplastics", n.d.)', '("Plastic pollution", n.d.)'], \
        "the paper listed twice and the Wikipedia page reached twice are one source each; search hits are not sources"
    assert refs["(Blackburn & Green, 2021)"] == (
        "Blackburn, K. J., & Green, D. (2021). The potential effects of microplastics on human health. AMBIO, 51(3), "
        "518-530. https://doi.org/10.1007/s13280-021-01589-9")
    assert refs["(Leslie et al., 2022)"].startswith("Leslie, H. A., van Velzen, M. J. M., & Brandsma, S. H. (2022). "
                                                    "Microplastics in human blood. Environment International, 163, 107199.")
    assert refs['("Microplastics", n.d.)'] == "Microplastics. (n.d.). In Wikipedia. https://en.wikipedia.org/wiki/Microplastics"
    assert refs['("Plastic pollution", n.d.)'] == \
        "Plastic pollution. (n.d.). Encyclopedia.com. https://www.encyclopedia.com/plastic-pollution"
    assert refs["(Doe, 2023)"] == "Doe, J. (2023). Plastic found in blood. Example News. https://news.example.org/blood"


def test_two_sources_with_the_same_name_and_year_get_letters():
    papers = json.dumps({"source": "scholar", "results": [
        {"title": f"Study {letter}", "url": f"https://doi.org/10.1/{letter}",
         "data": {"year": 2020, "authors": "Ann Smith", "doi": f"https://doi.org/10.1/{letter}"}} for letter in "BA"]})
    sources = citations.collect_sources([("factual_lookup", papers)])
    assert [(s.citation, s.title) for s in sources] == [("(Smith, 2020a)", "Study A"), ("(Smith, 2020b)", "Study B")]
    assert citations.reference(sources[0]).startswith("Smith, A. (2020a). Study A.")


# --- Build references -----------------------------------------------------------------------------

def test_build_references_writes_the_list_in_code_and_corrects_the_citations():
    out = build_references.run(StepInput(work_text=REVIEW, work_label="T4 (review_writer)", tool_results=RESULTS))
    assert out.ok
    body, heading, block = citations.split_references(out.text)
    assert heading == "REFERENCES"
    assert "(Blackburn & Green, 2021; Leslie et al., 2022, p. 3)" in body, "Blackburn, 2021 had two authors"
    assert "Leslie et al. (2022) found plastic" in body and "as did Doe (2023)" in body
    assert "In the United States (2019) use grew" in body, "a capitalised word before a year is not a citation"
    assert "(Smith et al., 2019)" in body, "an unknown citation is left for the check to fail"
    entries = citations.reference_entries(block)
    assert [entry.split(" (")[0] for entry in entries] == [
        "Blackburn, K. J., & Green, D.", "Doe, J.", "Leslie, H. A., van Velzen, M. J. M., & Brandsma, S. H.",
        "Microplastics."], "only cited sources, alphabetical; the writer's own entry is gone"
    assert "10.1/fake" not in out.text
    assert out.message == ("Built the REFERENCES list of T4 (review_writer) in code: 4 references from this run's tool "
                           "data; corrected 2 in-text citations to match the sources. 1 in-text citation matches no "
                           "source found in this run, so no reference was written for it: (Smith et al., 2019).")
    check = check_citations.run(StepInput(work_text=out.text, work_label="T5 (build-references)", tool_results=RESULTS))
    assert not check.ok and check.message.endswith(
        "- The in-text citation (Smith et al., 2019) has no entry in REFERENCES; cite only sources the earlier steps "
        "found, exactly as listed.")


def test_names_with_accented_capitals_are_citations_too():
    """Live run on 2026-11-29: (Åkerstedt & Gillberg, 1979) was a real source but was not read as a
    citation, so it got no reference and the check passed anyway."""
    paper = json.dumps({"source": "scholar", "results": [{
        "title": "Effects of sleep deprivation on memory", "url": "https://doi.org/10.1/ak",
        "data": {"year": 1979, "authors": "Torbjörn Åkerstedt, Mats Gillberg", "author_count": 2,
                 "doi": "https://doi.org/10.1/ak"}}]})
    results = [ToolResult("factual_lookup", paper)]
    text = ("TITLE: Sleep\n\nINTRO\nSleep matters (Åkerstedt & Gillberg, 1979). Åkerstedt and Gillberg (1979) agree."
            " Also (Ørsted, 2001).\n\nREFERENCES\n")
    out = build_references.run(StepInput(work_text=text, tool_results=tuple(results)))
    assert out.ok and out.text.endswith("Åkerstedt, T., & Gillberg, M. (1979). Effects of sleep deprivation on memory. "
                                        "https://doi.org/10.1/ak")
    check = check_citations.run(StepInput(work_text=out.text, tool_results=tuple(results)))
    assert not check.ok and "The in-text citation (Ørsted, 2001) has no entry" in check.message
    assert check.message.count("has no entry") == 1


def test_build_references_fails_without_sources_or_citations():
    assert not build_references.run(StepInput(work_text="", tool_results=RESULTS)).ok
    out = build_references.run(StepInput(work_text=REVIEW, tool_results=(ToolResult("read_squad_scratchpad", SCHOLAR),)))
    assert not out.ok and "No sources were recorded" in out.message, "notepad text is not a source"
    out = build_references.run(StepInput(work_text="TITLE: X\n\nNo citations.", work_label="T1 (writer)", tool_results=RESULTS))
    assert not out.ok and out.message.startswith("T1 (writer) cites none of the sources")


def test_the_brief_lists_each_source_with_the_citation_to_use():
    brief = build_references.brief(RESULTS)
    assert brief.startswith("Cite a source in the text only with its citation exactly as shown in brackets")
    assert "- (Leslie et al., 2022) Microplastics in human blood. Environment International. About: Plastic particles" in brief
    assert '- ("Microplastics", n.d.) Microplastics. Wikipedia.' in brief
    assert build_references.brief(()) == ""


# --- Check citations --------------------------------------------------------------------------------

def test_the_check_finds_duplicates_and_citations_without_a_reference():
    text = ("TITLE: X\n\nText (Blackburn & Green, 2021) and (Jones, 2018) and Lee et al. (2020).\n\nREFERENCES\n"
            "Blackburn, K. J., & Green, D. (2021). Effects. AMBIO. https://doi.org/10.1007/s13280-021-01589-9\n\n"
            "Blackburn, K. J., & Green, D. (2021). Effects again. AMBIO. https://doi.org/10.1007/s13280-021-01589-9")
    problems, checked = check_citations.citation_problems(text, SCHOLAR)
    assert checked == 2
    assert problems == [
        "- Blackburn, K. J., & Green, D. (2021). Effects again. AMBIO. https://doi.org/10.1007/s13280-021-01589-9: "
        "is listed twice; keep one entry.",
        "- The in-text citation (Jones, 2018) has no entry in REFERENCES; cite only sources the earlier steps found, "
        "exactly as listed.",
        "- The in-text citation Lee et al. (2020) has no entry in REFERENCES; cite only sources the earlier steps "
        "found, exactly as listed.",
    ]


def test_the_check_ignores_notepad_reads_as_evidence():
    text = "TITLE: X\n\nText (Smith, 2019).\n\nREFERENCES\nSmith, J. (2019). Made up. https://doi.org/10.9999/made-up"
    out = check_citations.run(StepInput(work_text=text, tool_results=RESULTS))
    assert not out.ok and "10.9999/made-up was not returned by any tool" in out.message, \
        "a DOI a model wrote in its notes does not count as found"


# --- In a Lead squad: writer -> Build references -> Check citations -> writer ... -> Save ------------

def save_review_squad():
    squad_architect.save_folder("research", SquadFolderSave(
        name="Research", objective="Write a review as plain text.",
        lead={"agent_id": "research-lead", "name": "Research Lead", "prompt": "# Research Lead\n\n## Role\nYou lead."},
        members=[{"agent_id": "writer", "name": "Writer", "prompt": "# Writer"},
                 {"agent_id": "build-references", "name": "Build references", "tools": [], "prompt": None},
                 {"agent_id": "check-citations", "name": "Check citations", "tools": [], "prompt": None},
                 {"agent_id": "save-file", "name": "Save to file", "tools": [], "prompt": None}],
        pipeline=PipelineDraft(
            nodes=[{"agent": "writer"}, {"agent": "build-references"}, {"agent": "check-citations"}, {"agent": "save-file"}],
            edges=[["START", "writer"], ["writer", "build-references"], ["build-references", "check-citations"],
                   ["build-references", "writer"], ["check-citations", "writer"], ["check-citations", "save-file"],
                   ["save-file", "FINISH"]]),
    ))


def test_the_writer_cites_from_the_brief_and_novous_writes_the_references(library, lead, files, monkeypatch):
    save_review_squad()
    monkeypatch.setattr(logic_orchestration, "tool_results", lambda trace_id: RESULTS)
    fixed = REVIEW.replace(" A made-up claim (Smith et al., 2019).", "")
    prompts, replies = [], [REVIEW, fixed]
    monkeypatch.setattr(subagent_runner, "run_agent_turn",
                        lambda agent_id, prompt, *a, **k: prompts.append(prompt) or replies.pop(0))
    lead([delegate("writer", "Write the review"), delegate("build-references", "Build the references"),
          delegate("check-citations", "Check the references"), delegate("writer", "Fix the citations the check listed"),
          delegate("build-references", "Build the references again"), delegate("check-citations", "Check again"),
          delegate("save-file", "Save the review as plain text"), finish(), FINAL])
    trace_id = run().trace_id
    results = [entry["content"] for entry in entries(trace_id, "result")]
    assert "Sources you can cite (Novous built this list" in prompts[0] and "(Leslie et al., 2022)" in prompts[0]
    assert results[1].startswith("Built the REFERENCES list of T1 (writer) in code: 4 references")
    assert results[2].startswith("Failed: The citation check found 1 problem in T2 (build-references)")
    assert "Problems the citation check found in your last result (T3)" in prompts[1]
    assert "(Smith et al., 2019) has no entry in REFERENCES" in prompts[1]
    assert "Input from the previous step (T2, build-references)" in prompts[1], "the writer fixes the built version"
    assert results[5].startswith("Citation check passed: all 4 references in T5 (build-references)")
    saved = (files / "squad_reports" / expected_name()).read_text(encoding="utf-8")
    assert saved.startswith("TITLE: Microplastics and health") and "Built the REFERENCES" not in saved
    assert saved.endswith("Microplastics. (n.d.). In Wikipedia. https://en.wikipedia.org/wiki/Microplastics")
    assert "10.1/fake" not in saved and "Smith" not in saved


# --- View Python code -------------------------------------------------------------------------------

def test_a_standalone_step_shows_its_module_and_the_modules_it_uses():
    detail = squad_architect.step_code("build-references")
    assert detail["standalone"] and [f["path"] for f in detail["files"]] == [
        "novous_steps/steps/build_references.py", "novous_steps/steps/citations.py", "novous_steps/contract.py"]
    assert 'STEP_ID = "build-references"' in detail["files"][0]["code"]
    assert [p.name for p in novous_steps.source_files("check-citations")] == [
        "check_citations.py", "citations.py", "contract.py"]


def test_a_built_in_step_shows_its_lead_pattern_methods():
    detail = squad_architect.step_code("save-file")
    assert not detail["standalone"] and detail["files"][0]["path"] == "orchestration/logic_orchestration.py"
    assert detail["files"][0]["code"].startswith("# LeadPattern._save_file (line ")
    assert "def report_file_name(" in detail["files"][0]["code"]
    with pytest.raises(FileNotFoundError):
        squad_architect.step_code("writer")
