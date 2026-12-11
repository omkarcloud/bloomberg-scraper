"""The /bloomberg/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

Caching (cache.cached_call) sits here, on the upstream pieces as well as on
the answers, so endpoints that read the same thing pay one fetch:

  bloomberg.story          one story in full, by id; articles/details by
                           link first asks which id the link names
                           (bloomberg.story_id, kept a month)
  bloomberg.security       what a ticker is (the kind the quote call's path
                           wants, its name and currency), from the price
                           call; an unknown ticker is a 404 here, for every
                           quotes endpoint
  bloomberg.quote          one security's full record with its six price
                           series: quotes/details and quotes/history are two
                           views of it
  bloomberg.section_front  a section's page, parsed: the stories the editors
                           placed above its list (sections/articles page 1)
  bloomberg.section_record the page id, size, name and description the paging
                           call needs for the later pages, kept a week

Two config switches decide what a story answer holds (config.py, the
bloomberg block): BLOOMBERG_FULL_ARTICLE_BODY (the text behind the paywall,
off) and BLOOMBERG_SHOW_UNSHOWN_FIELDS (values no page prints, off).
"""
from datetime import date, timedelta

import config
from bloomberg import cache_config as ttl
from bloomberg import parsers, refs
from bloomberg.fetch import (BloombergNotFound, BloombergUpstreamError, fetch_author_page, fetch_bars,
                             fetch_company_page, fetch_latest, fetch_lookup, fetch_market, fetch_popular,
                             fetch_prices, fetch_quote, fetch_quote_page, fetch_search, fetch_section_page, fetch_section_stories,
                             fetch_security_news, fetch_stories, fetch_story, fetch_story_by_slug,
                             fetch_story_page)
from bloomberg.schemas import MAX_SEARCH_PAGE
from cache import DontCache, cached_call

FINANCIALS_UNIT = "millions"        # the bar call's amounts; the two ratios are percent


def _full_body():
    return bool(getattr(config, "BLOOMBERG_FULL_ARTICLE_BODY", False))


def _unshown():
    return bool(getattr(config, "BLOOMBERG_SHOW_UNSHOWN_FIELDS", False))


# ---- articles/search -------------------------------------------------------------------

def _articles_search(query, page, sort, type, published, date_from, date_to):
    start = refs.SEARCH_PERIODS[published] if published else date_from
    # the site's end is the first day left out; ours is the last day kept
    # (the calendar's last day has no day after it: it is no end at all)
    end = None
    if date_to and date_to < date.max.isoformat():
        end = (date.fromisoformat(date_to) + timedelta(days=1)).isoformat()
    payload = fetch_search(query, page, refs.SEARCH_SORTS[sort], refs.SEARCH_TYPES.get(type), start, end)
    parsed = parsers.parse_search(payload, read_aloud=_full_body())
    rows, total = parsed["results"], parsed["total"]
    if sort == "relevance":
        size = refs.SEARCH_PAGE_SIZE
        # no page past the last one the schema takes: the next link ends there
        pagination = {"page": page, "items_per_page": size, "total_pages": min(-(-total // size), MAX_SEARCH_PAGE),
                      "total_count": total}
    else:       # the site's top matches in time order: one page, whatever the total
        pagination = {"page": 1, "items_per_page": refs.SEARCH_SORTED_SIZE, "total_pages": 1 if rows else 0,
                      "total_count": len(rows)}
    return {
        "query": query,
        "sort": sort,
        "type": type,
        "published": published,
        "date_from": date_from,
        "date_to": date_to,
        "total_found": total,
        "entities": parsed["entities"],
        "results": rows,
        "pagination": pagination,
    }


def articles_search(**data):
    return cached_call("bloomberg.search", data, _articles_search, ttl.SEARCH_CACHE)


# ---- articles/details ------------------------------------------------------------------

def _fetch_story_id(slug, path):
    """The id of the story a link names: the site's slug call, and when that
    knows no such story, the story's own page."""
    try:
        return fetch_story_by_slug(slug)["id"]
    except BloombergNotFound:
        pass
    story = parsers.story_of_page(fetch_story_page(path))
    if not story:
        raise BloombergNotFound(f"article {path} not found")
    return story["id"]


def _story_id(article):
    if article.get("id"):
        return article["id"]
    return cached_call("bloomberg.story_id", {"slug": article["slug"], "path": article["path"]}, _fetch_story_id,
                       ttl.STORY_ID_CACHE)


def _fetch_story(id):
    return parsers.parse_story(fetch_story(id), full_body=_full_body(), unshown=_unshown())


def articles_details(article):
    story_id = _story_id(article)
    try:
        return cached_call("bloomberg.story", {"id": story_id}, _fetch_story, ttl.STORY_CACHE)
    except BloombergNotFound:
        raise BloombergNotFound(f"article {story_id} not found")


# ---- articles/latest, popular, bulk ----------------------------------------------------

def _articles_latest(page, type):
    types = refs.LATEST_TYPES[type] if type else refs.LATEST_DEFAULT_TYPES
    rows = parsers.parse_story_rows(fetch_latest(page, types))
    size = refs.LATEST_PAGE_SIZE
    return {
        "type": type,
        "results": rows,
        "pagination": {"page": page, "items_per_page": size, "total_pages": None, "total_count": None,
                       "has_next": len(rows) >= size and page < refs.LATEST_MAX_PAGE},
    }


def articles_latest(**data):
    return cached_call("bloomberg.latest", data, _articles_latest, ttl.LATEST_CACHE)


def _articles_popular():
    rows = parsers.parse_popular(fetch_popular(), read_aloud=_full_body())
    return {"count": len(rows), "results": [{"rank": rank, **row} for rank, row in enumerate(rows, 1)]}


def articles_popular(**data):
    return cached_call("bloomberg.popular", data, _articles_popular, ttl.POPULAR_CACHE)


def _articles_bulk(articles):
    parsed = parsers.parse_stories_by_id(fetch_stories(articles), articles)
    return {
        "requested_count": len(articles),
        "found_count": len(parsed["articles"]),
        "not_found": parsed["not_found"],
        "articles": parsed["articles"],
    }


def articles_bulk(**data):
    return cached_call("bloomberg.bulk_stories", data, _articles_bulk, ttl.BULK_STORIES_CACHE)


# ---- sections/articles -----------------------------------------------------------------

_SECTION_RECORD_KEYS = ("page_id", "page_size", "name", "description", "links")


def _fetch_section_front(section):
    """A section's page, parsed: what the paging call needs (the page id and
    size) and the stories the editors placed above the story list."""
    front = parsers.parse_section_page(fetch_section_page(section))
    if not front or not front["has_story_list"] or not front["page_size"]:
        raise BloombergNotFound(f"{section} is not a section of bloomberg.com with a story list")
    return front


def _fetch_section_record(section):
    front = _section_front(section)
    return {key: front[key] for key in _SECTION_RECORD_KEYS}


def _section_front(section):
    return cached_call("bloomberg.section_front", {"section": section}, _fetch_section_front, ttl.SECTION_CACHE)


def _section_record(section):
    return cached_call("bloomberg.section_record", {"section": section}, _fetch_section_record,
                       ttl.SECTION_RECORD_CACHE)


def _section_page_rows(record, section, page):
    """One page of the story list from the paging call."""
    size = record["page_size"]
    rows, known = parsers.parse_section_stories(fetch_section_stories(record["page_id"], (page - 1) * size, section))
    if not known:       # the page id the section's page named is gone: the site rebuilt the section
        raise BloombergUpstreamError(f"section {section}: the site no longer knows page {record['page_id']}")
    return rows


def _sections_articles(section, page):
    """The section's story list, one paging call a page. Page 1 also reads
    the section's own page for the stories the editors placed above the
    list (`featured`); when that page cannot be had and the section's page id
    is known, page 1 is answered without them."""
    featured, record = None, None
    try:
        if page == 1:
            try:
                record = _section_front(section)
                featured = record["featured"]
            except BloombergUpstreamError as e:
                print(f"bloomberg: section page of {section} failed ({e}); answering without the featured stories")
        if record is None:
            record = _section_record(section)
    except BloombergNotFound as e:
        raise BloombergNotFound(str(e) if "is not a section" in str(e) else f"section {section} not found")
    rows = _section_page_rows(record, section, page)
    size = record["page_size"]          # the site sets it per section: 10 for most, 6 for some
    return {
        "section": {"path": section, "name": record["name"], "link": f"{refs.SITE}/{section}",
                    "description": record["description"], "links": record["links"]},
        "featured": featured,
        "results": rows,
        "pagination": {"page": page, "items_per_page": size, "total_pages": None, "total_count": None,
                       "has_next": len(rows) >= size and page < refs.SECTION_MAX_PAGE},
    }


def sections_articles(**data):
    return cached_call("bloomberg.section", data, _sections_articles, ttl.SECTION_CACHE)


# ---- authors/details -------------------------------------------------------------------

def _authors_details(author):
    try:
        record = parsers.parse_author_page(fetch_author_page(author))
    except BloombergNotFound:
        record = None
    if not record:
        raise BloombergNotFound(f"author {author} not found")
    return record


def authors_details(**data):
    return cached_call("bloomberg.author", data, _authors_details, ttl.AUTHOR_CACHE)


# ---- quotes/search ---------------------------------------------------------------------

def _quotes_search(query, country):
    parsed = parsers.parse_lookup(fetch_lookup(query, country))
    return {
        "query": query,
        "country": country,
        "count": len(parsed["results"]),
        "groups": parsed["groups"],
        "results": parsed["results"],
    }


def quotes_search(**data):
    return cached_call("bloomberg.lookup", data, _quotes_search, ttl.LOOKUP_CACHE)


# ---- the shared security records -------------------------------------------------------

def _fetch_security(ticker):
    for raw in fetch_prices([ticker]):
        if isinstance(raw, dict) and str(raw.get("id") or "").upper() == ticker and raw.get("type"):
            row = parsers.parse_price_row(raw)
            return {"ticker": ticker, "kind": raw["type"], "security_type": raw.get("mediaSecurityType"),
                    "type": row["type"], "name": row["name"], "currency": row["currency"]}
    raise BloombergNotFound(f"ticker {ticker} not found")


def _security(ticker):
    """What a ticker is. Unknown ticker -> NotFound."""
    return cached_call("bloomberg.security", {"ticker": ticker}, _fetch_security, ttl.SECURITY_TYPE_CACHE)


def _page_record(ticker):
    """The quote and the bars a security's quote page carries."""
    record = parsers.quote_page_record(fetch_quote_page(ticker))
    if not record:
        raise BloombergNotFound(f"ticker {ticker} not found")
    return record


def _has_json_calls(ticker):
    """False for a ticker with a slash (BRK/A:US): the quote and bar calls
    answer 404 for it, its quote page carries the same records."""
    return "/" not in ticker


def _fetch_quote(ticker, kind):
    if _has_json_calls(ticker):
        try:
            return fetch_quote(kind, ticker)
        except (BloombergNotFound, BloombergUpstreamError) as e:
            print(f"bloomberg: quote call of {ticker} failed ({e}); reading the quote page")
    return _page_record(ticker)["quote"]


def _fetch_bars(ticker):
    if _has_json_calls(ticker):
        try:
            return fetch_bars(ticker)
        except (BloombergNotFound, BloombergUpstreamError) as e:
            print(f"bloomberg: bar call of {ticker} failed ({e}); reading the quote page")
    return _page_record(ticker)["bars"]


def _quote(ticker):
    """A security's raw quote record (cached): details and history slice it."""
    security = _security(ticker)
    return cached_call("bloomberg.quote", {"ticker": ticker, "kind": security["kind"]}, _fetch_quote, ttl.QUOTE_CACHE)


# ---- quotes ----------------------------------------------------------------------------

def quotes_details(ticker):
    return parsers.parse_quote(_quote(ticker))


def quotes_history(ticker, period):
    raw = _quote(ticker)
    quote = parsers.parse_quote(raw)
    points = parsers.parse_history(raw, refs.HISTORY_PERIODS[period])
    return {
        "ticker": quote["ticker"],
        "name": quote["name"],
        "link": quote["link"],
        "type": quote["type"],
        "currency": quote["currency"],
        "period": period,
        "points_count": len(points),
        "points": points,
    }


def _quotes_bulk(tickers):
    parsed = parsers.parse_prices(fetch_prices(tickers), tickers)
    return {
        "requested_count": len(tickers),
        "found_count": len(parsed["quotes"]),
        "not_found": parsed["not_found"],
        "quotes": parsed["quotes"],
    }


def quotes_bulk(**data):
    return cached_call("bloomberg.prices", data, _quotes_bulk, ttl.PRICES_CACHE)


def _quotes_financials(ticker):
    security = _security(ticker)
    bars = parsers.parse_bars(_fetch_bars(ticker))     # a security without statements answers empty lists
    return {
        "ticker": ticker,
        "name": security["name"],
        "link": refs.quote_link(ticker),
        "type": security["type"],
        "currency": security["currency"],
        "unit": FINANCIALS_UNIT,
        "quarterly": bars["quarterly"],
        "annual": bars["annual"],
    }


def quotes_financials(**data):
    return cached_call("bloomberg.financials", data, _quotes_financials, ttl.FINANCIALS_CACHE)


def _quotes_news(ticker):
    security = _security(ticker)
    rows = parsers.parse_security_news(fetch_security_news(ticker, security["security_type"] or "Company"))
    return {
        "ticker": ticker,
        "name": security["name"],
        "link": refs.quote_link(ticker),
        "type": security["type"],
        "count": len(rows),
        "results": rows,
    }


def quotes_news(**data):
    return cached_call("bloomberg.security_news", data, _quotes_news, ttl.SECURITY_NEWS_CACHE)


# ---- markets/list ----------------------------------------------------------------------

def _markets_list(market, tab):
    tab_path = refs.MARKETS[market][tab]
    tables = parsers.parse_market(fetch_market(market, tab_path))
    return {
        "market": market,
        "tab": tab,
        "link": f"{refs.SITE}/markets/{market}" + ("" if tab == "overview" else f"/{tab_path}"),
        "tabs": list(refs.MARKETS[market]),
        "tables_count": len(tables),
        "tables": tables,
    }


def markets_list(**data):
    return cached_call("bloomberg.market", data, _markets_list, ttl.MARKET_CACHE)


# ---- companies/details -----------------------------------------------------------------

def _companies_details(ticker):
    try:
        company = parsers.parse_company_page(fetch_company_page(ticker))
    except BloombergNotFound:
        company = None
    except BloombergUpstreamError as e:
        # The profile page cannot be had right now: answer the company from
        # the quote call (no industry, no people) and keep it out of the cache.
        print(f"bloomberg: company page of {ticker} failed ({e}); answering from the quote call")
        company = parsers.company_of_quote(_quote(ticker))
        if company:
            return DontCache(company)
    if not company:
        raise BloombergNotFound(f"company {ticker} not found (a ticker that is no company has no profile)")
    return company


def companies_details(**data):
    return cached_call("bloomberg.company", data, _companies_details, ttl.COMPANY_CACHE)
