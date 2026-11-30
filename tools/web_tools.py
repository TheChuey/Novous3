"""Web research tools: find URLs on factual sites, scrape pages to clean text, and look up
facts through free public APIs (Wikipedia, Wikidata, OpenAlex, arXiv, PubMed, World Bank,
Open Library, GDELT).

Every tool returns a JSON string and never raises for network trouble: failures are
reported in the result so the model can carry on. Each tool caps its own run time and
output size, because Novous runs tools in the server process with no limit of its own.
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from core_engine.logic_core_engine import tool

USER_AGENT = "NovousResearchBot/1.0 (+local research assistant)"
HTTP_TIMEOUT = 10.0
# Tests replace this with an httpx.MockTransport.
_TRANSPORT: httpx.BaseTransport | None = None

# ---------------------------------------------------------------------------
# Factual site groups used by the URL finder
# ---------------------------------------------------------------------------

FACTUAL_SOURCES: dict[str, list[str]] = {
    "wikipedia": ["en.wikipedia.org"],
    "reference": [
        "en.wikipedia.org",
        "britannica.com",
        "encyclopedia.com",
        "infoplease.com",
        "scholarpedia.org",
    ],
    "news": ["apnews.com", "reuters.com", "npr.org", "pbs.org", "bbc.com"],
    "data": [
        "data.gov",
        "data.worldbank.org",
        "cia.gov",
        "census.gov",
        "pubmed.ncbi.nlm.nih.gov",
        "usgs.gov",
    ],
    "science": ["arxiv.org", "openalex.org", "nasa.gov", "nih.gov", "nature.com"],
}
# The default mix leaves out Britannica, whose terms limit automated copying.
FACTUAL_SOURCES["factual"] = (
    [d for d in FACTUAL_SOURCES["reference"] if d != "britannica.com"]
    + FACTUAL_SOURCES["news"]
    + FACTUAL_SOURCES["data"]
)
_FACTUAL_GROUPS = ("reference", "news", "data")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _client(timeout: float = HTTP_TIMEOUT, follow_redirects: bool = True) -> httpx.Client:
    return httpx.Client(
        timeout=timeout,
        follow_redirects=follow_redirects,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
        transport=_TRANSPORT,
    )


def _cap(text: str, limit: int) -> tuple[str, bool]:
    """Cut text to at most ``limit`` characters at a word boundary; returns (text, truncated)."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text, False
    cut = text[:limit]
    space = cut.rfind(" ")
    if space > limit * 0.8:
        cut = cut[:space]
    return cut.rstrip() + " …", True


def _int_arg(value, default: int, low: int, high: int) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def _host(url: str) -> str:
    return urlparse(url).netloc.lower().split("@")[-1].split(":")[0].removeprefix("www.")


def _resolve(host: str) -> list[str]:
    """IP addresses a host name resolves to (tests replace this)."""
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def _is_public_host(host: str) -> bool:
    """True when every address the host resolves to is a public internet address."""
    if not host:
        return False
    try:
        addresses = _resolve(host)
    except OSError:
        return False
    if not addresses:
        return False
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global or ip.is_multicast:
            return False
    return True


_URL_RE = re.compile(r"https?://[^\s\"'<>()\[\]{},]+", re.IGNORECASE)


def _extract_urls(text) -> list[str]:
    """Every distinct http(s) URL in any input: a list, a JSON document or plain text."""
    if isinstance(text, (list, dict)):
        text = json.dumps(text)
    found: list[str] = []
    for match in _URL_RE.findall(str(text or "")):
        url = match.rstrip(".;:!?'\"")
        if url not in found:
            found.append(url)
    return found


_robots_cache: dict[str, RobotFileParser | None] = {}
_robots_lock = threading.Lock()


def _robots_allowed(url: str, client: httpx.Client) -> bool:
    """Respect robots.txt. A missing file allows everything; 401/403 forbids everything;
    an unreachable file is treated as allowed."""
    parts = urlparse(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    with _robots_lock:
        cached = _robots_cache.get(origin, ...)
    if cached is ...:
        parser: RobotFileParser | None = RobotFileParser()
        try:
            response = client.get(origin + "/robots.txt", timeout=5.0)
            if response.status_code in (401, 403):
                parser.disallow_all = True
            elif response.status_code >= 400:
                parser = None
            else:
                parser.parse(response.text.splitlines())
        except httpx.HTTPError:
            parser = None
        with _robots_lock:
            _robots_cache[origin] = parser
        cached = parser
    return True if cached is None else cached.can_fetch(USER_AGENT, url)


def _dump(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 1. URL finder
# ---------------------------------------------------------------------------

def _ddgs():
    from ddgs import DDGS  # imported lazily so a missing package only breaks this tool's call

    return DDGS(timeout=10)


# ddgs backends are often rate-limited one at a time; "auto" rotates engines, Bing is the steadiest.
_SEARCH_BACKENDS = ("auto", "bing")
# Web search stops starting new queries after this many seconds and uses what it has
# (or the Wikipedia fallback): blocked engines otherwise make one call take 30+ seconds.
SEARCH_BUDGET_S = 12.0


def _search(engine, method: str, query: str, max_results: int, deadline: float | None = None) -> list:
    """Run one ddgs query, trying the next backend when one returns nothing or fails.
    Past ``deadline`` (a time.monotonic() value) no new query is started."""
    last: Exception | None = None
    for backend in _SEARCH_BACKENDS:
        if deadline is not None and time.monotonic() > deadline:
            break
        try:
            items = getattr(engine, method)(query, max_results=max_results, backend=backend) or []
        except Exception as exc:
            last = exc
            continue
        if items:
            return items
    if last is not None and "no results" not in str(last).lower():
        raise last
    return []


def _wikipedia_urls(phrase: str, limit: int) -> list[dict]:
    """Last resort when web search gives nothing: Wikipedia's own search API."""
    with _client() as client:
        data = _get_json(client, "https://en.wikipedia.org/w/api.php", {
            "action": "query", "format": "json", "formatversion": "2", "list": "search",
            "srsearch": phrase, "srlimit": limit,
        })
    return [{"title": hit.get("title", ""),
             "url": "https://en.wikipedia.org/wiki/" + hit.get("title", "").replace(" ", "_"),
             "source": "en.wikipedia.org"}
            for hit in (data.get("query") or {}).get("search") or []]


def _collect(items, url_key: str, allowed: list[str] | None, seen: set[str],
             results: list[dict], limit: int) -> None:
    for item in items or []:
        if len(results) >= limit:
            return
        if not isinstance(item, dict):
            continue
        url = str(item.get(url_key) or item.get("href") or item.get("url") or "").strip()
        if not url or url in seen:
            continue
        host = _host(url)
        if allowed is not None and not any(host == d or host.endswith(f".{d}") for d in allowed):
            continue
        seen.add(url)
        results.append({"title": str(item.get("title") or "").strip(), "url": url, "source": host or "web"})


@tool
def internet_Search_URL_finder(search_term: str, search: str = "factual", max_results: str = "6") -> str:
    """Search the web for pages about a phrase and return their titles and URLs, preferring free factual sites.

    search picks the sites: factual (reference + news + data, the default), wikipedia,
    reference, news, data, science, or general (the whole web). When the chosen sites give
    nothing, an unfiltered web search is used instead. Returns JSON:
    {phrase, search, results: [{title, url, source}], error?}.
    """
    phrase = search_term
    if isinstance(search_term, dict):
        data = search_term
    else:
        data = {}
        text = str(search_term or "").strip()
        if text.startswith("{"):
            try:
                parsed = json.loads(text)
                data = parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                data = {}
    if data:
        phrase = data.get("search_term") or data.get("query") or data.get("phrase") or data.get("term") or ""
        search = data.get("search") or search
        max_results = data.get("max_results") or max_results
    phrase = " ".join(str(phrase or "").split())

    mode = str(search or "factual").strip().lower()
    if mode not in FACTUAL_SOURCES and mode != "general":
        mode = "factual"
    limit = _int_arg(max_results, 6, 1, 10)

    if not phrase:
        return _dump({"phrase": "", "search": mode, "results": [],
                      "error": "Provide a non-empty phrase in 'search_term'."})

    results: list[dict] = []
    seen: set[str] = set()
    error: str | None = None
    deadline = time.monotonic() + SEARCH_BUDGET_S
    try:
        engine = _ddgs()
        if mode in FACTUAL_SOURCES:
            groups = [FACTUAL_SOURCES[g] for g in _FACTUAL_GROUPS] if mode == "factual" else [FACTUAL_SOURCES[mode]]
            if mode == "factual":
                groups[0] = [d for d in groups[0] if d != "britannica.com"]
            per_group = max(3, limit // len(groups) + 2)
            for group in groups:
                if len(results) >= limit:
                    break
                scoped = f"{phrase} ({' OR '.join(f'site:{d}' for d in group)})"
                method, key = ("news", "url") if mode == "news" else ("text", "href")
                before = len(results)
                try:
                    _collect(_search(engine, method, scoped, per_group, deadline), key, group, seen, results, limit)
                except Exception:  # one failing group should not end the search
                    pass
                # Some engines ignore "site:a OR site:b"; ask the group's top sites one at a time.
                for domain in group[:2] if len(results) == before else ():
                    try:
                        _collect(_search(engine, method, f"{phrase} site:{domain}", per_group, deadline),
                                 key, group, seen, results, min(limit, before + per_group))
                    except Exception:
                        continue
        if not results:
            try:
                _collect(_search(engine, "text", phrase, limit, deadline), "href", None, seen, results, limit)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"

    fallback = None
    if not results:
        try:
            _collect(_wikipedia_urls(phrase, limit), "url", None, seen, results, limit)
            fallback = "wikipedia-api" if results else None
        except Exception as exc:
            error = error or f"{type(exc).__name__}: {exc}"

    out = {"phrase": phrase, "search": mode, "results": results[:limit]}
    if fallback:
        out["note"] = "Web search returned nothing; these come from Wikipedia's search."
    if error and not results:
        out["error"] = error
    return _dump(out)


# ---------------------------------------------------------------------------
# 2. Scraper
# ---------------------------------------------------------------------------

MAX_SCRAPE_URLS = 5
SCRAPE_BUDGET_S = 40.0
MAX_PAGE_BYTES = 2_000_000
SCRAPE_OUTPUT_CAP = 12_000
_MAX_REDIRECTS = 5


def _fetch_html(url: str, client: httpx.Client) -> tuple[str, str]:
    """Fetch one page, checking every redirect hop; returns (final_url, html)."""
    current = url
    for _ in range(_MAX_REDIRECTS + 1):
        parts = urlparse(current)
        if parts.scheme not in ("http", "https"):
            raise ValueError("only http and https links can be read")
        if not _is_public_host(parts.hostname or ""):
            raise ValueError("address is not a public internet host")
        if not _robots_allowed(current, client):
            raise ValueError("the site's robots.txt does not allow reading this page")
        with client.stream("GET", current) as response:
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    raise ValueError(f"redirect without a location (HTTP {response.status_code})")
                current = urljoin(current, location)
                continue
            if response.status_code >= 400:
                raise ValueError(f"HTTP {response.status_code}")
            ctype = response.headers.get("content-type", "").lower()
            if ctype and not any(t in ctype for t in ("text/html", "application/xhtml", "text/plain")):
                raise ValueError(f"not a web page ({ctype.split(';')[0]})")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_PAGE_BYTES:
                    break
            encoding = response.encoding or "utf-8"
            return current, bytes(body[:MAX_PAGE_BYTES]).decode(encoding, errors="replace")
    raise ValueError("too many redirects")


def _strip_tags(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|nav|footer|header|svg)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    return " ".join(text.split())


def _page_text(html: str, url: str) -> tuple[str, str, dict]:
    """(title, main text, metadata) of a page; metadata holds the author, date and site name the
    page declares, when it does (citations are built from them)."""
    title, text, info = "", "", {}
    try:
        import trafilatura

        text = trafilatura.extract(html, url=url, include_comments=False, include_tables=True) or ""
        meta = trafilatura.extract_metadata(html)
        title = (getattr(meta, "title", None) or "") if meta else ""
        for key, attribute in (("author", "author"), ("date", "date"), ("site", "sitename")):
            value = " ".join(str(getattr(meta, attribute, None) or "").split()) if meta else ""
            if value:
                info[key] = value[:200]
    except Exception:
        text = ""
    if not title:
        match = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
        title = " ".join(match.group(1).split()) if match else ""
    if not text.strip():
        text = _strip_tags(html)
    return title.strip(), text.strip(), info


def _scrape_one(url: str) -> dict:
    with _client(follow_redirects=False) as client:
        final_url, html = _fetch_html(url, client)
    title, text, info = _page_text(html, final_url)
    if not text:
        raise ValueError("no readable text on the page")
    return {"url": final_url, "source": _host(final_url), "title": title, **info, "text": text}


@tool
def scrape_urls(urls: str, max_chars_per_page: str = "2500") -> str:
    """Read up to 5 web pages and return each page's main text, without menus or ads.

    urls can be anything containing links: a JSON list, the output of
    internet_Search_URL_finder, or plain text. Pages whose robots.txt forbids reading,
    non-public addresses and non-HTML files are skipped. Returns JSON:
    {pages: [{url, source, title, author?, date?, site?, chars, truncated, text}], failed: [{url, reason}]}.
    """
    found = [u for u in _extract_urls(urls) if urlparse(u).scheme in ("http", "https")]
    skipped = found[MAX_SCRAPE_URLS:]
    targets = found[:MAX_SCRAPE_URLS]
    per_page = _int_arg(max_chars_per_page, 2500, 500, 5000)
    if not targets:
        return _dump({"pages": [], "failed": [],
                      "error": "No http(s) links found in 'urls'. Pass the URLs to read."})

    outcomes: dict[str, dict] = {}
    pool = ThreadPoolExecutor(max_workers=min(5, len(targets)))
    futures = {pool.submit(_scrape_one, url): url for url in targets}
    try:
        for future in as_completed(futures, timeout=SCRAPE_BUDGET_S):
            url = futures[future]
            try:
                outcomes[url] = {"ok": future.result()}
            except Exception as exc:
                reason = str(exc) or type(exc).__name__
                if isinstance(exc, httpx.TimeoutException):
                    reason = "timed out"
                elif isinstance(exc, httpx.HTTPError):
                    reason = f"{type(exc).__name__}: {exc}"
                outcomes[url] = {"error": reason}
    except TimeoutError:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    good = [outcomes[u]["ok"] for u in targets if "ok" in outcomes.get(u, {})]
    # Share the output cap between the pages that worked.
    if good:
        per_page = min(per_page, max(500, (SCRAPE_OUTPUT_CAP - 1500) // len(good)))
    pages = []
    for page in good:
        text, truncated = _cap(page["text"], per_page)
        pages.append({**{k: page[k] for k in ("url", "source", "title")},
                      **{k: page[k] for k in ("author", "date", "site") if page.get(k)},
                      "chars": len(page["text"]), "truncated": truncated, "text": text})
    failed = [{"url": u, "reason": outcomes.get(u, {}).get("error", "timed out")}
              for u in targets if "ok" not in outcomes.get(u, {})]
    failed += [{"url": u, "reason": f"over the {MAX_SCRAPE_URLS}-page limit"} for u in skipped]
    return _dump({"pages": pages, "failed": failed})


# ---------------------------------------------------------------------------
# 3. Factual lookup through free APIs
# ---------------------------------------------------------------------------

LOOKUP_ENTRY_CAP = 1500
LOOKUP_OUTPUT_CAP = 8000


def _get_json(client: httpx.Client, url: str, params: dict) -> dict | list:
    response = client.get(url, params=params)
    response.raise_for_status()
    return response.json()


def _lookup_wikipedia(client, query, limit):
    data = _get_json(client, "https://en.wikipedia.org/w/api.php", {
        "action": "query", "format": "json", "formatversion": "2",
        "generator": "search", "gsrsearch": query, "gsrlimit": limit,
        "prop": "extracts|info", "exintro": "1", "explaintext": "1", "exlimit": "max",
        "inprop": "url", "redirects": "1",
    })
    pages = sorted((data.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 0))
    return [{"title": p.get("title", ""), "url": p.get("fullurl") or
             f"https://en.wikipedia.org/wiki/{p.get('title', '').replace(' ', '_')}",
             "text": p.get("extract", "")} for p in pages]


_WIKIDATA_FACTS = {
    "P31": "instance of", "P17": "country", "P36": "capital", "P569": "date of birth",
    "P570": "date of death", "P571": "founded", "P576": "dissolved", "P1082": "population",
    "P2046": "area", "P6": "head of government", "P35": "head of state", "P856": "website",
    "P106": "occupation", "P27": "citizenship", "P625": "coordinates",
}


def _claim_value(snak: dict):
    value = (snak.get("datavalue") or {}).get("value")
    kind = (snak.get("datavalue") or {}).get("type")
    if kind == "wikibase-entityid":
        return ("entity", value.get("id"))
    if kind == "time":
        return ("text", value.get("time", "").lstrip("+").split("T")[0])
    if kind == "quantity":
        return ("text", value.get("amount", "").lstrip("+"))
    if kind == "globecoordinate":
        return ("text", f"{value.get('latitude')}, {value.get('longitude')}")
    if kind in ("string", "external-id"):
        return ("text", str(value))
    if kind == "monolingualtext":
        return ("text", value.get("text", ""))
    return None


def _lookup_wikidata(client, query, limit):
    api = "https://www.wikidata.org/w/api.php"
    hits = _get_json(client, api, {"action": "wbsearchentities", "search": query, "language": "en",
                                   "format": "json", "limit": limit}).get("search") or []
    ids = [h["id"] for h in hits if h.get("id")]
    if not ids:
        return []
    entities = _get_json(client, api, {"action": "wbgetentities", "ids": "|".join(ids), "format": "json",
                                       "props": "labels|descriptions|claims", "languages": "en"}).get("entities") or {}
    raw: dict[str, dict[str, list]] = {}
    linked: set[str] = set()
    for qid in ids:
        claims = (entities.get(qid) or {}).get("claims") or {}
        facts: dict[str, list] = {}
        for prop, label in _WIKIDATA_FACTS.items():
            for claim in (claims.get(prop) or [])[:3]:
                value = _claim_value(claim.get("mainsnak") or {})
                if value:
                    facts.setdefault(label, []).append(value)
                    if value[0] == "entity":
                        linked.add(value[1])
        raw[qid] = facts
    labels: dict[str, str] = {}
    linked_ids = sorted(linked)
    for start in range(0, len(linked_ids), 50):
        chunk = _get_json(client, api, {"action": "wbgetentities", "ids": "|".join(linked_ids[start:start + 50]),
                                        "format": "json", "props": "labels", "languages": "en"}).get("entities") or {}
        for eid, ent in chunk.items():
            labels[eid] = ((ent.get("labels") or {}).get("en") or {}).get("value", eid)
    results = []
    for qid in ids:
        ent = entities.get(qid) or {}
        facts = {label: ", ".join(labels.get(v, v) if kind == "entity" else v for kind, v in values)
                 for label, values in raw[qid].items()}
        results.append({
            "title": ((ent.get("labels") or {}).get("en") or {}).get("value", qid),
            "url": f"https://www.wikidata.org/wiki/{qid}",
            "text": ((ent.get("descriptions") or {}).get("en") or {}).get("value", ""),
            "data": facts,
        })
    return results


def _lookup_scholar(client, query, limit):
    data = _get_json(client, "https://api.openalex.org/works", {"search": query, "per-page": limit})
    results = []
    for work in data.get("results") or []:
        inverted = work.get("abstract_inverted_index") or {}
        positions = sorted((pos, word) for word, spots in inverted.items() for pos in spots)
        authorships = work.get("authorships") or []
        # APA 7 lists up to 20 authors; with more, the first 19 and the last (author_count says so).
        listed = authorships if len(authorships) <= 20 else authorships[:19] + authorships[-1:]
        authors = [a.get("author", {}).get("display_name", "") for a in listed]
        biblio = work.get("biblio") or {}
        pages = "-".join(p for p in (biblio.get("first_page"), biblio.get("last_page")) if p)
        source = ((work.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
        # Everything an APA reference needs, so the model never has to fill gaps from memory.
        citation = {"year": work.get("publication_year"), "authors": ", ".join(a for a in authors if a),
                    "author_count": len(authorships), "journal": source, "volume": biblio.get("volume"),
                    "issue": biblio.get("issue"), "pages": pages, "doi": work.get("doi"),
                    "cited_by": work.get("cited_by_count")}
        results.append({
            "title": work.get("display_name") or work.get("title") or "",
            "url": work.get("doi") or work.get("id") or "",
            "text": " ".join(word for _, word in positions),
            "data": {k: v for k, v in citation.items() if v not in (None, "")},
        })
    return results


_ATOM = {"a": "http://www.w3.org/2005/Atom"}


def _lookup_arxiv(client, query, limit):
    response = client.get("https://export.arxiv.org/api/query",
                          params={"search_query": f"all:{query}", "max_results": limit})
    response.raise_for_status()
    root = ET.fromstring(response.content)
    results = []
    for entry in root.findall("a:entry", _ATOM):
        def field(name):
            node = entry.find(f"a:{name}", _ATOM)
            return " ".join((node.text or "").split()) if node is not None else ""
        authors = [" ".join((a.findtext("a:name", "", _ATOM)).split()) for a in entry.findall("a:author", _ATOM)][:5]
        results.append({"title": field("title"), "url": field("id"), "text": field("summary"),
                        "data": {"published": field("published")[:10], "authors": ", ".join(authors)}})
    return results


def _lookup_pubmed(client, query, limit):
    base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    ids = (_get_json(client, base + "esearch.fcgi", {"db": "pubmed", "term": query, "retmode": "json",
                                                     "retmax": limit}).get("esearchresult") or {}).get("idlist") or []
    if not ids:
        return []
    response = client.get(base + "efetch.fcgi", params={"db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
    response.raise_for_status()
    root = ET.fromstring(response.content)
    results = []
    for article in root.findall(".//PubmedArticle"):
        pmid = article.findtext(".//PMID", "")
        title = "".join(article.find(".//ArticleTitle").itertext()) if article.find(".//ArticleTitle") is not None else ""
        abstract = " ".join("".join(node.itertext()) for node in article.findall(".//Abstract/AbstractText"))
        year = article.findtext(".//PubDate/Year", "") or article.findtext(".//PubDate/MedlineDate", "")[:4]
        results.append({"title": " ".join(title.split()), "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                        "text": " ".join(abstract.split()), "data": {"year": year,
                        "journal": article.findtext(".//Journal/Title", "")}})
    return results


# Longer phrases first so "gdp per capita" wins over "gdp".
_WB_INDICATORS = [
    ("gdp per capita", "NY.GDP.PCAP.CD"), ("gdp growth", "NY.GDP.MKTP.KD.ZG"), ("gdp", "NY.GDP.MKTP.CD"),
    ("life expectancy", "SP.DYN.LE00.IN"), ("population", "SP.POP.TOTL"),
    ("inflation", "FP.CPI.TOTL.ZG"), ("unemployment", "SL.UEM.TOTL.ZS"),
    ("literacy", "SE.ADT.LITR.ZS"), ("poverty", "SI.POV.DDAY"), ("internet", "IT.NET.USER.ZS"),
    ("electricity", "EG.ELC.ACCS.ZS"), ("exports", "NE.EXP.GNFS.CD"), ("imports", "NE.IMP.GNFS.CD"),
    ("debt", "GC.DOD.TOTL.GD.ZS"), ("fertility", "SP.DYN.TFRT.IN"), ("infant mortality", "SP.DYN.IMRT.IN"),
]
_wb_countries: dict[str, str] = {}


def _wb_country(client, query: str) -> tuple[str, str] | None:
    if not _wb_countries:
        data = _get_json(client, "https://api.worldbank.org/v2/country", {"format": "json", "per_page": 400})
        for c in (data[1] if isinstance(data, list) and len(data) > 1 else []) or []:
            if (c.get("region") or {}).get("value") != "Aggregates" or c.get("id") == "WLD":
                _wb_countries[c["name"].lower()] = c["id"]
    text = " " + re.sub(r"[^\w\s]", " ", query.lower()) + " "
    for name in sorted(_wb_countries, key=len, reverse=True):
        if f" {name} " in text:
            return name, _wb_countries[name]
    # ISO3 codes count only when written in capitals ("GDP MEX"), so "can" is not Canada.
    codes = set(_wb_countries.values())
    for token in re.findall(r"\b[A-Z]{3}\b", query):
        if token in codes and token != "GDP":
            return token.lower(), token
    return None


def _lookup_worldbank(client, query, limit):
    lowered = query.lower()
    indicator = next((code for phrase, code in _WB_INDICATORS if phrase in lowered), None)
    if not indicator:
        raise ValueError("Name an indicator: " + ", ".join(p for p, _ in _WB_INDICATORS) + ".")
    country = _wb_country(client, query)
    if not country:
        raise ValueError("Name a country, for example 'GDP Mexico'.")
    data = _get_json(client, f"https://api.worldbank.org/v2/country/{country[1]}/indicator/{indicator}",
                     {"format": "json", "mrv": 5})
    rows = data[1] if isinstance(data, list) and len(data) > 1 and data[1] else []
    if not rows:
        return []
    series = {r.get("date"): r.get("value") for r in rows}
    first = rows[0]
    return [{
        "title": f"{(first.get('indicator') or {}).get('value', indicator)} - {(first.get('country') or {}).get('value', '')}",
        "url": f"https://data.worldbank.org/indicator/{indicator}?locations={first.get('countryiso3code') or country[1]}",
        "text": "",
        "data": series,
    }]


def _lookup_books(client, query, limit):
    data = _get_json(client, "https://openlibrary.org/search.json",
                     {"q": query, "limit": limit, "fields": "key,title,author_name,first_publish_year,subject"})
    return [{"title": d.get("title", ""), "url": f"https://openlibrary.org{d.get('key', '')}",
             "text": ", ".join((d.get("subject") or [])[:10]),
             "data": {"authors": ", ".join((d.get("author_name") or [])[:3]),
                      "first_published": d.get("first_publish_year")}}
            for d in data.get("docs") or []]


def _lookup_news(client, query, limit):
    # GDELT is slow; give it longer than the other sources.
    response = client.get("https://api.gdeltproject.org/api/v2/doc/doc", timeout=25.0,
                          params={"query": query, "mode": "artlist", "format": "json",
                                  "maxrecords": max(limit, 3), "sort": "datedesc"})
    response.raise_for_status()
    try:
        data = response.json()
    except ValueError:  # GDELT answers rate limits and bad queries with plain text
        raise ValueError(" ".join(response.text.split())[:200] or "GDELT returned no data")
    return [{"title": a.get("title", ""), "url": a.get("url", ""), "text": "",
             "data": {"date": a.get("seendate", ""), "site": a.get("domain", "")}}
            for a in (data.get("articles") or [])[:limit]]


_LOOKUPS = {
    "wikipedia": _lookup_wikipedia,
    "wikidata": _lookup_wikidata,
    "scholar": _lookup_scholar,
    "arxiv": _lookup_arxiv,
    "pubmed": _lookup_pubmed,
    "worldbank": _lookup_worldbank,
    "books": _lookup_books,
    "news": _lookup_news,
}


@tool
def factual_lookup(query: str, source: str = "wikipedia", max_results: str = "3") -> str:
    """Look up facts in free public databases and return short texts with their URLs, no scraping needed.

    source: wikipedia (article intros, the default), wikidata (structured facts such as
    dates, population, capital), scholar (OpenAlex papers with abstracts), arxiv (science
    preprints), pubmed (medical abstracts), worldbank (country statistics, e.g.
    'GDP per capita Mexico'), books (Open Library), news (recent articles via GDELT).
    Returns JSON: {query, source, results: [{title, url, text, data?}], error?}.
    """
    text = " ".join(str(query or "").split())
    name = str(source or "wikipedia").strip().lower()
    limit = _int_arg(max_results, 3, 1, 10)
    out: dict = {"query": text, "source": name, "results": []}
    if not text:
        out["error"] = "Provide a non-empty 'query'."
        return _dump(out)
    lookup = _LOOKUPS.get(name)
    if lookup is None:
        out["error"] = f"Unknown source '{name}'. Use one of: {', '.join(_LOOKUPS)}."
        return _dump(out)
    try:
        with _client() as client:
            results = lookup(client, text, limit)[:limit]
    except Exception as exc:
        if isinstance(exc, httpx.HTTPStatusError):
            message = f"HTTP {exc.response.status_code} from {_host(str(exc.request.url))}"
        elif isinstance(exc, httpx.TimeoutException):
            message = "the source timed out"
        else:
            message = str(exc) or type(exc).__name__
        out["error"] = message
        return _dump(out)

    budget = LOOKUP_OUTPUT_CAP
    for item in results:
        entry_cap = max(200, min(LOOKUP_ENTRY_CAP, budget // max(1, len(results))))
        item["text"], _ = _cap(str(item.get("text") or ""), entry_cap)
        if not item.get("data"):
            item.pop("data", None)
        out["results"].append(item)
    if not out["results"]:
        out["error"] = "Nothing found. Try other words or another source."
    return _dump(out)
