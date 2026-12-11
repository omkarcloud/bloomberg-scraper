"""Offline tests for the /bloomberg/* request schemas and the reference
resolvers.

    python -m pytest bloomberg/test_schemas.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bloomberg import refs, schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402

STORY_LINK = "https://www.bloomberg.com/news/articles/2026-12-09/nvidia-files-latest-quarterly-report-before-final-sec-deadline"
STORY_SLUG = "2026-12-09/nvidia-files-latest-quarterly-report-before-final-sec-deadline"


def ok(schema, query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, query, field):
    data, error = load_query(schema, query)
    assert data is None and field in error["errors"], error
    return " ".join(str(m) for m in error["errors"][field])


# ---- refs: articles ------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("TPS720KJH6V800", {"id": "TPS720KJH6V800"}),
    (" tps720kjh6v800 ", {"id": "TPS720KJH6V800"}),
    (STORY_LINK, {"slug": STORY_SLUG, "path": "/news/articles/" + STORY_SLUG}),
    (STORY_LINK + "?srnd=homepage-americas#xj4y7vzkg", {"slug": STORY_SLUG, "path": "/news/articles/" + STORY_SLUG}),
    ("www.bloomberg.com/news/articles/" + STORY_SLUG + "/", {"slug": STORY_SLUG, "path": "/news/articles/" + STORY_SLUG}),
    ("//www.bloomberg.com/opinion/articles/2026-12-09/a-column", {"slug": "2026-12-09/a-column",
                                                                   "path": "/opinion/articles/2026-12-09/a-column"}),
    ("https://www.bloomberg.com/news/videos/2026-12-09/bloomberg-tech-12-09-2026-video",
     {"slug": "2026-12-09/bloomberg-tech-12-09-2026-video", "path": "/news/videos/2026-12-09/bloomberg-tech-12-09-2026-video"}),
    ("https://www.bloomberg.com/news/newsletters/2026-05-21/a-letter", {"slug": "2026-05-21/a-letter",
                                                                         "path": "/news/newsletters/2026-05-21/a-letter"}),
])
def test_resolve_article(value, expected):
    assert refs.resolve_article(value) == expected


@pytest.mark.parametrize("value", [
    "", "hello world", "12345678901234", "TPS720", "https://www.example.com/news/articles/2026-12-09/x",
    "https://www.bloomberg.com/technology", "https://www.bloomberg.com/quote/AAPL:US",
    "https://www.bloomberg.com/graphics/2026-some-graphic/",
])
def test_resolve_article_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_article(value)
    assert "story id" in str(e.value) or "bloomberg.com link" in str(e.value)


def test_resolve_articles():
    assert refs.resolve_articles("TPS720KJH6V800, tpqrwmt3bzlx00 ,TPS720KJH6V800,,") == ["TPS720KJH6V800", "TPQRWMT3BZLX00"]
    for value in (" , ", "TPS720KJH6V800,not an id", STORY_LINK):
        with pytest.raises(ValueError):
            refs.resolve_articles(value)
    ids = ",".join("TPS720KJH6V8%02d" % n for n in range(refs.MAX_BULK_ARTICLES))
    assert len(refs.resolve_articles(ids)) == 50
    with pytest.raises(ValueError) as e:
        refs.resolve_articles(ids + ",TPS720KJH6V899")
    assert str(e.value) == "At most 50 story ids per call."


# ---- refs: tickers -------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("AAPL:US", "AAPL:US"),
    (" aapl:us ", "AAPL:US"),
    ("SPX:IND", "SPX:IND"),
    ("0860434D:FH", "0860434D:FH"),
    ("BRK/A:US", "BRK/A:US"),
    ("z 1:ind", "Z 1:IND"),
    ("https://www.bloomberg.com/quote/AAPL:US", "AAPL:US"),
    ("https://www.bloomberg.com/quote/BRK/A:US?embedded=true", "BRK/A:US"),
    ("https://www.bloomberg.com/quote/Z%201:IND", "Z 1:IND"),
    ("www.bloomberg.com/profile/company/MSFT:US", "MSFT:US"),
    ("//www.bloomberg.com/quote/eurusd:cur/", "EURUSD:CUR"),
])
def test_resolve_ticker(value, expected):
    assert refs.resolve_ticker(value) == expected


@pytest.mark.parametrize("value", [
    "", "AAPL", "AAPL:", ":US", "AAPL US", "AAPL:US:X", "a" * 30 + ":US", "https://www.example.com/quote/AAPL:US",
    "https://www.bloomberg.com/technology", "https://www.bloomberg.com/quote/",
])
def test_resolve_ticker_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_ticker(value)
    assert "AAPL:US" in str(e.value) or "bloomberg.com link" in str(e.value)


def test_resolve_tickers():
    assert refs.resolve_tickers("AAPL:US, msft:us ,https://www.bloomberg.com/quote/SPX:IND,AAPL:US,") == [
        "AAPL:US", "MSFT:US", "SPX:IND"]
    for value in ("", " , ", "AAPL:US,AAPL"):
        with pytest.raises(ValueError):
            refs.resolve_tickers(value)
    many = ",".join("T%03d:US" % n for n in range(refs.MAX_BULK_TICKERS))
    assert len(refs.resolve_tickers(many)) == 200
    with pytest.raises(ValueError) as e:
        refs.resolve_tickers(many + ",ZZZ:US")
    assert str(e.value) == "At most 200 tickers per call."


def test_links():
    assert refs.quote_link("AAPL:US") == "https://www.bloomberg.com/quote/AAPL:US"
    assert refs.quote_link("Z 1:IND") == "https://www.bloomberg.com/quote/Z%201:IND"
    assert refs.quote_link("BRK/A:US") == "https://www.bloomberg.com/quote/BRK/A:US"
    assert refs.quote_link(None) is None and refs.author_link(None) is None
    assert refs.author_link("AXDw5O79HNg/nicola-m-white") == "https://www.bloomberg.com/authors/AXDw5O79HNg/nicola-m-white"


# ---- refs: authors and sections ------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("AXDw5O79HNg/nicola-m-white", "AXDw5O79HNg/nicola-m-white"),
    ("https://www.bloomberg.com/authors/AXDw5O79HNg/nicola-m-white", "AXDw5O79HNg/nicola-m-white"),
    ("www.bloomberg.com/authors/ARbTQlRLRjE/matthew-s-levine/?x=1", "ARbTQlRLRjE/matthew-s-levine"),
    ("/AB1M_8ht4mM/ian-king/", "AB1M_8ht4mM/ian-king"),
])
def test_resolve_author(value, expected):
    assert refs.resolve_author(value) == expected


@pytest.mark.parametrize("value", ["", "nicola", "24178916", "https://www.bloomberg.com/technology",
                                   "https://www.example.com/authors/AXDw5O79HNg/nicola-m-white", "a/b/c"])
def test_resolve_author_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_author(value)
    assert "author link" in str(e.value) or "bloomberg.com link" in str(e.value)


@pytest.mark.parametrize("value, expected", [
    ("technology", "technology"),
    (" Technology/ ", "technology"),
    ("markets/fixed-income", "markets/fixed-income"),
    ("https://www.bloomberg.com/economics", "economics"),
    ("https://www.bloomberg.com/economics/central-banks/?srnd=x", "economics/central-banks"),
    ("www.bloomberg.com/politics", "politics"),
])
def test_resolve_section(value, expected):
    assert refs.resolve_section(value) == expected


@pytest.mark.parametrize("value", ["", "a b c!", "https://www.example.com/technology", "https://www.bloomberg.com/",
                                   "https://www.bloomberg.com/quote/AAPL:US", "news/articles", "a/b/c/d", STORY_LINK])
def test_resolve_section_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_section(value)
    assert "section" in str(e.value) or "bloomberg.com link" in str(e.value)


def test_tables():
    assert set(refs.MARKETS) == {"stocks", "currencies", "commodities", "rates-bonds"}
    assert all(next(iter(tabs)) == "overview" for tabs in refs.MARKETS.values())
    assert sum(len(tabs) for tabs in refs.MARKETS.values()) == 23
    assert refs.MARKETS["commodities"]["metals"] == "futures/metals"
    assert refs.SEARCH_SORTS == {"relevance": None, "newest": "time:desc", "oldest": "time:asc"}
    assert refs.LATEST_TYPES["explainer"] == "EXPLAINERS" and set(refs.HISTORY_PERIODS) == {"1d", "1m", "6m", "ytd", "1y", "5y"}


# ---- schemas -------------------------------------------------------------------------

def test_articles_search():
    assert ok(schemas.ArticlesSearchSchema, {"query": " nvidia  chips "}) == {
        "query": "nvidia chips", "page": 1, "sort": "relevance", "type": None, "published": None,
        "date_from": None, "date_to": None}
    data = ok(schemas.ArticlesSearchSchema, {"query": "nvidia", "page": "3", "sort": "", "type": "VIDEO",
                                             "published": "Week"})
    assert data["page"] == 3 and data["sort"] == "relevance" and data["type"] == "video" and data["published"] == "week"
    data = ok(schemas.ArticlesSearchSchema, {"query": "nvidia", "sort": "newest", "date_from": "2026-01-01",
                                             "date_to": "2026-01-31"})
    assert data["sort"] == "newest" and data["date_from"] == "2026-01-01" and data["date_to"] == "2026-01-31"
    assert "required" in bad(schemas.ArticlesSearchSchema, {}, "query").lower()
    assert "relevance, newest, oldest" in bad(schemas.ArticlesSearchSchema, {"query": "x", "sort": "price"}, "sort")
    assert "article, video, audio, graphics, businessweek" in bad(schemas.ArticlesSearchSchema,
                                                                 {"query": "x", "type": "podcast"}, "type")
    assert "24h, week, month" in bad(schemas.ArticlesSearchSchema, {"query": "x", "published": "year"}, "published")
    assert "YYYY-MM-DD" in bad(schemas.ArticlesSearchSchema, {"query": "x", "date_from": "01/02/2026"}, "date_from")
    assert "not both" in bad(schemas.ArticlesSearchSchema, {"query": "x", "published": "week",
                                                            "date_from": "2026-01-01"}, "published")
    assert "on or after date_from" in bad(schemas.ArticlesSearchSchema, {"query": "x", "date_from": "2026-02-01",
                                                                         "date_to": "2026-01-01"}, "date_to")
    assert "one page" in bad(schemas.ArticlesSearchSchema, {"query": "x", "sort": "newest", "page": "2"}, "page")
    bad(schemas.ArticlesSearchSchema, {"query": "x", "page": "0"}, "page")
    bad(schemas.ArticlesSearchSchema, {"query": "x", "page": str(schemas.MAX_SEARCH_PAGE + 1)}, "page")
    bad(schemas.ArticlesSearchSchema, {"query": "x", "limit": "5"}, "limit")          # an unknown param is refused


def test_article_and_bulk():
    assert ok(schemas.ArticleSchema, {"article": "tps720kjh6v800"}) == {"article": {"id": "TPS720KJH6V800"}}
    assert ok(schemas.ArticleSchema, {"article": STORY_LINK})["article"]["slug"] == STORY_SLUG
    assert "story id" in bad(schemas.ArticleSchema, {"article": "hello world"}, "article")
    assert "required" in bad(schemas.ArticleSchema, {}, "article").lower()
    assert ok(schemas.ArticlesBulkSchema, {"articles": "TPS720KJH6V800,TPQRWMT3BZLX00"}) == {
        "articles": ["TPS720KJH6V800", "TPQRWMT3BZLX00"]}
    assert "not a story id" in bad(schemas.ArticlesBulkSchema, {"articles": "TPS720KJH6V800,nope"}, "articles")
    assert ok(schemas.NoParamsSchema, {}) == {}
    bad(schemas.NoParamsSchema, {"page": "2"}, "page")


def test_latest_and_sections():
    assert ok(schemas.ArticlesLatestSchema, {}) == {"page": 1, "type": None}
    assert ok(schemas.ArticlesLatestSchema, {"page": "125", "type": "Explainer"}) == {"page": 125, "type": "explainer"}
    assert "article, feature, interactive, letter, explainer, video" in bad(schemas.ArticlesLatestSchema,
                                                                           {"type": "audio"}, "type")
    bad(schemas.ArticlesLatestSchema, {"page": "126"}, "page")
    assert ok(schemas.SectionArticlesSchema, {"section": "https://www.bloomberg.com/economics"}) == {
        "section": "economics", "page": 1}
    assert "section" in bad(schemas.SectionArticlesSchema, {"section": "a b c!"}, "section")
    bad(schemas.SectionArticlesSchema, {"section": "technology", "page": "501"}, "page")
    assert ok(schemas.AuthorSchema, {"author": "https://www.bloomberg.com/authors/AXDw5O79HNg/nicola-m-white"}) == {
        "author": "AXDw5O79HNg/nicola-m-white"}
    assert "author link" in bad(schemas.AuthorSchema, {"author": "nicola"}, "author")


def test_quotes():
    assert ok(schemas.QuotesSearchSchema, {"query": "tim cook"}) == {"query": "tim cook", "country": "US"}
    assert ok(schemas.QuotesSearchSchema, {"query": "gold", "country": "in"})["country"] == "IN"
    assert ok(schemas.QuotesSearchSchema, {"query": "gold", "country": ""})["country"] == "US"
    assert "ISO country code" in bad(schemas.QuotesSearchSchema, {"query": "gold", "country": "XX"}, "country")
    assert ok(schemas.TickerSchema, {"ticker": "aapl:us"}) == {"ticker": "AAPL:US"}
    assert ok(schemas.TickerSchema, {"ticker": "https://www.bloomberg.com/quote/SPX:IND"}) == {"ticker": "SPX:IND"}
    assert "AAPL:US" in bad(schemas.TickerSchema, {"ticker": "AAPL"}, "ticker")
    assert ok(schemas.QuotesBulkSchema, {"tickers": "aapl:us, SPX:IND"}) == {"tickers": ["AAPL:US", "SPX:IND"]}
    assert "AAPL:US" in bad(schemas.QuotesBulkSchema, {"tickers": "AAPL:US,AAPL"}, "tickers")
    assert ok(schemas.QuoteHistorySchema, {"ticker": "AAPL:US"}) == {"ticker": "AAPL:US", "period": "1y"}
    assert ok(schemas.QuoteHistorySchema, {"ticker": "AAPL:US", "period": "YTD"})["period"] == "ytd"
    assert ok(schemas.QuoteHistorySchema, {"ticker": "AAPL:US", "period": ""})["period"] == "1y"
    assert "1d, 1m, 6m, ytd, 1y, 5y" in bad(schemas.QuoteHistorySchema, {"ticker": "AAPL:US", "period": "10y"}, "period")


def test_markets():
    assert ok(schemas.MarketsListSchema, {"market": "stocks"}) == {"market": "stocks", "tab": "overview"}
    assert ok(schemas.MarketsListSchema, {"market": "Rates-Bonds", "tab": "US"}) == {"market": "rates-bonds", "tab": "us"}
    assert ok(schemas.MarketsListSchema, {"market": "commodities", "tab": ""})["tab"] == "overview"
    for market, tabs in refs.MARKETS.items():
        for tab in tabs:
            assert ok(schemas.MarketsListSchema, {"market": market, "tab": tab}) == {"market": market, "tab": tab}
    assert "required" in bad(schemas.MarketsListSchema, {}, "market").lower()
    assert "stocks, currencies, commodities, rates-bonds" in bad(schemas.MarketsListSchema, {"market": "crypto"}, "market")
    message = bad(schemas.MarketsListSchema, {"market": "stocks", "tab": "energy"}, "tab")
    assert message == "market=stocks has the tabs: overview, futures, americas, europe-africa-middle-east, asia-pacific."
    bad(schemas.MarketsListSchema, {"market": "stocks", "tab": "nosuchtab"}, "tab")


def test_every_field_is_described():
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and issubclass(schema, schemas.BaseSchema) and schema is not schemas.BaseSchema:
            for field_name, field in schema().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name} has no description"
