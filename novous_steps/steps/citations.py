"""APA 7 references built in code from the tools' own data, and in-text citation parsing.

Shared by the Build references and Check citations steps. Sources come only from tool results
(factual_lookup and scrape_urls), never from a model's reply, so a reference built here cannot be
invented. Standard library only.
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
from dataclasses import dataclass, field, fields
from typing import Callable, Iterable
from urllib.parse import urlparse

from ..contract import ToolResult

# Tools whose results are sources a review can cite: database lookups and pages that were read.
# Search results (titles and URLs only) are not: nobody read those pages.
SOURCE_TOOLS = ("factual_lookup", "scrape_urls")

# Readable site names for the factual sites the web tools prefer (longest matching host suffix wins).
SITE_NAMES = {
    "wikipedia.org": "Wikipedia",
    "britannica.com": "Encyclopaedia Britannica",
    "encyclopedia.com": "Encyclopedia.com",
    "infoplease.com": "Infoplease",
    "scholarpedia.org": "Scholarpedia",
    "apnews.com": "AP News",
    "reuters.com": "Reuters",
    "npr.org": "NPR",
    "pbs.org": "PBS",
    "bbc.com": "BBC",
    "bbc.co.uk": "BBC",
    "data.gov": "Data.gov",
    "worldbank.org": "World Bank",
    "cia.gov": "Central Intelligence Agency",
    "census.gov": "U.S. Census Bureau",
    "pubmed.ncbi.nlm.nih.gov": "PubMed",
    "nih.gov": "National Institutes of Health",
    "usgs.gov": "U.S. Geological Survey",
    "arxiv.org": "arXiv",
    "openalex.org": "OpenAlex",
    "nasa.gov": "NASA",
    "nature.com": "Nature",
}
# Lower-case words that belong to a surname: "Ludwig van Beethoven" -> "van Beethoven".
PARTICLES = frozenset(("van", "von", "de", "der", "den", "del", "della", "di", "da", "du", "la", "le",
                       "dos", "das", "ten", "ter", "bin", "al", "el"))
SUFFIXES = {"jr": "Jr.", "sr": "Sr.", "ii": "II", "iii": "III", "iv": "IV"}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")
ABOUT_CHARS = 220

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>()\[\]]+", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s\"'<>()\[\]]+", re.IGNORECASE)
# The heading that starts the reference list, alone on its line (Markdown marks allowed).
HEADING_RE = re.compile(r"(?im)^[ \t#*]*(references|reference list|works cited|bibliography)[ \t*:]*$")
YEAR = r"(?:\d{4}[a-z]?|n\.\s?d\.(?:-[a-z])?)"
# Capital letters a name may start with: Latin (with accents: Åkerstedt, Ørsted, Łukasz), Greek and
# Cyrillic, plus the replacement character some databases leave in names.
UPPER = re.escape("".join(ch for ch in map(chr, range(0x0530)) if ch.isupper())) + "�"
PAREN_GROUP_RE = re.compile(r"\(([^()]{2,400})\)")
PART_RE = re.compile(rf"^(?P<lead>\s*(?:(?:e\.g\.|i\.e\.|see also|see|cf\.|as cited in)\s*,?\s*)?)"
                     rf"(?P<name>[{UPPER}\"“'‘].*?),?\s+(?P<year>{YEAR})(?P<rest>\s*,.*)?\s*$", re.DOTALL)
NAME_WORD = rf"[{UPPER}][\w'’\-�]+"
NARRATIVE_RE = re.compile(rf"(?<![\w�])(?P<name>{NAME_WORD}(?:\s+et\s+al\.|\s+(?:and|&)\s+{NAME_WORD})?"
                          rf"|[\"“][^\"”\n]{{1,150}}[\"”])\s+\((?P<year>{YEAR})\)")


# --- Text helpers --------------------------------------------------------------------------------

def clean(text: object) -> str:
    """Tags and entities removed, white space collapsed (titles from APIs carry <i>, &amp; ...)."""
    value = html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    return " ".join(value.split())


def fold(text: object) -> str:
    """For comparing: accents and case dropped, curly quotes straightened, "and" read as "&"."""
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch)).lower()
    value = value.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-"}))
    value = re.sub(r"\s+and\s+", " & ", " ".join(value.split()))
    return value.strip()


def _year(value: object) -> str:
    match = re.search(r"\b(\d{4})\b", str(value or ""))
    return match.group(1) if match else ""


def year_base(year: str) -> str:
    """'2020a' -> '2020', 'n.d.-b' -> 'n.d.'."""
    value = fold(year).replace(" ", "")
    return "n.d." if value.startswith("n.d.") else value[:4]


def _excerpt(text: object, limit: int = ABOUT_CHARS) -> str:
    value = clean(text)
    if len(value) <= limit:
        return value
    cut = value[:limit]
    return (cut[: cut.rfind(" ")] if cut.rfind(" ") > limit * 0.6 else cut).rstrip(" ,;:") + "…"


def host_of(url: str) -> str:
    host = urlparse(url).netloc.lower().split("@")[-1].split(":")[0]
    return re.sub(r"^(www\.|m\.)", "", host)


def site_name(url_or_host: str) -> str:
    host = host_of(url_or_host) if "://" in url_or_host else url_or_host.lower()
    for suffix in sorted(SITE_NAMES, key=len, reverse=True):
        if host == suffix or host.endswith("." + suffix):
            return SITE_NAMES[suffix]
    return host


def plain_url(url: str) -> str:
    """A URL for comparing: no scheme, www, mobile prefix, fragment or trailing slash; lower case."""
    value = re.sub(r"^https?://(www\.)?", "", url.strip().lower()).split("#")[0]
    value = re.sub(r"^([a-z]{2,3})\.m\.wikipedia\.org", r"\1.wikipedia.org", value)
    return value.rstrip(".,;:/")


def _sentence(text: str) -> str:
    text = text.strip()
    return text if not text or text[-1] in ".?!" else text + "."


# --- Names ---------------------------------------------------------------------------------------

def _initials(tokens: list[str]) -> str:
    out = []
    for token in tokens:
        token = token.strip(".,()")
        if not token:
            continue
        if re.fullmatch(r"[A-Z]{2,3}", token):  # initials written together: "KJ"
            out.extend(f"{letter}." for letter in token)
            continue
        parts = [part for part in token.split("-") if any(ch.isalpha() for ch in part)]
        out.append("-".join(f"{next(ch for ch in part if ch.isalpha()).upper()}." for part in parts))
    return " ".join(part for part in out if part)


def split_name(name: str) -> tuple[str, str, str]:
    """(surname, initials, suffix): "Kirsty J. Blackburn" -> ("Blackburn", "K. J.", "")."""
    name = clean(name)
    if "," in name:  # already "Surname, Given"
        surname, _, given = name.partition(",")
        tokens = given.split()
        suffix = SUFFIXES.get(tokens[-1].rstrip(".").lower(), "") if tokens else ""
        return surname.strip(), _initials(tokens[:-1] if suffix else tokens), suffix
    tokens = name.split()
    suffix = ""
    if len(tokens) > 1 and tokens[-1].rstrip(".,").lower() in SUFFIXES:
        suffix = SUFFIXES[tokens.pop().rstrip(".,").lower()]
    if not tokens:
        return name, "", ""
    # A family name written in capitals marks itself, wherever it stands: "ZHENG Wei-Ran", "LI Shuang-Yan",
    # "Kirsty J. BLACKBURN". Two or three capitals before a plain surname are initials ("KJ Blackburn").
    caps = [i for i, token in enumerate(tokens) if len(token.strip(".,")) >= 2 and token.strip(".,").isalpha()
            and token.strip(".,").isupper()]
    if len(caps) == 1 and len(tokens) > 1:
        index, family = caps[0], tokens[caps[0]].strip(".,")
        if len(family) >= 4 or (index == 0 and "-" in tokens[-1]):
            return family.title(), _initials(tokens[:index] + tokens[index + 1:]), suffix
    surname = [tokens.pop()]
    while len(tokens) > 1 and tokens[-1].lower() in PARTICLES:  # keep at least one given name
        surname.insert(0, tokens.pop())
    return " ".join(surname), _initials(tokens), suffix


def apa_name(name: str) -> str:
    surname, initials, suffix = split_name(name)
    return ", ".join(part for part in (surname, initials, suffix) if part)


def _split_authors(value: object) -> list[str]:
    if isinstance(value, list):
        return [clean(item) for item in value if clean(item)]
    text = clean(value)
    separator = ";" if ";" in text else ","
    return [part.strip() for part in text.split(separator) if part.strip()] if text else []


# --- Sources -------------------------------------------------------------------------------------

@dataclass
class Source:
    """One citable source, filled only from a tool's data."""

    kind: str                 # article, preprint, wikipedia, encyclopedia, dataset, book, news, web
    title: str
    url: str                  # the DOI link when there is one, else the page's URL
    authors: list[str] = field(default_factory=list)  # display names in order: "Kirsty J. Blackburn"
    author_count: int = 0     # how many authors the work has (the list may be shortened)
    organization: str = ""    # a group author, used when there are no people
    year: str = ""
    date: str = ""            # "2023, November 5" (news)
    container: str = ""       # journal, site or encyclopedia
    volume: str = ""
    issue: str = ""
    pages: str = ""
    about: str = ""           # a short excerpt of the abstract or page text
    cite_name: str = ""       # set by assign_keys: "Blackburn et al."
    cite_year: str = ""       # set by assign_keys: "2022", "2022a" or "n.d."

    @property
    def citation(self) -> str:
        """The parenthetical in-text citation: (Blackburn et al., 2022)."""
        return f"({self.cite_name}, {self.cite_year})"

    def narrative(self) -> str:
        """The narrative in-text citation: Blackburn and Green (2021)."""
        return f"{self.cite_name.replace(' & ', ' and ')} ({self.cite_year})"


def _from_lookup(kind: str, item: dict) -> Source | None:
    title, url = clean(item.get("title")), str(item.get("url") or "").strip()
    if not title or not url.lower().startswith("http"):
        return None
    data = item.get("data") if isinstance(item.get("data"), dict) else {}
    about = _excerpt(item.get("text"))
    if kind == "scholar":
        authors = _split_authors(data.get("authors"))
        doi = str(data.get("doi") or "").strip()
        return Source("article", title, doi if doi.lower().startswith("http") else url, authors,
                      int(data.get("author_count") or 0) or len(authors), year=_year(data.get("year")),
                      container=clean(data.get("journal")), volume=clean(data.get("volume")),
                      issue=clean(data.get("issue")), pages=clean(data.get("pages")), about=about)
    if kind == "arxiv":
        authors = _split_authors(data.get("authors"))
        return Source("preprint", title, url, authors, len(authors), year=_year(data.get("published")),
                      container="arXiv", about=about)
    if kind == "pubmed":
        return Source("article", title, url, year=_year(data.get("year")), container=clean(data.get("journal")),
                      about=about)
    if kind == "wikipedia":
        return Source("wikipedia", title, url, container="Wikipedia", about=about)
    if kind == "wikidata":
        return Source("encyclopedia", title, url, container="Wikidata", about=about)
    if kind == "worldbank":
        return Source("dataset", title, url, organization="World Bank", about=about)
    if kind == "books":
        authors = _split_authors(data.get("authors"))
        return Source("book", title, url, authors, len(authors), year=_year(data.get("first_published")),
                      container="Open Library", about=about)
    if kind == "news":
        stamp = re.sub(r"\D", "", str(data.get("date") or ""))[:8]
        date = ""
        if len(stamp) == 8 and 1 <= int(stamp[4:6]) <= 12:
            date = f"{stamp[:4]}, {MONTHS[int(stamp[4:6]) - 1]} {int(stamp[6:8])}"
        return Source("news", title, url, year=stamp[:4] if len(stamp) >= 4 else "", date=date,
                      container=site_name(str(data.get("site") or url)), about=about)
    return Source("web", title, url, container=site_name(url), about=about)


def _person_names(value: object) -> list[str]:
    """Author names from page metadata, only when they look like people's names (2-4 words each)."""
    names = [part.strip() for part in re.split(r";|\s+and\s+|\s*&\s*", clean(value)) if part.strip()]
    if not names or len(names) > 3:
        return []
    for name in names:
        words = name.split()
        if not 2 <= len(words) <= 4 or not all(re.fullmatch(r"[A-Z][\w.'’\-]*", word) for word in words):
            return []
    return names


def _drop_site_suffix(title: str, url: str, site: str) -> str:
    """"Insomnia | Encyclopedia.com" -> "Insomnia" (the site's own name is not part of the title)."""
    labels = host_of(url).split(".")
    marks = {re.sub(r"\W", "", fold(site))}
    if len(labels) >= 2 and len(labels[-2]) > 2:  # the site's own label: encyclopedia, wikipedia ...
        marks.add(labels[-2])
    marks.discard("")
    while True:
        separators = list(re.finditer(r"\s+[|–—-]\s+|\s+::\s+", title))
        if not separators:
            return title
        last = separators[-1]
        tail = re.sub(r"\W", "", fold(title[last.end():]))
        if not tail or not any(mark in tail for mark in marks):
            return title
        title = title[: last.start()].rstrip()


def _from_page(page: dict) -> Source | None:
    url = str(page.get("url") or "").strip()
    if not url.lower().startswith("http"):
        return None
    known = site_name(url)  # a site the web tools know by name wins over the page's own metadata
    site = known if known != host_of(url) else (clean(page.get("site")) or known)
    title = _drop_site_suffix(clean(page.get("title")), url, site) or site
    about = _excerpt(page.get("text"))
    if site == "Wikipedia":
        return Source("wikipedia", title, url, container="Wikipedia", about=about)
    authors = _person_names(page.get("author"))
    return Source("web", title, url, authors, len(authors), year=_year(page.get("date")), container=site, about=about)


def _identity(source: Source) -> str:
    doi = DOI_RE.search(source.url)
    return f"doi:{doi.group(0).lower().rstrip('.,;')}" if doi else plain_url(source.url)


def _title_identity(source: Source) -> str | None:
    """Papers listed twice by a database (same title and year) and the same Wikipedia article
    reached two ways are one source."""
    if source.kind in ("article", "preprint"):
        return f"title:{fold(source.title)}|{source.year}"
    if source.kind == "wikipedia":
        return f"wiki:{fold(source.title)}"
    return None


def _merge(into: Source, other: Source) -> None:
    for item in fields(Source):
        if not getattr(into, item.name) and getattr(other, item.name):
            setattr(into, item.name, getattr(other, item.name))


SHORT_TITLE_STOP = frozenset(("a", "an", "the", "of", "on", "in", "and", "for", "to", "with", "at", "by", "from"))


def _short_title(title: str) -> str:
    """APA's "first few words of the title" for an in-text citation without an author."""
    words = title.split()
    if len(words) > 5:
        words = words[:4]
        while len(words) > 1 and words[-1].lower().strip(":;,.") in SHORT_TITLE_STOP:
            words.pop()
    return " ".join(words).rstrip(" :;,.-–—")


def _base_cite_name(source: Source) -> str:
    surnames = [split_name(author)[0] for author in source.authors if author.strip()]
    count = max(source.author_count, len(surnames))
    if surnames:
        if count == 1:
            return surnames[0]
        if count == 2 and len(surnames) >= 2:
            return f"{surnames[0]} & {surnames[1]}"
        return f"{surnames[0]} et al."
    if source.organization:
        return source.organization
    return f'"{_short_title(source.title)}"'


def assign_keys(sources: list[Source]) -> None:
    """Give each source its in-text citation; two with the same name and year get 2020a, 2020b."""
    groups: dict[tuple[str, str], list[Source]] = {}
    for source in sources:
        source.cite_name, source.cite_year = _base_cite_name(source), source.year or "n.d."
        groups.setdefault((fold(source.cite_name), source.cite_year), []).append(source)
    for (_, year), group in groups.items():
        if len(group) < 2:
            continue
        for letter, source in zip("abcdefghijklmnopqrstuvwxyz", sorted(group, key=lambda s: fold(s.title))):
            source.cite_year = f"n.d.-{letter}" if year == "n.d." else f"{year}{letter}"


def apa_authors(source: Source) -> str:
    names = [apa_name(author) for author in source.authors if author.strip()]
    if not names:
        return source.organization
    if source.author_count > 20 and len(names) >= 20:  # APA 7: the first 19, an ellipsis, the last
        return ", ".join(names[:19]) + ", . . . " + names[-1]
    names = names[:20]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + ", & " + names[-1]


def reference(source: Source) -> str:
    """The APA 7 reference entry, from the source's data only."""
    year = source.cite_year or source.year or "n.d."
    when = f"({year}{source.date[4:]})" if source.date and year[:4] == source.date[:4] else f"({year})"
    title = _sentence(source.title + (" [Data set]" if source.kind == "dataset" else ""))
    if source.kind == "article" and source.container:
        tail = source.container
        if source.volume:
            tail += f", {source.volume}" + (f"({source.issue})" if source.issue else "")
        if source.pages:
            tail += f", {source.pages}"
        tail = _sentence(tail)
    elif source.kind in ("wikipedia", "encyclopedia"):
        tail = f"In {source.container}."
    elif source.kind == "dataset" or not source.container:
        tail = ""
    else:
        tail = _sentence(source.container)
    authors = apa_authors(source)
    head = f"{_sentence(authors)} {when}. {title}" if authors else f"{title} {when}."
    return " ".join(part for part in (head, tail, source.url) if part)


def sort_key(source: Source) -> tuple[str, str]:
    lead = fold(apa_authors(source) or source.title).lstrip("\"' ")
    return re.sub(r"^(a|an|the)\s+", "", lead), source.cite_year


def collect_sources(results: Iterable[ToolResult]) -> list[Source]:
    """Every citable source the tools returned in this run, merged, keyed and in reference order."""
    found: list[Source] = []
    for result in results:
        tool, content = result[0], result[1]  # a ToolResult or a plain (tool, content) pair
        if tool not in SOURCE_TOOLS:
            continue
        try:
            data = json.loads(content)
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if tool == "factual_lookup":
            kind = str(data.get("source") or "wikipedia").lower()
            items = [_from_lookup(kind, item) for item in data.get("results") or [] if isinstance(item, dict)]
        else:
            items = [_from_page(page) for page in data.get("pages") or [] if isinstance(page, dict)]
        found.extend(item for item in items if item is not None)
    unique: list[Source] = []
    seen: dict[str, Source] = {}
    for source in found:
        keys = [_identity(source), _title_identity(source)]
        known = next((seen[key] for key in keys if key and key in seen), None)
        if known is not None:
            _merge(known, source)
            continue
        unique.append(source)
        seen.update({key: source for key in keys if key})
    assign_keys(unique)
    return sorted(unique, key=sort_key)


# --- The reference list and in-text citations ----------------------------------------------------

def split_references(text: str) -> tuple[str, str, str]:
    """(body, heading, list) split at the last reference-list heading; heading is '' when there is none."""
    matches = list(HEADING_RE.finditer(text or ""))
    if not matches:
        return text or "", "", ""
    last = matches[-1]
    heading = re.sub(r"[#*:]", "", last.group(0)).strip()
    return text[: last.start()], heading, text[last.end():]


def reference_entries(block: str) -> list[str]:
    """One entry per paragraph when the list has blank lines between entries, else one per line."""
    body = (block or "").strip()
    parts = re.split(r"\n\s*\n", body) if re.search(r"\n\s*\n", body) else body.splitlines()
    return [" ".join(part.split()) for part in parts if part.strip()]


@dataclass
class Citation:
    """One in-text citation found in the body."""

    name: str
    year: str
    form: str                  # "parenthetical" or "narrative"
    source: Source | None = None

    @property
    def text(self) -> str:
        return f"({self.name}, {self.year})" if self.form == "parenthetical" else f"{self.name} ({self.year})"


def is_title(name: str) -> bool:
    return fold(name).lstrip()[:1] in "\"'"


def first_name_part(name: str) -> str:
    """The part a reference starts with: "Blackburn et al." -> "blackburn", "Smith & Jones" ->
    "smith", '"Microplastics,"' -> "microplastics", "World Health Organization" stays whole."""
    value = fold(name).strip()
    if is_title(value):
        return value.strip("\"' ,.")
    value = re.sub(r"\s+et\s+al\.?$", "", value.rstrip(" ,"))
    return re.split(r"\s*&\s*|,", value)[0].strip("\"' .")


def scan(text: str, resolve: Callable[[str, str], Source | None] | None = None) -> tuple[str, list[Citation]]:
    """Find the in-text citations: parenthetical "(Name, Year)" (several may share the brackets,
    split by ";") and narrative "Name et al. (Year)", "Name and Name (Year)", '"Title" (Year)'.
    With ``resolve``, each one that resolves to a source is rewritten in that source's form, and a
    single-name narrative "Name (Year)" counts only when it resolves (so "States (2019)" is not a
    citation). Returns (text, citations)."""
    found: list[Citation] = []

    def parenthetical(match: re.Match) -> str:
        parts = match.group(1).split(";")
        out = []
        for part in parts:
            hit = PART_RE.match(part)
            if hit is None or not re.search(r"[A-Za-z]", hit.group("name")) or len(hit.group("name")) > 150:
                out.append(part)
                continue
            citation = Citation(hit.group("name").strip(), hit.group("year"), "parenthetical")
            citation.source = resolve(citation.name, citation.year) if resolve else None
            found.append(citation)
            if citation.source is not None:
                part = f"{hit.group('lead')}{citation.source.cite_name}, {citation.source.cite_year}{hit.group('rest') or ''}"
            out.append(part)
        return "(" + ";".join(out) + ")"

    def narrative(match: re.Match) -> str:
        name, year = match.group("name"), match.group("year")
        source = resolve(name, year) if resolve else None
        several = " et al" in name or " and " in name or "&" in name or name[:1] in "\"“"
        if source is None and not several:
            return match.group(0)
        found.append(Citation(name, year, "narrative", source))
        return source.narrative() if source is not None else match.group(0)

    text = PAREN_GROUP_RE.sub(parenthetical, text or "")
    text = NARRATIVE_RE.sub(narrative, text)
    return text, found


def resolver(sources: list[Source]) -> Callable[[str, str], Source | None]:
    """Match a cited (name, year) to a source: exactly, else by the first surname (or group name)
    and year, else by title; None when nothing or more than one source fits."""
    exact = {(fold(source.cite_name), fold(source.cite_year).replace(" ", "")): source for source in sources}

    def resolve(name: str, year: str) -> Source | None:
        folded_year = fold(year).replace(" ", "")
        hit = exact.get((fold(name), folded_year))
        if hit is not None:
            return hit
        first = first_name_part(name)
        if not first:
            return None
        if is_title(name):
            titled = [s for s in sources if first in (fold(s.title), fold(_short_title(s.title)))]
            titled = titled or [s for s in sources if fold(s.title).startswith(first)]
            if len(titled) > 1:
                titled = [s for s in titled if year_base(s.cite_year) == year_base(year)]
            return titled[0] if len(titled) == 1 else None
        matches = [s for s in sources if year_base(s.cite_year) == year_base(year) and (
            (s.authors and fold(split_name(s.authors[0])[0]) == first) or fold(s.organization) == first)]
        if len(matches) > 1:
            matches = [s for s in matches if fold(s.cite_year) == folded_year]
        return matches[0] if len(matches) == 1 else None

    return resolve


def entry_matches(citation: Citation, entry: str) -> bool:
    """Whether a reference entry fits an in-text citation: it names the first author (or group, or
    title) and gives the year."""
    folded = fold(entry)
    name = first_name_part(citation.name)
    year = fold(citation.year).replace(" ", "")
    if not name or (f"({year}" not in folded.replace(" ", "") and f"({year_base(year)}" not in folded.replace(" ", "")):
        return False
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", folded) is not None
