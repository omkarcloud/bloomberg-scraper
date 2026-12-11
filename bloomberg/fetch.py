"""Bloomberg transport: plain curl_cffi with chrome TLS on the JSON calls
www.bloomberg.com's own pages make, plus five kinds of page for what only a
page carries. No browser, no login, no cookie and no token.

The site sits behind a bot manager that scores a request by its address,
its TLS handshake and its headers. What it asks of a plain client
(measured 2026-12-10, notes/config/bloomberg.md):

  * the headers of the site's own page. A JSON call without `referer` and
    the `sec-fetch-*` set is refused on every exit; with them it passes.
    Each kind of call below goes out with the headers the page sent
    (JSON_HEADERS, SEARCH_HEADERS, PAGE_HEADERS, read from the page's own
    requests on 2026-12-10), minus the per-request trace ids of the page's
    monitoring script.
  * JSON calls may share a session: 20 of 20 on one address at 2 a second.
  * page navigations are counted per address: 4 to 10 in a row pass, then
    every one is refused, cookies or not. So pages ride their own exit, where
    every session is a new address, and a session carries
    config.BLOOMBERG_PAGE_CALLS_PER_SESSION of them.

Two lanes, each one session per request thread:

  json   config.BLOOMBERG_EXIT, then config.BLOOMBERG_FALLBACK_EXITS
  page   config.BLOOMBERG_PAGE_EXIT, then config.BLOOMBERG_FALLBACK_EXITS

A refusal sets an exit aside for config.BLOOMBERG_BLOCK_HOLD_S, for every
thread: at once when the exit is one fixed address (the server's own), after
config.BLOOMBERG_POOL_REFUSALS_TO_HOLD refusals in a row when every session
of it is a new address. New sessions then ride the next exit of the lane.

Upstream calls (all GET, all on https://www.bloomberg.com):

  /nemo-next/api/search/query        story search: 10 rows a page by relevance,
                                     or the top 100 in time order (no paging)
  /nemo-next/api/search/lookup       securities, authors and people by name
  /nemo-next/api/popular-articles    the most read stories (35)
  /lineup-next/api/stories           the newest stories, 50 a call
  /lineup-next/api/stories/<ids>     summary rows for up to 50 story ids
  /lineup-next/api/paginate          a section's story list, 10 a call (6 in
                                     some sections)
  /lineup-next/api/daper/stories/slug  the story behind a link's <date>/<slug>
  /article/api/story/id/<id>         one story in full, any kind
  /bazaar/api/quotes-price-data      price rows for up to 200 tickers; unknown
                                     tickers are left out
  /bazaar/api/quote/<kind>/<ticker>  one security in full with its price series
  /bazaar/api/bar-charts/<ticker>    balance sheet, income and cash flow bars
                                     (neither knows a ticker with a slash,
                                     BRK/A:US: the quote page carries both)
  /bazaar/api/security-news          the 20 newest stories about a security
  /bazaar/api/section-front/sections one tab of a markets page
  pages: /<section> (its page id and the stories placed above its list),
         /authors/<id>/<name>, /profile/company/<ticker>, /quote/<ticker>
         (when the quote call fails), a story page (when the slug call
         knows no such story)

How the site refuses: HTTP 403 with its "Are you a robot?" page, the same
page as HTTP 200 after a redirect to /tosv.html, or HTTP 429.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  BloombergUpstreamError  transport failure / 5xx / unexpected body   retryable
  BloombergBlocked        a refusal as above, or a page where JSON
                          was expected                                retryable
  BloombergBadRequest     the site rejected the parameters (400)      never retried
  BloombergNotFound       unknown story / page                        never retried
"""
import threading
import time
from types import SimpleNamespace
from urllib.parse import quote, urlparse

import config
import egress
from bloomberg.refs import LATEST_PAGE_SIZE, SITE
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import retry, sessions

IMPERSONATE = "chrome"
JSON_TIMEOUT = 25
PAGE_TIMEOUT = 30

# What the site's pages send with a JSON call (accept-language, user-agent
# and the client hints are the session's own).
JSON_HEADERS = {
    "accept": "*/*",
    "priority": "u=1, i",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}
SEARCH_HEADERS = {**JSON_HEADERS, "x-enable-sst": "true"}       # the search page's own extra header
# What a browser sends when it opens a page of the site from the address bar
# (the research's Chrome also listed image/jxl, which the impersonated Chrome
# does not: the list here is that Chrome's own).
PAGE_HEADERS = {
    "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,"
               "application/signed-exchange;v=b3;q=0.7"),
    "priority": "u=0, i",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}

ROBOT_MARKER = "Are you a robot"        # the title of the refusal page, whatever its status
ROBOT_PATH = "/tosv.html"               # where a refused request is redirected


class BloombergUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload — retryable."""


class BloombergBlocked(BloombergUpstreamError, Blocked):
    """The site's refusal page, 403 / 429, or a page where JSON was expected — retryable."""

    def __init__(self, message, exit=None):
        super().__init__(message)
        self.exit = exit


class BloombergBadRequest(BadRequest):
    """The site rejected the parameters (HTTP 400) — never retried."""


class BloombergNotFound(NotFound):
    """No such story or page — never retried."""


# ---- exits -----------------------------------------------------------------------------

# Process-wide: one thread's refusal spares the other 63 the same try.
_held = {}                  # exit -> time.monotonic() until which it is set aside
_refusals = {}              # exit -> refusals in a row (pools only)
_exits_lock = threading.Lock()

JSON_LANE, PAGE_LANE = "json", "page"


def _is_fixed(name):
    """True for an exit that is one address (the server's own): a refusal
    there is the address's, not one session's."""
    return name in (None, "", "direct")


def exits(lane):
    """The lane's exits in the order they are tried, repeats dropped."""
    first = config.BLOOMBERG_PAGE_EXIT if lane == PAGE_LANE else config.BLOOMBERG_EXIT
    ladder = []
    for name in (first, *(getattr(config, "BLOOMBERG_FALLBACK_EXITS", None) or ())):
        name = None if _is_fixed(name) else name
        if name not in ladder:
            ladder.append(name)
    return ladder


def current_exit(lane, now=None):
    """The lane's first exit that is not set aside; when all are, the one
    whose hold ends first."""
    now = time.monotonic() if now is None else now
    ladder = exits(lane)
    with _exits_lock:
        for name in ladder:
            if _held.get(name, 0) <= now:
                return name
        return min(ladder, key=lambda name: _held.get(name, 0))


def note_refusal(name, now=None):
    """The site refused a request on `name`: a fixed address is set aside at
    once, a pool after BLOOMBERG_POOL_REFUSALS_TO_HOLD refusals in a row."""
    now = time.monotonic() if now is None else now
    with _exits_lock:
        if not _is_fixed(name):
            _refusals[name] = _refusals.get(name, 0) + 1
            if _refusals[name] < config.BLOOMBERG_POOL_REFUSALS_TO_HOLD:
                return
            _refusals[name] = 0
        _held[name] = now + config.BLOOMBERG_BLOCK_HOLD_S
    print(f"bloomberg: exit {name or 'direct'} set aside for {config.BLOOMBERG_BLOCK_HOLD_S} s")


def note_pass(name):
    if not _is_fixed(name) and _refusals.get(name):
        with _exits_lock:
            _refusals[name] = 0


def reset_exits():
    """Tests: forget every hold and count."""
    with _exits_lock:
        _held.clear()
        _refusals.clear()


# ---- sessions --------------------------------------------------------------------------

# One curl session per request thread and lane (a curl handle must not be
# shared across threads). The calls are stateless: no cookie or token is
# needed, so nothing else lives here.
_local = threading.local()


def _lanes():
    lanes = getattr(_local, "lanes", None)
    if lanes is None:
        lanes = _local.lanes = {}
    return lanes


def _drop_session(lane=None):
    """Close the thread's session of a lane (or of both), so the next call
    rides a fresh connection and, on a pool, a fresh address."""
    lanes = _lanes()
    for name in ([lane] if lane else list(lanes)):
        state = lanes.pop(name, None)
        if state:
            sessions.close_quietly(state["session"])


def _session(lane):
    """(session, exit) for this thread's next call on `lane`. A session on an
    exit that has since been set aside is replaced, and so is a page session
    that has carried its share of navigations."""
    lanes = _lanes()
    state = lanes.get(lane)
    name = current_exit(lane)
    if state and (state["exit"] != name or
                  (lane == PAGE_LANE and state["calls"] >= config.BLOOMBERG_PAGE_CALLS_PER_SESSION)):
        _drop_session(lane)
        state = None
    if state is None:
        state = lanes[lane] = {"session": egress.exit_session(name, impersonate=IMPERSONATE), "exit": name,
                               "calls": 0}
    state["calls"] += 1
    return state["session"], name


def _on_failure(lane, error):
    if isinstance(error, BloombergBlocked):
        note_refusal(error.exit)
    _drop_session(lane)
    print(f"bloomberg: attempt failed: {error}")


def _retrying(fn, lane):
    """fn() under the site's retry policy: BloombergUpstreamError only
    (Blocked included), each retry on a fresh session; BadRequest and
    NotFound surface at once."""
    policy = SimpleNamespace(MAX_RETRIES=config.BLOOMBERG_MAX_RETRIES, RETRY_BACKOFF=config.BLOOMBERG_RETRY_BACKOFF)
    return retry.run(fn, policy, BloombergUpstreamError, lambda e: _on_failure(lane, e))


# ---- one request -----------------------------------------------------------------------

def is_refusal(status, url, text):
    """True for the site's refusal: 403 / 429, a redirect that ended on its
    robot page, or that page under any status."""
    if status in (403, 429) or ROBOT_PATH in (url or ""):
        return True
    return ROBOT_MARKER in (text or "")[:3000]


def _error_message(resp):
    """The `message` of the site's JSON error body, shortened."""
    try:
        return str(resp.json().get("message") or "")[:200]
    except Exception:
        return ""


def _send(lane, url, params, headers, label, timeout):
    sess, name = _session(lane)
    try:
        resp = sess.get(url, params=params, headers=headers, timeout=timeout)
    except Exception as e:
        raise BloombergUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
    status = resp.status_code
    is_html = "html" in (resp.headers.get("content-type") or "")
    if is_refusal(status, str(resp.url), resp.text if is_html or status in (403, 429) else ""):
        raise BloombergBlocked(f"refused (HTTP {status}) for {label} on exit {name or 'direct'}", exit=name)
    note_pass(name)
    return resp, name


def _get_json(path, params, referer, label, headers=JSON_HEADERS):
    """GET a JSON call -> the decoded value. 404 -> NotFound; 400 ->
    BadRequest with the site's message; another status -> upstream error; a
    body that is not JSON -> Blocked (a page where data was expected)."""
    def once():
        resp, name = _send(JSON_LANE, SITE + path, params, {**headers, "referer": SITE + referer}, label,
                           JSON_TIMEOUT)
        status = resp.status_code
        if status == 404:
            raise BloombergNotFound(f"{label} not found")
        if status == 400:
            raise BloombergBadRequest(_error_message(resp) or f"the site rejected {label}")
        if status != 200:
            raise BloombergUpstreamError(f"HTTP {status} for {label}: {_error_message(resp) or resp.text[:80]!r}")
        try:
            return resp.json()
        except Exception:
            raise BloombergBlocked(f"non-JSON answer for {label}: {resp.text[:80]!r}", exit=name)
    return _retrying(once, JSON_LANE)


def _get_page(path, label, same_path=False):
    """GET a page -> its HTML. 404 -> NotFound; another status -> upstream
    error. `same_path`: a redirect to another page is NotFound too (the site
    sends a link it has retired to its home page)."""
    def once():
        resp, _ = _send(PAGE_LANE, SITE + path, None, PAGE_HEADERS, label, PAGE_TIMEOUT)
        status = resp.status_code
        if status == 404:
            raise BloombergNotFound(f"{label} not found")
        if status != 200:
            raise BloombergUpstreamError(f"HTTP {status} for {label}")
        if same_path and urlparse(str(resp.url)).path.rstrip("/") != path.rstrip("/"):
            raise BloombergNotFound(f"{label} not found")
        return resp.text
    return _retrying(once, PAGE_LANE)


def _expect(payload, kind, label):
    if not isinstance(payload, kind):
        raise BloombergUpstreamError(f"unexpected payload for {label}: {str(payload)[:120]!r}")
    return payload


def _ticker_path(ticker):
    """A ticker inside a link ('Z 1:IND' -> 'Z%201:IND')."""
    return quote(ticker, safe=":/")


# ---- stories ---------------------------------------------------------------------------

def fetch_search(query, page=1, sort=None, subtype=None, start_time=None, end_time=None):
    """One answer of the story search: {total, results, page, pagination,
    queryMetadata}. `sort` is the site's value (time:desc / time:asc) or
    None for relevance; a sorted answer holds up to 100 rows and has no
    other page."""
    params = {"query": query, "page": page}
    if sort:
        params["sort"] = sort
    if subtype:
        params["resource_subtypes"] = subtype
    if start_time:
        params["start_time"] = start_time
    if end_time:
        params["end_time"] = end_time
    payload = _get_json("/nemo-next/api/search/query", params, "/search?query=" + quote(query),
                        f"search {query!r}", headers=SEARCH_HEADERS)
    if not isinstance(_expect(payload, dict, "search").get("results"), list):
        raise BloombergUpstreamError(f"search {query!r} answered no results: {str(payload)[:120]!r}")
    return payload


def fetch_lookup(query, country):
    """Securities, authors and people matching a name, by group."""
    payload = _get_json("/nemo-next/api/search/lookup", {"query": query, "countryCode": country},
                        "/search?query=" + quote(query), f"lookup {query!r}")
    if not isinstance(_expect(payload, dict, "lookup").get("lookupResults"), list):
        raise BloombergUpstreamError(f"lookup {query!r} answered no groups: {str(payload)[:120]!r}")
    return payload


def fetch_popular():
    """The most read stories (the site keeps 35; a page size above that answers them all)."""
    payload = _get_json("/nemo-next/api/popular-articles", {"pageNumber": 1, "storiesPerPage": 50}, "/",
                        "popular stories")
    return _expect(payload, list, "popular stories")


def fetch_latest(page, types):
    """One page of the newest stories, LATEST_PAGE_SIZE rows; a page past the end answers []."""
    params = {"types": types, "locale": "en", "pageNumber": page, "limit": LATEST_PAGE_SIZE}
    return _expect(_get_json("/lineup-next/api/stories", params, "/latest", f"latest page {page}"), list, "latest")


def fetch_stories(ids):
    """Summary rows for story ids: [{status, value}] in the order asked; an
    unknown id answers an entry without `value`."""
    label = f"stories {','.join(ids)[:60]}"
    payload = _get_json("/lineup-next/api/stories/" + ",".join(ids), {"autofillData": "undefined"}, "/", label)
    return _expect(payload, list, label)


def fetch_story(story_id):
    """One story in full. Unknown id -> NotFound."""
    label = f"story {story_id}"
    payload = _get_json(f"/article/api/story/id/{story_id}", {"languagePreference": "en"}, "/", label)
    if not _expect(payload, dict, label).get("id"):
        raise BloombergUpstreamError(f"{label} answered no id: {str(payload)[:120]!r}")
    return payload


def fetch_story_by_slug(slug):
    """The site's record of the story behind a link's '<date>/<slug>' (its
    `id` is what fetch_story takes). Unknown slug -> NotFound."""
    label = f"story {slug}"
    payload = _get_json("/lineup-next/api/daper/stories/slug", {"slug": slug}, "/", label)
    if not _expect(payload, dict, label).get("id"):
        raise BloombergNotFound(f"{label} not found")
    return payload


def fetch_story_page(path):
    """A story's page (HTML). Unknown link -> NotFound."""
    return _get_page(path, f"story page {path}")


# ---- sections and authors --------------------------------------------------------------

def fetch_section_page(section):
    """A section's page (HTML): its data names the page id the paging call
    takes and holds the stories placed above the list. A link the site has
    retired (it redirects elsewhere) -> NotFound."""
    return _get_page("/" + section, f"section {section}", same_path=True)


def fetch_section_stories(page_id, offset, section):
    """One paging call of a section's story list (the section's page size of rows from `offset`)."""
    params = {"id": "archive_story_list", "page": page_id, "offset": offset, "variation": "archive",
              "type": "lineup_content", "locale": "en"}
    label = f"section {section} offset {offset}"
    return _expect(_get_json("/lineup-next/api/paginate", params, "/" + section, label), dict, label)


def fetch_author_page(author):
    """An author's page (HTML). Unknown author -> NotFound."""
    return _get_page("/authors/" + author, f"author {author}")


# ---- securities ------------------------------------------------------------------------

def fetch_prices(tickers):
    """Price rows for tickers of any kind, in one call; tickers the site does
    not know are left out of the answer."""
    label = f"prices {','.join(tickers)[:60]}"
    payload = _get_json("/bazaar/api/quotes-price-data", {"tickers": ",".join(tickers)},
                        "/quote/" + _ticker_path(tickers[0]), label)
    return _expect(payload, list, label)


def fetch_quote(kind, ticker):
    """One security in full. `kind` is the site's code for what the ticker
    is (EQT, ETP, OEF, IND, CUR, COM, GOV: the `type` of its price row); under
    another kind the site answers the record with most fields empty."""
    label = f"quote {ticker}"
    path = _ticker_path(ticker)
    payload = _get_json(f"/bazaar/api/quote/{kind}/{path}", {"locale": "en"}, "/quote/" + path, label)
    if not _expect(payload, dict, label).get("id"):
        raise BloombergUpstreamError(f"{label} answered no id: {str(payload)[:120]!r}")
    return payload


def fetch_bars(ticker):
    """A company's financial bars: nine measures, quarterly and annual."""
    path = _ticker_path(ticker)
    label = f"financials {ticker}"
    return _expect(_get_json(f"/bazaar/api/bar-charts/{path}", None, "/quote/" + path, label), dict, label)


def fetch_security_news(ticker, security_type):
    """The newest stories about a security. The site wants `securityType`
    (it answers 404 without one) but the value changes nothing."""
    label = f"news {ticker}"
    payload = _get_json("/bazaar/api/security-news", {"ticker": ticker, "securityType": security_type},
                        "/quote/" + _ticker_path(ticker), label)
    return _expect(payload, list, label)


def fetch_market(market, tab):
    """One tab of a markets page: its tables, each with columns and rows."""
    label = f"market {market}/{tab}"
    payload = _get_json("/bazaar/api/section-front/sections",
                        {"sectionFrontName": market, "tabIdentifier": tab, "locale": "en"}, "/markets/" + market, label)
    return _expect(payload, list, label)


def fetch_quote_page(ticker):
    """A security's quote page (HTML): its data holds the quote call's record
    and the bar call's. The one way to a ticker with a slash (BRK/A:US), which
    the two JSON calls answer 404 for. Unknown ticker -> NotFound."""
    return _get_page("/quote/" + quote(ticker, safe=":/"), f"quote page {ticker}")


def fetch_company_page(ticker):
    """A company's profile page (HTML). A ticker that is no company -> NotFound."""
    return _get_page("/profile/company/" + quote(ticker, safe=":/"), f"company {ticker}")
