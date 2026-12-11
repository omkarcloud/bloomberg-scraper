"""Offline tests for bloomberg/api.py: the endpoint functions on the
fixtures, with the transport and the cache replaced by stand-ins.

    python -m pytest bloomberg/test_api.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from bloomberg import api, fetch, schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def raw(name):
    path = os.path.join(FIXTURES, name)
    if os.path.exists(path + ".gz"):
        with gzip.open(path + ".gz", "rt", encoding="utf-8") as f:
            return f.read()
    with open(path, encoding="utf-8") as f:
        return f.read()


def load(name):
    return json.loads(raw(name))


def params(schema, query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


@pytest.fixture
def calls(monkeypatch):
    """Every fetch_* of api.py recorded and answered from `answers` ({function
    name: a payload, an exception to raise, or a function of the call's
    args}); the cache is a dict, so a second call shows what was kept."""
    made, answers, stored = [], {}, {}

    def stand_in(name):
        def call(*args, **kwargs):
            made.append((name, args))
            answer = answers[name]
            if callable(answer) and not isinstance(answer, type):
                answer = answer(*args, **kwargs)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return call

    for name in dir(api):
        if name.startswith("fetch_"):
            monkeypatch.setattr(api, name, stand_in(name))

    def cached_call(namespace, data, fn, ttl):
        key = (namespace, json.dumps(data, sort_keys=True))
        if key not in stored:
            result = fn(**data)
            if isinstance(result, api.DontCache):
                return result.data
            assert ttl, f"{namespace} has no TTL"
            stored[key] = result
        return stored[key]

    monkeypatch.setattr(api, "cached_call", cached_call)
    monkeypatch.setattr(config, "BLOOMBERG_FULL_ARTICLE_BODY", False)
    monkeypatch.setattr(config, "BLOOMBERG_SHOW_UNSHOWN_FIELDS", False)
    made_calls = type("Calls", (), {"made": made, "answers": answers, "stored": stored,
                                    "names": lambda self: [name for name, _ in made]})()
    return made_calls


# ---- articles ------------------------------------------------------------------------

def test_search_by_relevance(calls):
    calls.answers["fetch_search"] = load("search_nvidia_page_2.json")
    answer = api.articles_search(**params(schemas.ArticlesSearchSchema, {"query": "nvidia", "page": "2"}))
    assert calls.made == [("fetch_search", ("nvidia", 2, None, None, None, None))]
    assert answer["total_found"] == 5164 and len(answer["results"]) == 10 and answer["sort"] == "relevance"
    assert answer["pagination"] == {"page": 2, "items_per_page": 10, "total_pages": 517, "total_count": 5164}
    assert list(answer)[:7] == ["query", "sort", "type", "published", "date_from", "date_to", "total_found"]


def test_search_filters_reach_the_site_in_its_own_words(calls):
    calls.answers["fetch_search"] = load("search_nvidia_newest.json")
    query = {"query": "nvidia", "sort": "newest", "type": "graphics", "date_from": "2026-01-01", "date_to": "2026-01-31"}
    answer = api.articles_search(**params(schemas.ArticlesSearchSchema, query))
    # the site's end is the first day left out; date_to is the last day kept
    assert calls.made == [("fetch_search", ("nvidia", 1, "time:desc", "Interactive", "2026-01-01", "2026-02-01"))]
    assert answer["pagination"] == {"page": 1, "items_per_page": 100, "total_pages": 1, "total_count": 100}
    assert answer["total_found"] == 5168
    calls.made.clear()
    api.articles_search(**params(schemas.ArticlesSearchSchema, {"query": "x", "published": "week", "sort": "oldest"}))
    assert calls.made == [("fetch_search", ("x", 1, "time:asc", None, "-1w", None))]


def test_search_with_no_result_is_an_empty_page(calls):
    calls.answers["fetch_search"] = load("search_no_result.json")
    answer = api.articles_search(**params(schemas.ArticlesSearchSchema, {"query": "zzqxjwkv"}))
    assert answer["results"] == [] and answer["pagination"]["total_pages"] == 0 and answer["total_found"] == 0
    calls.answers["fetch_search"] = load("search_past_end.json")
    answer = api.articles_search(**params(schemas.ArticlesSearchSchema, {"query": "nvidia", "page": "518"}))
    assert answer["results"] == [] and answer["pagination"]["total_pages"] == 517


def test_search_pages_end_at_the_last_page_the_schema_takes(calls):
    calls.answers["fetch_search"] = {**load("search_nvidia_page_2.json"), "total": 50000}
    last = schemas.MAX_SEARCH_PAGE
    answer = api.articles_search(**params(schemas.ArticlesSearchSchema, {"query": "bank", "page": str(last)}))
    assert answer["pagination"] == {"page": last, "items_per_page": 10, "total_pages": last, "total_count": 50000}
    assert answer["total_found"] == 50000


def test_search_date_to_on_the_calendars_last_day_is_no_end(calls):
    calls.answers["fetch_search"] = load("search_no_result.json")
    api.articles_search(**params(schemas.ArticlesSearchSchema, {"query": "x", "date_to": "9999-12-31"}))
    assert calls.made == [("fetch_search", ("x", 1, None, None, None, None))]
    calls.made.clear()
    api.articles_search(**params(schemas.ArticlesSearchSchema, {"query": "x", "date_to": "9999-12-30"}))
    assert calls.made == [("fetch_search", ("x", 1, None, None, None, "9999-12-31"))]


def test_details_by_id(calls):
    calls.answers["fetch_story"] = load("story_article.json")
    answer = api.articles_details(**params(schemas.ArticleSchema, {"article": "TPS720KJH6V800"}))
    assert answer["id"] == "TPS720KJH6V800" and answer["is_body_truncated"] is True
    assert "ai_summary" not in answer and "read_aloud" not in answer
    api.articles_details(**params(schemas.ArticleSchema, {"article": "tps720kjh6v800"}))
    assert calls.names() == ["fetch_story"]                     # the second answer came from the cache


def test_details_follow_the_config_switches(calls, monkeypatch):
    monkeypatch.setattr(config, "BLOOMBERG_FULL_ARTICLE_BODY", True)
    monkeypatch.setattr(config, "BLOOMBERG_SHOW_UNSHOWN_FIELDS", True)
    calls.answers["fetch_story"] = load("story_article.json")
    answer = api.articles_details(article={"id": "TPS720KJH6V800"})
    assert answer["is_body_truncated"] is False and len(answer["body"].split("\n\n")) > 20     # every block, not two
    assert answer["read_aloud"]["audio_link"].endswith(".mp3") and len(answer["ai_summary"]) == 3


def test_details_by_link_asks_which_story_it_is_once(calls):
    calls.answers["fetch_story_by_slug"] = load("story_by_slug.json")
    calls.answers["fetch_story"] = load("story_article.json")
    link = "https://www.bloomberg.com/news/articles/2026-12-09/nvidia-files-latest-quarterly-report-before-final-sec-deadline"
    answer = api.articles_details(**params(schemas.ArticleSchema, {"article": link}))
    assert answer["id"] == "TPS720KJH6V800"
    assert calls.made == [
        ("fetch_story_by_slug", ("2026-12-09/nvidia-files-latest-quarterly-report-before-final-sec-deadline",)),
        ("fetch_story", ("TPS720KJH6V800",))]
    api.articles_details(**params(schemas.ArticleSchema, {"article": link + "?srnd=homepage"}))
    assert len(calls.made) == 2


def test_details_by_link_reads_the_page_when_the_slug_call_knows_no_story(calls):
    calls.answers["fetch_story_by_slug"] = fetch.BloombergNotFound("story not found")
    calls.answers["fetch_story_page"] = raw("story_page_article.html")
    calls.answers["fetch_story"] = load("story_article.json")
    answer = api.articles_details(article={"slug": "2026-12-09/x", "path": "/news/articles/2026-12-09/x"})
    assert answer["id"] == "TPS720KJH6V800"
    assert calls.names() == ["fetch_story_by_slug", "fetch_story_page", "fetch_story"]
    assert calls.made[1][1] == ("/news/articles/2026-12-09/x",)


def test_details_unknown(calls):
    calls.answers["fetch_story"] = fetch.BloombergNotFound("story ZZZZZZZZZZZZ00 not found")
    with pytest.raises(fetch.BloombergNotFound) as e:
        api.articles_details(article={"id": "ZZZZZZZZZZZZ00"})
    assert str(e.value) == "article ZZZZZZZZZZZZ00 not found"
    calls.answers["fetch_story_by_slug"] = fetch.BloombergNotFound("no")
    calls.answers["fetch_story_page"] = raw("story_page_not_found.html")
    with pytest.raises(fetch.BloombergNotFound) as e:
        api.articles_details(article={"slug": "2026-12-09/nope", "path": "/news/articles/2026-12-09/nope"})
    assert "not found" in str(e.value)


def test_latest_popular_bulk(calls):
    calls.answers["fetch_latest"] = load("latest_page.json")
    answer = api.articles_latest(**params(schemas.ArticlesLatestSchema, {}))
    assert calls.made == [("fetch_latest", (1, "ARTICLE,FEATURE,INTERACTIVE,LETTER,EXPLAINERS"))]
    assert len(answer["results"]) == 50 and answer["type"] is None
    assert answer["pagination"] == {"page": 1, "items_per_page": 50, "total_pages": None, "total_count": None,
                                    "has_next": True}
    calls.answers["fetch_latest"] = load("latest_past_end.json")
    past = api.articles_latest(**params(schemas.ArticlesLatestSchema, {"page": "120", "type": "video"}))
    assert calls.made[-1] == ("fetch_latest", (120, "VIDEO"))
    assert past["results"] == [] and past["pagination"]["has_next"] is False
    calls.answers["fetch_popular"] = load("popular.json")
    popular = api.articles_popular()
    assert popular["count"] == 35 and [r["rank"] for r in popular["results"]][:3] == [1, 2, 3]
    assert list(popular["results"][0])[:3] == ["rank", "id", "headline"]
    calls.answers["fetch_stories"] = load("stories_by_id_with_unknown.json")
    bulk = api.articles_bulk(**params(schemas.ArticlesBulkSchema, {"articles": "TPS720KJH6V800,ZZZZZZZZZZZZ00"}))
    assert calls.made[-1] == ("fetch_stories", (["TPS720KJH6V800", "ZZZZZZZZZZZZ00"],))
    assert bulk["requested_count"] == 2 and bulk["found_count"] == 1 and bulk["not_found"] == ["ZZZZZZZZZZZZ00"]


# ---- sections and authors ------------------------------------------------------------

def test_section_reads_its_page_once_then_pages_by_its_own_size(calls):
    calls.answers["fetch_section_page"] = raw("section_page_economics.html")
    calls.answers["fetch_section_stories"] = load("section_stories_technology.json")
    answer = api.sections_articles(**params(schemas.SectionArticlesSchema, {"section": "economics", "page": "3"}))
    assert calls.made == [("fetch_section_page", ("economics",)),
                          ("fetch_section_stories", ("phx-economics-v2", 20, "economics"))]
    assert answer["section"] == {"path": "economics", "name": "Economics", "link": "https://www.bloomberg.com/economics",
                                 "description": answer["section"]["description"], "links": answer["section"]["links"]}
    assert len(answer["results"]) == 10
    assert answer["pagination"] == {"page": 3, "items_per_page": 10, "total_pages": None, "total_count": None,
                                    "has_next": True}
    calls.answers["fetch_section_stories"] = load("section_stories_past_end.json")
    past = api.sections_articles(section="economics", page=400)
    assert calls.names().count("fetch_section_page") == 1       # the page id was kept
    assert past["results"] == [] and past["pagination"]["has_next"] is False and past["featured"] is None


def test_section_unknown(calls):
    calls.answers["fetch_section_page"] = fetch.BloombergNotFound("section nosuch not found")
    with pytest.raises(fetch.BloombergNotFound) as e:
        api.sections_articles(section="nosuch", page=1)
    assert str(e.value) == "section nosuch not found"
    calls.answers["fetch_section_page"] = raw("story_page_article.html")       # a page that is no section
    with pytest.raises(fetch.BloombergNotFound) as e:
        api.sections_articles(section="news", page=1)
    assert "is not a section" in str(e.value)
    calls.answers["fetch_section_page"] = raw("section_page_economics.html")
    calls.answers["fetch_section_stories"] = load("section_stories_unknown_page.json")
    with pytest.raises(fetch.BloombergUpstreamError):
        api.sections_articles(section="economics", page=2)     # the page id its page named is gone


def test_section_page_one_adds_the_featured_stories_of_the_sections_page(calls):
    calls.answers["fetch_section_page"] = raw("section_page_economics.html")
    calls.answers["fetch_section_stories"] = load("section_stories_technology.json")
    answer = api.sections_articles(**params(schemas.SectionArticlesSchema, {"section": "economics"}))
    assert calls.made == [("fetch_section_page", ("economics",)),
                          ("fetch_section_stories", ("phx-economics-v2", 0, "economics"))]
    assert len(answer["results"]) == 10 and answer["pagination"]["has_next"] is True
    assert len(answer["featured"]) == 23 and answer["featured"][0]["group"] is None
    assert {row["group"] for row in answer["featured"]} == {None, "Tariff Tracker", "Explainers", "Videos"}
    assert list(answer) == ["section", "featured", "results", "pagination"]


def test_section_page_one_without_featured_when_the_page_cannot_be_had(calls):
    calls.answers["fetch_section_page"] = raw("section_page_economics.html")
    calls.answers["fetch_section_stories"] = load("section_stories_technology.json")
    api.sections_articles(section="economics", page=2)          # the page id is known from here on
    del calls.stored[("bloomberg.section_front", json.dumps({"section": "economics"}))]
    calls.answers["fetch_section_page"] = fetch.BloombergBlocked("refused")
    answer = api.sections_articles(section="economics", page=1)
    assert calls.made[-1] == ("fetch_section_stories", ("phx-economics-v2", 0, "economics"))
    assert answer["featured"] is None and len(answer["results"]) == 10


def test_author(calls):
    calls.answers["fetch_author_page"] = raw("author_page.html")
    answer = api.authors_details(**params(schemas.AuthorSchema, {"author": "AXDw5O79HNg/nicola-m-white"}))
    assert answer["name"] == "Nicola M White" and answer["articles_count"] == 20
    for page in (raw("author_page_not_found.html"), fetch.BloombergNotFound("no")):
        calls.answers["fetch_author_page"] = page
        with pytest.raises(fetch.BloombergNotFound) as e:
            api.authors_details(author="AXDw5O79HNgzz/nobody")
        assert str(e.value) == "author AXDw5O79HNgzz/nobody not found"


# ---- quotes --------------------------------------------------------------------------

def price_rows(tickers):
    rows = load("prices_mixed.json") + load("prices_private_and_unknown.json")
    return [row for row in rows if row["id"] in tickers]


def test_quote_details_and_history_share_one_fetch(calls):
    calls.answers["fetch_prices"] = price_rows
    calls.answers["fetch_quote"] = load("quote_company.json")
    details = api.quotes_details(**params(schemas.TickerSchema, {"ticker": "aapl:us"}))
    assert calls.made == [("fetch_prices", (["AAPL:US"],)), ("fetch_quote", ("EQT", "AAPL:US"))]
    assert details["ticker"] == "AAPL:US" and details["website"] == "https://www.apple.com"
    history = api.quotes_history(**params(schemas.QuoteHistorySchema, {"ticker": "AAPL:US", "period": "1m"}))
    assert len(calls.made) == 2                                 # the quote record was kept
    assert history["period"] == "1m" and history["points_count"] == len(history["points"]) == 21
    assert history["name"] == "Apple Inc" and history["currency"] == "USD" and history["type"] == "company"


def test_the_quote_call_gets_the_kind_the_price_call_names(calls):
    calls.answers["fetch_prices"] = price_rows
    calls.answers["fetch_quote"] = load("quote_etf.json")
    api.quotes_details(ticker="SPY:US")
    assert calls.made[-1] == ("fetch_quote", ("ETP", "SPY:US"))
    calls.answers["fetch_quote"] = load("quote_mutual_fund.json")
    api.quotes_details(ticker="VFIAX:US")
    assert calls.made[-1] == ("fetch_quote", ("OEF", "VFIAX:US"))


def test_unknown_ticker_is_a_404_before_any_quote_call(calls):
    calls.answers["fetch_prices"] = []
    for endpoint in (api.quotes_details, api.quotes_financials, api.quotes_news):
        with pytest.raises(fetch.BloombergNotFound) as e:
            endpoint(ticker="ZZZZZZ:US")
        assert str(e.value) == "ticker ZZZZZZ:US not found"
    with pytest.raises(fetch.BloombergNotFound):
        api.quotes_history(ticker="ZZZZZZ:US", period="1y")
    assert set(calls.names()) == {"fetch_prices"}


def test_a_ticker_with_a_slash_is_read_from_its_quote_page(calls):
    calls.answers["fetch_prices"] = [{"id": "BRK/A:US", "type": "EQT", "mediaSecurityType": "Company",
                                      "securityName": "Berkshire Hathaway Inc", "issuedCurrency": "USD"}]
    calls.answers["fetch_quote_page"] = raw("quote_page_slash_ticker.html")
    details = api.quotes_details(ticker="BRK/A:US")
    assert details["ticker"] == "BRK/A:US" and details["price"]["last"] == 858317
    financials = api.quotes_financials(ticker="BRK/A:US")
    assert len(financials["quarterly"]) == 4 and financials["name"] == "Berkshire Hathaway Inc"
    assert "fetch_quote" not in calls.names() and "fetch_bars" not in calls.names()


def test_the_quote_page_stands_in_when_the_quote_call_fails(calls):
    calls.answers["fetch_prices"] = price_rows
    calls.answers["fetch_quote"] = fetch.BloombergBlocked("refused")
    calls.answers["fetch_quote_page"] = raw("quote_page_slash_ticker.html")
    assert api.quotes_details(ticker="AAPL:US")["website"] == "https://www.berkshirehathaway.com"
    assert calls.names() == ["fetch_prices", "fetch_quote", "fetch_quote_page"]
    calls.answers["fetch_quote_page"] = raw("quote_page_not_found.html")
    calls.stored.clear()
    with pytest.raises(fetch.BloombergNotFound):
        api.quotes_details(ticker="AAPL:US")


def test_bulk_financials_news(calls):
    calls.answers["fetch_prices"] = load("prices_private_and_unknown.json")
    bulk = api.quotes_bulk(**params(schemas.QuotesBulkSchema, {"tickers": "SPY:US,ZZZZZZ:US,0860434D:FH"}))
    assert bulk["requested_count"] == 3 and bulk["found_count"] == 2 and bulk["not_found"] == ["ZZZZZZ:US"]
    assert [q["ticker"] for q in bulk["quotes"]] == ["SPY:US", "0860434D:FH"]
    calls.answers["fetch_prices"] = price_rows
    calls.answers["fetch_bars"] = load("bars_company.json")
    financials = api.quotes_financials(ticker="AAPL:US")
    assert financials["unit"] == "millions" and financials["currency"] == "USD" and len(financials["annual"]) == 4
    assert list(financials)[:6] == ["ticker", "name", "link", "type", "currency", "unit"]
    calls.answers["fetch_bars"] = load("bars_none.json")
    empty = api.quotes_financials(ticker="EURUSD:CUR")
    assert empty["quarterly"] == [] and empty["annual"] == [] and empty["type"] == "currency"
    calls.answers["fetch_security_news"] = load("security_news_company.json")
    news = api.quotes_news(ticker="AAPL:US")
    assert calls.made[-1] == ("fetch_security_news", ("AAPL:US", "Company"))
    assert news["count"] == 20 and news["name"] == "Apple Inc"


def test_lookup(calls):
    calls.answers["fetch_lookup"] = load("lookup_nvidia.json")
    answer = api.quotes_search(**params(schemas.QuotesSearchSchema, {"query": "nvidia"}))
    assert calls.made == [("fetch_lookup", ("nvidia", "US"))]
    assert answer["count"] == len(answer["results"]) > 10 and answer["country"] == "US"
    calls.answers["fetch_lookup"] = load("lookup_no_result.json")
    assert api.quotes_search(query="zzqxjwkv", country="IN")["results"] == []


# ---- markets and companies -----------------------------------------------------------

def test_markets(calls):
    calls.answers["fetch_market"] = load("market_stocks_overview.json")
    answer = api.markets_list(**params(schemas.MarketsListSchema, {"market": "stocks"}))
    assert calls.made == [("fetch_market", ("stocks", "stocks"))]
    assert answer["link"] == "https://www.bloomberg.com/markets/stocks" and answer["tables_count"] == 3
    assert answer["tabs"] == ["overview", "futures", "americas", "europe-africa-middle-east", "asia-pacific"]
    calls.answers["fetch_market"] = load("market_commodities_metals.json")
    metals = api.markets_list(**params(schemas.MarketsListSchema, {"market": "commodities", "tab": "metals"}))
    assert calls.made[-1] == ("fetch_market", ("commodities", "futures/metals"))
    assert metals["link"] == "https://www.bloomberg.com/markets/commodities/futures/metals"


def test_company(calls):
    calls.answers["fetch_company_page"] = raw("company_page_public.html")
    company = api.companies_details(**params(schemas.TickerSchema, {"ticker": "AAPL:US"}))
    assert company["name"] == "Apple Inc" and len(company["executives"]) == 17
    api.companies_details(ticker="AAPL:US")
    assert calls.names() == ["fetch_company_page"]
    for page in (raw("company_page_not_found.html"), fetch.BloombergNotFound("no")):
        calls.answers["fetch_company_page"] = page
        with pytest.raises(fetch.BloombergNotFound) as e:
            api.companies_details(ticker="SPX:IND")
        assert "company SPX:IND not found" in str(e.value)


def test_company_from_the_quote_call_when_its_page_cannot_be_had(calls):
    calls.answers["fetch_company_page"] = fetch.BloombergBlocked("refused")
    calls.answers["fetch_prices"] = price_rows
    calls.answers["fetch_quote"] = load("quote_company.json")
    company = api.companies_details(ticker="AAPL:US")
    assert company["name"] == "Apple Inc" and company["website"] == "https://www.apple.com"
    assert company["executives"] is None and company["industry"] is None
    assert not [key for key in calls.stored if key[0] == "bloomberg.company"]   # the stand-in answer is not kept
    calls.answers["fetch_company_page"] = raw("company_page_public.html")
    assert len(api.companies_details(ticker="AAPL:US")["executives"]) == 17
