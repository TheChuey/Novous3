"""Web research tools: the URL finder (ddgs stubbed), the page scraper and the free-API factual
lookup (httpx stubbed with MockTransport). Nothing here touches the network."""

import json

import httpx
import pytest

from tools import web_tools as w


# --- helpers ---------------------------------------------------------------------------------

class FakeDDGS:
    """Answers ddgs queries from a function of (method, query, backend) -> list of hits."""

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def text(self, query, max_results=10, backend="auto"):
        self.calls.append(("text", query, backend))
        return self.answer("text", query, backend)[:max_results]

    def news(self, query, max_results=10, backend="auto"):
        self.calls.append(("news", query, backend))
        return self.answer("news", query, backend)[:max_results]


@pytest.fixture
def ddgs(monkeypatch):
    def install(answer):
        fake = FakeDDGS(answer)
        monkeypatch.setattr(w, "_ddgs", lambda: fake)
        return fake
    return install


@pytest.fixture
def web(monkeypatch):
    """Route every httpx request to handler(request); every host counts as public."""
    def install(handler):
        monkeypatch.setattr(w, "_TRANSPORT", httpx.MockTransport(handler))
        monkeypatch.setattr(w, "_resolve", lambda host: ["93.184.216.34"])
        w._robots_cache.clear()
        w._wb_countries.clear()
    yield install
    w._robots_cache.clear()
    w._wb_countries.clear()


def html_page(title, body):
    return f"<html><head><title>{title}</title></head><body><article><h1>{title}</h1>" \
           f"<p>{body}</p></article><nav>menu menu</nav></body></html>"


def hits(*urls):
    return [{"title": f"T{i}", "href": u, "url": u} for i, u in enumerate(urls)]


# --- 1. internet_Search_URL_finder -----------------------------------------------------------

def test_search_needs_a_phrase(ddgs):
    ddgs(lambda *a: [])
    out = json.loads(w.internet_Search_URL_finder("   "))
    assert out["results"] == [] and "search_term" in out["error"]


def test_search_reads_a_json_object_argument(ddgs):
    fake = ddgs(lambda m, q, b: hits("https://en.wikipedia.org/wiki/Moon"))
    out = json.loads(w.internet_Search_URL_finder('{"query": "the  Moon", "search": "wikipedia", "max_results": 2}'))
    assert out["phrase"] == "the Moon" and out["search"] == "wikipedia"
    assert out["results"][0]["url"] == "https://en.wikipedia.org/wiki/Moon"
    assert "site:en.wikipedia.org" in fake.calls[0][1]


def test_search_unknown_mode_becomes_factual_and_filters_domains(ddgs):
    ddgs(lambda m, q, b: hits("https://www.npr.org/a", "https://spam.example.com/x",
                              "https://www.npr.org/a", "https://news.bbc.com/b"))
    out = json.loads(w.internet_Search_URL_finder("topic", "nonsense", "10"))
    assert out["search"] == "factual"
    urls = [r["url"] for r in out["results"]]
    assert "https://spam.example.com/x" not in urls
    assert urls.count("https://www.npr.org/a") == 1          # de-duplicated
    assert {r["source"] for r in out["results"]} <= {"npr.org", "news.bbc.com"}


def test_search_factual_mix_leaves_out_britannica(ddgs):
    fake = ddgs(lambda *a: [])
    w.internet_Search_URL_finder("topic")
    assert all("britannica" not in q for _, q, _ in fake.calls)


def test_search_falls_back_to_an_unfiltered_search(ddgs):
    def answer(method, query, backend):
        return [] if "site:" in query else hits("https://anything.example.org/page")
    ddgs(answer)
    out = json.loads(w.internet_Search_URL_finder("rare topic", "reference"))
    assert [r["source"] for r in out["results"]] == ["anything.example.org"]


def test_search_tries_bing_when_auto_returns_nothing(ddgs):
    fake = ddgs(lambda m, q, b: hits("https://en.wikipedia.org/wiki/X") if b == "bing" else [])
    out = json.loads(w.internet_Search_URL_finder("x", "wikipedia"))
    assert out["results"] and ("text", fake.calls[1][1], "bing") in fake.calls


def test_search_uses_wikipedia_api_when_web_search_is_down(ddgs, web):
    ddgs(lambda *a: (_ for _ in ()).throw(RuntimeError("blocked")))
    web(lambda req: httpx.Response(200, json={"query": {"search": [{"title": "Hubble Space Telescope"}]}}))
    out = json.loads(w.internet_Search_URL_finder("hubble"))
    assert out["results"][0]["url"] == "https://en.wikipedia.org/wiki/Hubble_Space_Telescope"
    assert "Wikipedia" in out["note"]


def test_search_clamps_max_results(ddgs):
    ddgs(lambda m, q, b: hits(*[f"https://site{i}.example.com/" for i in range(30)]))
    out = json.loads(w.internet_Search_URL_finder("x", "general", "99"))
    assert len(out["results"]) == 10
    out = json.loads(w.internet_Search_URL_finder("x", "general", "abc"))
    assert len(out["results"]) == 6


# --- 2. scrape_urls --------------------------------------------------------------------------

def site(pages, robots=None):
    """A fake web: url -> (status, content-type, body)."""
    def handler(request):
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text=robots or "") if robots else httpx.Response(404)
        status, ctype, body = pages.get(url, (404, "text/html", "missing"))
        headers = {"content-type": ctype}
        if 300 <= status < 400:
            headers["location"] = body
            body = ""
        return httpx.Response(status, headers=headers, text=body)
    return handler


def test_extract_urls_from_search_json_and_text():
    search_json = json.dumps({"results": [{"url": "https://a.org/x"}, {"url": "https://b.org/y"}]})
    assert w._extract_urls(search_json) == ["https://a.org/x", "https://b.org/y"]
    assert w._extract_urls("see https://a.org/x, and (https://c.org/z).") == ["https://a.org/x", "https://c.org/z"]


def test_scrape_reads_main_text(web):
    body = "The telescope was launched in 1990 and has made many discoveries. " * 5
    web(site({"https://a.org/x": (200, "text/html; charset=utf-8", html_page("Hubble", body))}))
    out = json.loads(w.scrape_urls(json.dumps({"results": [{"url": "https://a.org/x"}]})))
    page = out["pages"][0]
    assert page["url"] == "https://a.org/x" and page["source"] == "a.org"
    assert "launched in 1990" in page["text"] and "menu menu" not in page["text"]
    assert out["failed"] == []


def test_scrape_returns_the_author_date_and_site_a_page_declares(web):
    body = "Microplastics were found in human blood samples in a new study. " * 6
    page = html_page("Plastic in blood", body).replace(
        "<head>", '<head><meta name="author" content="Jane Doe"><meta property="og:site_name" content="Example News">'
                  '<meta property="article:published_time" content="2023-05-04">')
    web(site({"https://news.example.org/a": (200, "text/html", page)}))
    found = json.loads(w.scrape_urls("https://news.example.org/a"))["pages"][0]
    assert found["author"] == "Jane Doe" and found["date"].startswith("2023-05-04") and found["site"] == "Example News"
    web(site({"https://a.org/x": (200, "text/html", html_page("Plain", body))}))
    plain = json.loads(w.scrape_urls("https://a.org/x"))["pages"][0]
    assert "author" not in plain, "only what the page declares"


def test_scrape_needs_links(web):
    web(site({}))
    out = json.loads(w.scrape_urls("no links here"))
    assert out["pages"] == [] and "No http" in out["error"]


def test_scrape_caps_the_number_of_pages(web):
    pages = {f"https://s{i}.org/": (200, "text/html", html_page(f"P{i}", "words " * 50)) for i in range(7)}
    web(site(pages))
    out = json.loads(w.scrape_urls(" ".join(pages)))
    assert len(out["pages"]) == 5
    assert [f["reason"] for f in out["failed"]] == ["over the 5-page limit"] * 2


def test_scrape_refuses_private_addresses(web, monkeypatch):
    web(site({"http://intranet.local/": (200, "text/html", html_page("secret", "secret " * 40))}))
    monkeypatch.setattr(w, "_resolve", lambda host: ["10.0.0.5"])
    out = json.loads(w.scrape_urls("http://intranet.local/"))
    assert out["pages"] == [] and "public" in out["failed"][0]["reason"]


def test_scrape_refuses_redirects_to_private_addresses(web, monkeypatch):
    web(site({"https://a.org/go": (302, "text/html", "http://127.0.0.1/admin")}))
    monkeypatch.setattr(w, "_resolve", lambda host: ["127.0.0.1"] if host == "127.0.0.1" else ["93.184.216.34"])
    out = json.loads(w.scrape_urls("https://a.org/go"))
    assert out["pages"] == [] and "public" in out["failed"][0]["reason"]


def test_scrape_respects_robots_txt(web):
    web(site({"https://a.org/private/x": (200, "text/html", html_page("x", "y " * 40))},
             robots="User-agent: *\nDisallow: /private/"))
    out = json.loads(w.scrape_urls("https://a.org/private/x"))
    assert out["pages"] == [] and "robots.txt" in out["failed"][0]["reason"]


def test_scrape_rejects_non_html_and_reports_http_errors(web):
    web(site({"https://a.org/file.pdf": (200, "application/pdf", "%PDF"),
              "https://a.org/gone": (500, "text/html", "oops")}))
    out = json.loads(w.scrape_urls("https://a.org/file.pdf https://a.org/gone"))
    reasons = {f["url"]: f["reason"] for f in out["failed"]}
    assert "not a web page" in reasons["https://a.org/file.pdf"]
    assert reasons["https://a.org/gone"] == "HTTP 500"


def test_scrape_truncates_each_page_and_the_whole_output(web):
    pages = {f"https://s{i}.org/": (200, "text/html", html_page(f"P{i}", "longword " * 3000)) for i in range(5)}
    web(site(pages))
    out = json.loads(w.scrape_urls(" ".join(pages), "5000"))
    assert all(p["truncated"] for p in out["pages"])
    assert sum(len(p["text"]) for p in out["pages"]) <= w.SCRAPE_OUTPUT_CAP
    out = json.loads(w.scrape_urls("https://s0.org/", "600"))
    assert len(out["pages"][0]["text"]) <= 602


# --- 3. factual_lookup -----------------------------------------------------------------------

def test_lookup_rejects_unknown_source_and_empty_query(web):
    web(lambda req: httpx.Response(500))
    assert "Unknown source" in json.loads(w.factual_lookup("x", "myspace"))["error"]
    assert "non-empty" in json.loads(w.factual_lookup("  "))["error"]


def test_lookup_wikipedia(web):
    web(lambda req: httpx.Response(200, json={"query": {"pages": [
        {"index": 2, "title": "B", "fullurl": "https://en.wikipedia.org/wiki/B", "extract": "Second."},
        {"index": 1, "title": "A", "fullurl": "https://en.wikipedia.org/wiki/A", "extract": "First. " * 600},
    ]}}))
    out = json.loads(w.factual_lookup("a", "wikipedia", "2"))
    assert [r["title"] for r in out["results"]] == ["A", "B"]
    assert len(out["results"][0]["text"]) <= w.LOOKUP_ENTRY_CAP + 2
    assert "data" not in out["results"][0]


def test_lookup_wikidata_labels_linked_items(web):
    def handler(req):
        params = dict(req.url.params)
        if params.get("action") == "wbsearchentities":
            return httpx.Response(200, json={"search": [{"id": "Q1"}]})
        if params.get("props") == "labels":
            return httpx.Response(200, json={"entities": {"Q5": {"labels": {"en": {"value": "human"}}}}})
        return httpx.Response(200, json={"entities": {"Q1": {
            "labels": {"en": {"value": "Ada Lovelace"}}, "descriptions": {"en": {"value": "mathematician"}},
            "claims": {
                "P31": [{"mainsnak": {"datavalue": {"type": "wikibase-entityid", "value": {"id": "Q5"}}}}],
                "P569": [{"mainsnak": {"datavalue": {"type": "time", "value": {"time": "+1815-12-10T00:00:00Z"}}}}],
            }}}})
    web(handler)
    result = json.loads(w.factual_lookup("Ada Lovelace", "wikidata"))["results"][0]
    assert result["url"] == "https://www.wikidata.org/wiki/Q1"
    assert result["data"] == {"instance of": "human", "date of birth": "1815-12-10"}


def test_lookup_scholar_rebuilds_the_abstract(web):
    web(lambda req: httpx.Response(200, json={"results": [{
        "display_name": "Paper", "doi": "https://doi.org/10.1/x", "publication_year": 2020,
        "abstract_inverted_index": {"world": [1], "hello": [0]}, "authorships": [], "cited_by_count": 3}]}))
    result = json.loads(w.factual_lookup("x", "scholar"))["results"][0]
    assert result["text"] == "hello world" and result["data"]["year"] == 2020


def test_lookup_scholar_returns_everything_an_apa_reference_needs(web):
    web(lambda req: httpx.Response(200, json={"results": [{
        "display_name": "Plastics in people", "doi": "https://doi.org/10.1/y", "publication_year": 2021,
        "authorships": [{"author": {"display_name": "Ann Lee"}}, {"author": {"display_name": "Bo Kim"}}],
        "biblio": {"volume": "371", "issue": "6530", "first_page": "672", "last_page": "674"},
        "primary_location": {"source": {"display_name": "Science"}}}]}))
    data = json.loads(w.factual_lookup("x", "scholar"))["results"][0]["data"]
    assert data == {"year": 2021, "authors": "Ann Lee, Bo Kim", "author_count": 2, "journal": "Science",
                    "volume": "371", "issue": "6530", "pages": "672-674", "doi": "https://doi.org/10.1/y"}


def test_lookup_scholar_keeps_the_last_author_of_a_long_list(web):
    people = [{"author": {"display_name": f"Author {chr(65 + i)} Person{i}"}} for i in range(25)]
    web(lambda req: httpx.Response(200, json={"results": [{
        "display_name": "Big study", "doi": "https://doi.org/10.1/z", "publication_year": 2020, "authorships": people}]}))
    data = json.loads(w.factual_lookup("x", "scholar"))["results"][0]["data"]
    names = data["authors"].split(", ")
    assert len(names) == 20 and names[18] == "Author S Person18" and names[19] == "Author Y Person24"
    assert data["author_count"] == 25


def test_lookup_arxiv_parses_atom(web):
    atom = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1</id>
    <title> Dark  matter </title><summary>About it.</summary><published>2020-01-02T00:00:00Z</published>
    <author><name>A. Author</name></author></entry></feed>"""
    web(lambda req: httpx.Response(200, text=atom, headers={"content-type": "application/atom+xml"}))
    result = json.loads(w.factual_lookup("dark matter", "arxiv"))["results"][0]
    assert result == {"title": "Dark matter", "url": "http://arxiv.org/abs/1", "text": "About it.",
                      "data": {"published": "2020-01-02", "authors": "A. Author"}}


def test_lookup_worldbank_matches_indicator_and_country(web):
    def handler(req):
        path = req.url.path
        if path == "/v2/country":
            return httpx.Response(200, json=[{}, [
                {"id": "MEX", "name": "Mexico", "region": {"value": "Latin America & Caribbean"}},
                {"id": "CAN", "name": "Canada", "region": {"value": "North America"}},
            ]])
        assert path == "/v2/country/MEX/indicator/NY.GDP.PCAP.CD"
        return httpx.Response(200, json=[{}, [
            {"date": "2024", "value": 13000.5, "countryiso3code": "MEX",
             "indicator": {"value": "GDP per capita"}, "country": {"value": "Mexico"}}]])
    web(handler)
    result = json.loads(w.factual_lookup("what can GDP per capita in Mexico be", "worldbank"))["results"][0]
    assert result["data"] == {"2024": 13000.5} and "MEX" in result["url"]


def test_lookup_worldbank_explains_what_it_needs(web):
    web(lambda req: httpx.Response(200, json=[{}, [{"id": "MEX", "name": "Mexico", "region": {"value": "x"}}]]))
    assert "indicator" in json.loads(w.factual_lookup("Mexico", "worldbank"))["error"]
    assert "country" in json.loads(w.factual_lookup("GDP of Atlantis", "worldbank"))["error"]


def test_lookup_reports_http_errors_and_empty_results(web):
    web(lambda req: httpx.Response(429))
    assert json.loads(w.factual_lookup("x", "news"))["error"] == "HTTP 429 from api.gdeltproject.org"
    web(lambda req: httpx.Response(200, json={"docs": []}))
    assert "Nothing found" in json.loads(w.factual_lookup("x", "books"))["error"]


def test_tools_are_registered_with_string_parameters():
    from core_engine.logic_core_engine import tool_catalog
    # A clean reload: this test module already imported web_tools, which registered its tools once.
    tool_catalog.load_tools(reload=True)
    for name in ("internet_Search_URL_finder", "scrape_urls", "factual_lookup"):
        assert name in tool_catalog.registry, name
    assert not any("web_tools" in key for key in tool_catalog.load_errors)


def test_workbench_gets_a_runnable_copy_of_each_plugin_tool():
    """Opening a web tool in the Tool Workbench brings the file's helpers along, leaves the other
    tools and the Novous `tool` import out, and puts the chosen tool first among public functions."""
    from test_environment.logic_test_environment import tool_workbench

    for name in ("internet_Search_URL_finder", "scrape_urls", "factual_lookup"):
        source = tool_workbench.get_custom_tool_source(name)["test_source"]
        assert tool_workbench.get_function_definition(source).name == name
        assert "FACTUAL_SOURCES" in source and "def _dump" in source
        assert "core_engine" not in source and "@tool" not in source
        others = {"internet_Search_URL_finder", "scrape_urls", "factual_lookup"} - {name}
        assert not any(f"def {other}(" in source for other in others)
        compile(source, name, "exec")


def test_workbench_leaves_other_tools_as_a_single_function():
    from test_environment.logic_test_environment import tool_workbench

    assert tool_workbench.plugin_test_source("tools/promoted_tools.py", "ask_user_window") is None
    assert tool_workbench.plugin_test_source("tools/logic_tools.py", "read_file") is None
