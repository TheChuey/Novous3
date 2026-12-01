"""Deterministic checks of a tool call. Each returns a Verdict: pass, or fail with exact problems.

- check_input:  the arguments match what the tool's signature and docstring allow;
- check_output: the output matches the return shape the docstring documents;
- check_claims: what a model says it found is really in the tool's output.
"""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any, Iterable

from .contract import FAIL, PASS, ToolSpec, Verdict

URL_RE = re.compile(r"https?://[^\s\"'<>()\[\]]+", re.IGNORECASE)
# Numbers worth checking: three digits or more (years, figures). A count such as "3 papers" is
# derived by the model, so it is not in the output text and is not checked here.
NUMBER_RE = re.compile(r"(?<![\w.])\d{3,}(?:[.,]\d+)*(?![\w])")
SHOW = 120


def _verdict(problems: list[str]) -> Verdict:
    return Verdict(PASS if not problems else FAIL, problems)


def _short(value: Any) -> str:
    text = " ".join(str(value).split())
    return text[:SHOW] + ("…" if len(text) > SHOW else "")


def normalise(text: Any) -> str:
    """For comparing: accents and case dropped, curly quotes straightened, white space collapsed, and
    backslash escapes undone, so a quote of E:\\OLD\\x matches a tool's JSON output of E:\\\\OLD\\\\x."""
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch)).lower()
    value = value.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-"}))
    value = re.sub(r"\\+([\\\"'/])", r"\1", value)  # \\ \" \' \/ (however often escaped) -> the character
    return " ".join(value.split())


def plain_url(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url.strip().rstrip(".,;:").lower()).rstrip("/")


# --- Input --------------------------------------------------------------------------------------

def check_input(spec: ToolSpec | None, args: Any, tool: str = "") -> Verdict:
    if spec is None:
        return _verdict([f"There is no tool named '{tool}'. Use one of the listed tools."])
    if not isinstance(args, dict):
        return _verdict([f"The arguments for {spec.name} must be an object with named values, not {_short(args)}."])
    problems = []
    for name, info in spec.params.items():
        value = args.get(name)
        if info.get("required") and (value is None or str(value).strip() == ""):
            problems.append(f"{spec.name} needs the argument '{name}'.")
        choices = info.get("choices") or []
        if value not in (None, "") and choices and str(value).strip().lower() not in choices:
            problems.append(f"'{name}' was '{_short(value)}'; {spec.name} accepts only: {', '.join(choices)}.")
    for name in args:
        if name not in spec.params:
            problems.append(f"{spec.name} has no argument '{name}'; its arguments are: {', '.join(spec.params) or 'none'}.")
    return _verdict(problems)


# --- Output -------------------------------------------------------------------------------------

def check_output(spec: ToolSpec, output: str) -> Verdict:
    """Against the docstring's "Returns JSON" shape; with no documented shape only an empty output fails."""
    text = str(output or "")
    if not text.strip():
        return _verdict([f"{spec.name} returned nothing."])
    if spec.returns is None:
        return _verdict([])
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return _verdict([f"{spec.name} should return JSON but returned: {_short(text)}"])
    if not isinstance(data, dict):
        return _verdict([f"{spec.name} should return a JSON object but returned: {_short(text)}"])
    if data.get("error"):
        return _verdict([f"{spec.name} returned an error: {_short(data['error'])}"])
    problems = [f"{spec.name}'s output has no '{key}', which its docstring promises."
                for key, field in spec.returns.items() if not field.optional and key not in data]
    lists = [(key, field) for key, field in spec.returns.items() if field.is_list]
    if lists:
        # The first documented list is the tool's main result (results, pages, ...).
        key, field = lists[0]
        items = data.get(key)
        if isinstance(items, list) and not items:
            problems.append(f"{spec.name} returned no results ('{key}' is empty).")
        elif isinstance(items, list) and field.items:
            for index, item in enumerate(items[:10]):
                missing = [name for name, sub in field.items.items()
                           if not sub.optional and not (isinstance(item, dict) and name in item)]
                if missing:
                    problems.append(f"{spec.name}'s {key}[{index}] has no {', '.join(missing)}.")
    return _verdict(problems)


# --- Claims -------------------------------------------------------------------------------------

def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif value is not None:
        yield str(value)


def evidence_text(output: str) -> str:
    """A tool output as plain text: JSON values joined (escapes decoded), or the text itself."""
    try:
        return "\n".join(_strings(json.loads(output)))
    except (json.JSONDecodeError, TypeError):
        return str(output or "")


def check_claims(answer: str, quotes: list[str], output: str) -> Verdict:
    """Every quote, and every URL and number in the answer and quotes, is in the tool's output."""
    evidence = evidence_text(output)
    plain = normalise(evidence)
    problems = []
    quotes = [str(q) for q in quotes or [] if str(q).strip()]
    if str(answer or "").strip() and not quotes:
        problems.append("Give at least one quote: the exact words from the tool result your answer rests on.")
    for quote in quotes:
        # Models often wrap a quote in quotation marks or shorten it with "…": the marks are not
        # part of the quote, and each piece around an ellipsis must be in the result.
        pieces = [normalise(piece) for piece in re.split(r"\s*(?:…|\.\.\.)\s*", quote.strip().strip("\"“”'‘’").strip())]
        if not all(piece in plain for piece in pieces if piece):
            problems.append(f"The quote \"{_short(quote)}\" is not in the tool result; quote its exact words.")
    problems.extend(new_facts(f"{answer}\n" + "\n".join(quotes), evidence, "the tool result"))
    return _verdict(problems)


def new_facts(text: str, sources: str, where: str = "the sources") -> list[str]:
    """Links and numbers (three digits or more) in ``text`` that ``sources`` does not contain."""
    plain = normalise(sources)
    urls = {plain_url(url) for url in URL_RE.findall(sources)}
    problems = []
    for url in dict.fromkeys(URL_RE.findall(text)):
        if plain_url(url) not in urls and plain_url(url) not in plain:
            problems.append(f"The link {url} is not in {where}.")
    for number in dict.fromkeys(NUMBER_RE.findall(URL_RE.sub(" ", text))):
        if number not in sources and number.replace(",", "") not in sources:
            problems.append(f"The number {number} is not in {where}.")
    return problems


# --- Test conditions: what a run should have done -------------------------------------------------

def check_expectations(expect: dict[str, Any], status: str, tool: str, args: dict[str, Any] | None,
                       answer: str) -> Verdict:
    """Compare one micro agent run with a test condition. Every key is optional:

        tool             the tool it should call
        args             {name: text}: each argument should contain that text (case and accents ignored)
        answer_contains  [text, ...]: each should be in the answer
        status           the verdict the run should end with (pass, fail or error)
    """
    expect = expect or {}
    problems = []
    if expect.get("tool") and expect["tool"] != tool:
        problems.append(f"Expected the tool {expect['tool']}, but it called {tool or 'no tool'}.")
    for name, wanted in (expect.get("args") or {}).items():
        got = (args or {}).get(name)
        if got is None:
            problems.append(f"Expected the argument '{name}' to contain '{wanted}', but it was not given.")
        elif normalise(wanted) not in normalise(got):
            problems.append(f"Expected the argument '{name}' to contain '{wanted}', but it was '{_short(got)}'.")
    for wanted in expect.get("answer_contains") or []:
        if str(wanted).strip() and normalise(wanted) not in normalise(answer):
            problems.append(f"Expected the answer to contain '{wanted}', but it was '{_short(answer) or '(none)'}'.")
    if expect.get("status") and expect["status"] != status:
        problems.append(f"Expected the run to end with {expect['status']}, but it ended with {status}.")
    return _verdict(problems)
