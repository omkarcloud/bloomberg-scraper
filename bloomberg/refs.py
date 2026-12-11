"""Reference resolvers and the value tables for /bloomberg/*.

ONE param per input: each accepts the bare id OR the bloomberg.com link of
the same thing. Resolvers raise ValueError with a user-facing message
(RefField turns it into a 400).

  article   a story id (TPS720KJH6V800) or a story link
            (https://www.bloomberg.com/news/articles/2026-12-09/<slug>);
            resolves to {"id"} or {"slug", "path"}
  ticker    a Bloomberg ticker with its exchange or market suffix
            (AAPL:US, SPX:IND, EURUSD:CUR, GC1:COM, GT10:GOV) or a quote /
            company link (https://www.bloomberg.com/quote/AAPL:US)
  author    an author link (https://www.bloomberg.com/authors/AXDw5O79HNg/nicola-m-white)
            or its last two segments (AXDw5O79HNg/nicola-m-white)
  section   a section's path (technology, markets/fixed-income) or its link

The tables are the values the site's own calls take, each seen to change
the answer on 2026-12-10 (the research's samples).
"""
import re
from urllib.parse import unquote, urlparse

SITE = "https://www.bloomberg.com"

MAX_BULK_ARTICLES = 50      # 51 ids answered in one call (2026-12-10); the site's own pages send four
MAX_BULK_TICKERS = 200      # 200 tickers answered in one call, 400 answered HTTP 502 (2026-12-10)

# ---- search ----------------------------------------------------------------------------

# sort -> the site's `sort` value (relevance is the call without one)
SEARCH_SORTS = {"relevance": None, "newest": "time:desc", "oldest": "time:asc"}
# type -> the site's `resource_subtypes` value
SEARCH_TYPES = {"article": "Article", "video": "Video", "audio": "Audio", "graphics": "Interactive",
                "businessweek": "businessweek"}
# published -> the site's relative `start_time`
SEARCH_PERIODS = {"24h": "-1d", "week": "-1w", "month": "-1m"}
SEARCH_PAGE_SIZE = 10           # rows a relevance page holds
SEARCH_SORTED_SIZE = 100        # rows a time-sorted answer holds; it has no second page

# ---- latest ----------------------------------------------------------------------------

LATEST_DEFAULT_TYPES = "ARTICLE,FEATURE,INTERACTIVE,LETTER,EXPLAINERS"      # what the /latest page asks for
# type -> the site's `types` value
LATEST_TYPES = {"article": "ARTICLE", "feature": "FEATURE", "interactive": "INTERACTIVE", "letter": "LETTER",
                "explainer": "EXPLAINERS", "video": "VIDEO"}
LATEST_PAGE_SIZE = 50           # the site refuses a limit above 50
LATEST_MAX_PAGE = 125           # 250 pages of 25 answered (about a month back); deeper pages time out upstream

# ---- sections --------------------------------------------------------------------------

SECTION_MAX_PAGE = 500          # 10 rows a page in most sections, 6 in some; offset 5,000 answered, 20,000 answered no rows

# ---- quotes ----------------------------------------------------------------------------

# period -> the quote's own series
HISTORY_PERIODS = {"1d": "priceMovements1Day", "1m": "priceMovements1Month", "6m": "priceMovements6Months",
                   "ytd": "priceMovementsYearToDate", "1y": "priceMovements1Year", "5y": "priceMovements5Years"}

# market -> {tab: the site's tabIdentifier}; the first tab is the market's own page
MARKETS = {
    "stocks": {
        "overview": "stocks",
        "futures": "futures",
        "americas": "world-indexes/americas",
        "europe-africa-middle-east": "world-indexes/europe-africa-middle-east",
        "asia-pacific": "world-indexes/asia-pacific",
    },
    "currencies": {
        "overview": "currencies",
        "americas": "americas",
        "europe-africa-middle-east": "europe-africa-middle-east",
        "asia-pacific": "asia-pacific",
        "cross-rates": "cross-rates",
        "fx-fixings": "fx-fixings",
    },
    "commodities": {
        "overview": "commodities",
        "energy": "energy",
        "metals": "futures/metals",
        "agriculture": "futures/agriculture",
    },
    "rates-bonds": {
        "overview": "rates-bonds",
        "fixed-income-indices": "bloomberg-fixed-income-indices",
        "us": "government-bonds/us",
        "uk": "government-bonds/uk",
        "germany": "government-bonds/germany",
        "japan": "government-bonds/japan",
        "australia": "government-bonds/australia",
        "consumer-interest-rates": "consumer-interest-rates",
    },
}
MARKET_TABS = sorted({tab for tabs in MARKETS.values() for tab in tabs})

_HOSTS = ("bloomberg.com",)
_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9 ./&*+\-_]{0,23}:[A-Z0-9]{2,6}$")
_STORY_ID_RE = re.compile(r"^[A-Z0-9]{12,16}$")
_STORY_PATH_RE = re.compile(r"^/(?:[a-z0-9-]+/){1,3}(\d{4}-\d{2}-\d{2}/[A-Za-z0-9][A-Za-z0-9_.-]*)/?$")
_GRAPHICS_PATH_RE = re.compile(r"^/(?:graphics|features)/[A-Za-z0-9][A-Za-z0-9_.-]*/?$")
_AUTHOR_RE = re.compile(r"^([A-Za-z0-9_-]{6,20})/([a-z0-9][a-z0-9-]{0,80})$")
_SECTION_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}(?:/[a-z0-9][a-z0-9-]{0,40}){0,2}$")
# First path segments that are not a section's page.
_NOT_SECTIONS = {"news", "quote", "profile", "profiles", "authors", "search", "graphics", "features", "billionaires",
                 "account", "press-releases", "toaster", "tosv.html", "latest", "audio", "originals", "live", "btv"}


def _link(value):
    """The parsed link when `value` is one on bloomberg.com; None for a bare
    value. Another site's link raises."""
    text = value.strip()
    if text.startswith("//"):
        text = "https:" + text
    elif re.match(r"^(?:www\.)?bloomberg\.com/", text, re.I):
        text = "https://" + text
    if not re.match(r"^https?://", text, re.I):
        return None
    parsed = urlparse(text)
    host = (parsed.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in _HOSTS):
        raise ValueError("Must be a bloomberg.com link.")
    return parsed


# ---- articles --------------------------------------------------------------------------

_ARTICLE_HINT = ("Must be a story id (TPS720KJH6V800) or a bloomberg.com story link "
                 "(https://www.bloomberg.com/news/articles/2026-12-09/<slug>).")


def resolve_article(value):
    """A story id or a story link -> {"id": ...} or {"slug": "<date>/<slug>",
    "path": "/news/articles/<date>/<slug>"}."""
    value = (value or "").strip()
    parsed = _link(value)
    if parsed is None:
        if _STORY_ID_RE.match(value.upper()) and not value.isdigit():
            return {"id": value.upper()}
        raise ValueError(_ARTICLE_HINT)
    path = unquote(parsed.path)
    match = _STORY_PATH_RE.match(path)
    if match:
        return {"slug": match.group(1), "path": path.rstrip("/")}
    if _GRAPHICS_PATH_RE.match(path):
        raise ValueError("A graphics page has no date in its link: give the story id instead "
                         "(the `id` of its row in /bloomberg/articles/search).")
    raise ValueError(_ARTICLE_HINT)


def resolve_articles(value):
    """'ID, ID, <link>' -> the story ids, in order, repeats dropped. Links
    are not taken here: the many-id call takes ids only."""
    ids = []
    for raw in (value or "").split(","):
        item = raw.strip().upper()
        if not item:
            continue
        if not _STORY_ID_RE.match(item) or item.isdigit():
            raise ValueError(f"'{raw.strip()[:40]}' is not a story id (TPS720KJH6V800). "
                             "Ids come from the `id` of any article row.")
        if item not in ids:
            ids.append(item)
    if not ids:
        raise ValueError("Give at least one story id (TPS720KJH6V800).")
    if len(ids) > MAX_BULK_ARTICLES:
        raise ValueError(f"At most {MAX_BULK_ARTICLES} story ids per call.")
    return ids


# ---- tickers ---------------------------------------------------------------------------

_TICKER_HINT = ("Must be a Bloomberg ticker with its exchange or market suffix (AAPL:US, SPX:IND, EURUSD:CUR, "
                "GC1:COM) or a bloomberg.com quote link. /bloomberg/quotes/search finds the ticker of a name.")
_TICKER_PATHS = ("/quote/", "/profile/company/")


def _ticker(text):
    text = " ".join(text.upper().split())
    if not _TICKER_RE.match(text):
        raise ValueError(_TICKER_HINT)
    return text


def resolve_ticker(value):
    """A ticker (any case) or a quote / company link -> 'AAPL:US'."""
    value = (value or "").strip()
    parsed = _link(value)
    if parsed is None:
        return _ticker(value)
    path = unquote(parsed.path)
    for marker in _TICKER_PATHS:
        if path.startswith(marker):
            return _ticker(path[len(marker):].strip("/"))
    raise ValueError(_TICKER_HINT)


def resolve_tickers(value):
    """'AAPL:US, msft:us, <quote link>' -> the tickers, in order, repeats dropped."""
    tickers = []
    for raw in (value or "").split(","):
        if not raw.strip():
            continue
        ticker = resolve_ticker(raw)
        if ticker not in tickers:
            tickers.append(ticker)
    if not tickers:
        raise ValueError("Give at least one ticker (AAPL:US).")
    if len(tickers) > MAX_BULK_TICKERS:
        raise ValueError(f"At most {MAX_BULK_TICKERS} tickers per call.")
    return tickers


def quote_link(ticker):
    return f"{SITE}/quote/{ticker.replace(' ', '%20')}" if ticker else None


# ---- authors ---------------------------------------------------------------------------

_AUTHOR_HINT = ("Must be a bloomberg.com author link (https://www.bloomberg.com/authors/AXDw5O79HNg/nicola-m-white) "
                "or its last two parts (AXDw5O79HNg/nicola-m-white). /bloomberg/quotes/search finds an author by name.")


def resolve_author(value):
    """An author link, or its '<id>/<name>' -> '<id>/<name>'."""
    value = (value or "").strip()
    parsed = _link(value)
    text = value
    if parsed is not None:
        path = unquote(parsed.path)
        if not path.startswith("/authors/"):
            raise ValueError(_AUTHOR_HINT)
        text = path[len("/authors/"):]
    match = _AUTHOR_RE.match(text.strip("/"))
    if not match:
        raise ValueError(_AUTHOR_HINT)
    return f"{match.group(1)}/{match.group(2)}"


def author_link(slug):
    return f"{SITE}/authors/{slug}" if slug else None


# ---- sections --------------------------------------------------------------------------

_SECTION_HINT = ("Must be a section of bloomberg.com: its path (technology, economics, markets/fixed-income) "
                 "or its link (https://www.bloomberg.com/technology).")


def resolve_section(value):
    """A section's path or link -> the path, lower case, without slashes at its ends."""
    value = (value or "").strip()
    parsed = _link(value)
    text = unquote(parsed.path) if parsed is not None else value
    text = text.strip("/").lower()
    if not _SECTION_RE.match(text) or text.split("/")[0] in _NOT_SECTIONS:
        raise ValueError(_SECTION_HINT)
    return text
