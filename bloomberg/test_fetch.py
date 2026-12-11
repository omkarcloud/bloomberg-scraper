"""Offline tests for bloomberg/fetch.py: how an answer is read into the
error taxonomy, the links and headers a call goes out with, the exits a
lane rides and when one is set aside. Nothing here touches the network (the
session is a stand-in).

    python -m pytest bloomberg/test_fetch.py -q
"""
import json
import os
import sys
from urllib.parse import urlsplit

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from bloomberg import fetch  # noqa: E402
from scraper_utils.testing import hosted_only  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
ROBOT_PAGE = "<!DOCTYPE html><html><head><title>Bloomberg - Are you a robot?</title></head><body></body></html>"


class Response:
    def __init__(self, body="", status=200, url=None, content_type=None):
        self.status_code, self.url = status, url
        self._json = body if not isinstance(body, str) else None
        self.text = body if isinstance(body, str) else "{}"
        if content_type is None:
            content_type = "text/html" if isinstance(body, str) else "application/json"
        self.headers = {"content-type": content_type}

    def json(self):
        if self._json is None:
            raise ValueError("not JSON")
        return self._json


class Session:
    """Answers the queued responses in order and records the requests."""

    def __init__(self, exit, answers, made):
        self.exit, self.answers, self.made, self.closed = exit, answers, made, False

    def get(self, url, params=None, headers=None, timeout=None):
        self.made.append({"exit": self.exit, "url": url, "params": params, "headers": headers, "session": self})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if answer.url is None:
            answer.url = url
        return answer

    def close(self):
        self.closed = True


@pytest.fixture
def wired(monkeypatch):
    """fetch.py on stand-in sessions: `wired(answers)` queues them; every
    request made is kept on the result, with the exit its session rode."""
    made, queue, built = [], [], []

    def exit_session(exit=None, impersonate=None):
        built.append((exit, impersonate))
        return Session(exit, queue, made)

    monkeypatch.setattr(fetch.egress, "exit_session", exit_session)
    monkeypatch.setattr(fetch.retry.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(config, "BLOOMBERG_EXIT", "direct")
    monkeypatch.setattr(config, "BLOOMBERG_PAGE_EXIT", "datacenter:isp")
    monkeypatch.setattr(config, "BLOOMBERG_FALLBACK_EXITS", ("datacenter:isp", "datacenter:clean-fast"))
    fetch.reset_exits()
    fetch._drop_session()

    def queue_answers(answers):
        queue.extend(answers)
        return made

    queue_answers.made, queue_answers.built = made, built
    yield queue_answers
    fetch.reset_exits()
    fetch._drop_session()


# ---- what a refusal looks like -------------------------------------------------------

def test_is_refusal():
    assert fetch.is_refusal(403, "https://www.bloomberg.com/quote/AAPL:US", ROBOT_PAGE)
    assert fetch.is_refusal(429, "https://www.bloomberg.com/x", "")
    assert fetch.is_refusal(200, "https://www.bloomberg.com/tosv.html?url=L3F1b3RlL0FBUEw6VVM=", "<html>")
    assert fetch.is_refusal(200, "https://www.bloomberg.com/technology", ROBOT_PAGE)
    assert not fetch.is_refusal(200, "https://www.bloomberg.com/technology", "<html><title>Technology - Bloomberg</title>")
    assert not fetch.is_refusal(404, "https://www.bloomberg.com/quote/ZZZ:US", "<html><title>404</title>")
    assert not fetch.is_refusal(200, None, None)


# ---- the calls as they go out --------------------------------------------------------

def test_json_call_goes_out_as_the_page_sends_it(wired):
    made = wired([Response({"total": 0, "results": []})])
    fetch.fetch_search("interest rates", page=3, subtype="Video", start_time="-1w", end_time="2026-06-02")
    call = made[0]
    assert call["url"] == "https://www.bloomberg.com/nemo-next/api/search/query"
    assert call["params"] == {"query": "interest rates", "page": 3, "resource_subtypes": "Video", "start_time": "-1w",
                              "end_time": "2026-06-02"}
    assert call["headers"] == {
        "accept": "*/*", "priority": "u=1, i", "sec-fetch-dest": "empty", "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin", "x-enable-sst": "true",
        "referer": "https://www.bloomberg.com/search?query=interest%20rates"}
    # left to the session: the user agent, the client hints, the language and the encodings
    assert not {"user-agent", "accept-language", "accept-encoding", "cookie", "sec-ch-ua"} & set(call["headers"])
    assert wired.built == [(None, "chrome")]


def test_every_json_call_has_a_referer_and_the_fetch_headers(wired):
    made = wired([Response({"lookupResults": []}), Response([]), Response([]), Response([{"status": "fulfilled"}]),
                  Response({"id": "TPS720KJH6V800"}), Response({"id": "TPS720KJH6V800"}), Response({}),
                  Response([]), Response({"id": "AAPL:US"}), Response({}), Response([]), Response([])])
    fetch.fetch_lookup("tim cook", "US")
    fetch.fetch_popular()
    fetch.fetch_latest(2, "VIDEO")
    fetch.fetch_stories(["TPS720KJH6V800", "TPQRWMT3BZLX00"])
    fetch.fetch_story("TPS720KJH6V800")
    fetch.fetch_story_by_slug("2026-12-09/a-story")
    fetch.fetch_section_stories("phx-technology", 20, "technology")
    fetch.fetch_prices(["AAPL:US", "Z 1:IND"])
    fetch.fetch_quote("EQT", "AAPL:US")
    fetch.fetch_bars("AAPL:US")
    fetch.fetch_security_news("AAPL:US", "Company")
    fetch.fetch_market("stocks", "world-indexes/americas")
    for call in made:
        assert call["headers"]["referer"].startswith("https://www.bloomberg.com/")
        assert call["headers"]["sec-fetch-mode"] == "cors" and call["headers"]["accept"] == "*/*"
    paths = [urlsplit(call["url"]).path for call in made]
    assert paths == [
        "/nemo-next/api/search/lookup", "/nemo-next/api/popular-articles", "/lineup-next/api/stories",
        "/lineup-next/api/stories/TPS720KJH6V800,TPQRWMT3BZLX00", "/article/api/story/id/TPS720KJH6V800",
        "/lineup-next/api/daper/stories/slug", "/lineup-next/api/paginate", "/bazaar/api/quotes-price-data",
        "/bazaar/api/quote/EQT/AAPL:US", "/bazaar/api/bar-charts/AAPL:US", "/bazaar/api/security-news",
        "/bazaar/api/section-front/sections"]
    assert made[0]["params"] == {"query": "tim cook", "countryCode": "US"}
    assert made[2]["params"] == {"types": "VIDEO", "locale": "en", "pageNumber": 2, "limit": 50}
    assert made[3]["params"] == {"autofillData": "undefined"}
    assert made[6]["params"] == {"id": "archive_story_list", "page": "phx-technology", "offset": 20,
                                 "variation": "archive", "type": "lineup_content", "locale": "en"}
    assert made[6]["headers"]["referer"] == "https://www.bloomberg.com/technology"
    assert made[7]["params"] == {"tickers": "AAPL:US,Z 1:IND"}
    assert made[10]["params"] == {"ticker": "AAPL:US", "securityType": "Company"}
    assert made[11]["params"] == {"sectionFrontName": "stocks", "tabIdentifier": "world-indexes/americas", "locale": "en"}


def test_page_goes_out_as_a_navigation(wired):
    made = wired([Response("<html>ok</html>"), Response("<html>ok</html>"), Response("<html>ok</html>")])
    fetch.fetch_company_page("BRK/A:US")
    fetch.fetch_quote_page("Z 1:IND")
    fetch.fetch_author_page("AXDw5O79HNg/nicola-m-white")
    assert [call["url"] for call in made] == [
        "https://www.bloomberg.com/profile/company/BRK/A:US", "https://www.bloomberg.com/quote/Z%201:IND",
        "https://www.bloomberg.com/authors/AXDw5O79HNg/nicola-m-white"]
    headers = made[0]["headers"]
    assert headers["sec-fetch-mode"] == "navigate" and headers["sec-fetch-dest"] == "document"
    assert headers["upgrade-insecure-requests"] == "1" and "referer" not in headers
    assert headers["accept"].startswith("text/html,application/xhtml+xml")


# ---- answers into the taxonomy -------------------------------------------------------

def test_statuses(wired):
    with open(os.path.join(FIXTURES, "story_not_found.json"), encoding="utf-8") as f:
        not_found = json.load(f)                                # the site's own answer for an unknown story id
    assert "No story found" in not_found["message"]
    wired([Response(not_found, status=404)])
    with pytest.raises(fetch.BloombergNotFound) as e:
        fetch.fetch_story("ZZZZZZZZZZZZ00")
    assert str(e.value) == "story ZZZZZZZZZZZZ00 not found"
    wired([Response({"name": "UNEXPECTED_PARAMS", "message": "A limit (500) over the acceptable maximum"}, status=400)])
    with pytest.raises(fetch.BloombergBadRequest) as e:
        fetch.fetch_latest(1, "ARTICLE")
    assert "A limit (500)" in str(e.value)
    wired([Response("<html>404</html>", status=404)])
    with pytest.raises(fetch.BloombergNotFound):
        fetch.fetch_company_page("ZZZZZZ:US")


def test_a_failing_call_is_tried_again_and_then_given_up(wired, monkeypatch):
    monkeypatch.setattr(config, "BLOOMBERG_MAX_RETRIES", 3)
    made = wired([Response({"message": "ESOCKETTIMEDOUT"}, status=500), ConnectionError("reset"), Response([{"id": "a"}])])
    assert fetch.fetch_latest(1, "ARTICLE") == [{"id": "a"}]
    assert len(made) == 3 and len({id(call["session"]) for call in made}) == 3     # each try on a new session
    assert all(call["session"].closed for call in made[:2])
    wired([Response({}, status=503, content_type="text/html")] * 3)
    with pytest.raises(fetch.BloombergUpstreamError) as e:
        fetch.fetch_quote("EQT", "AAPL:US")
    assert not isinstance(e.value, fetch.BloombergBlocked) and "HTTP 503" in str(e.value)


def test_unexpected_payloads(wired, monkeypatch):
    monkeypatch.setattr(config, "BLOOMBERG_MAX_RETRIES", 1)
    wired([Response({"oops": 1})])
    with pytest.raises(fetch.BloombergUpstreamError):
        fetch.fetch_latest(1, "ARTICLE")            # a list was expected
    wired([Response({"total": 5})])
    with pytest.raises(fetch.BloombergUpstreamError):
        fetch.fetch_search("nvidia")                # no results list
    wired([Response({})])
    with pytest.raises(fetch.BloombergNotFound):
        fetch.fetch_story_by_slug("2026-12-09/nope")
    wired([Response("<html>not json</html>", content_type="application/json")])
    with pytest.raises(fetch.BloombergBlocked):
        fetch.fetch_popular()


def test_a_section_link_that_redirects_is_not_found(wired):
    wired([Response("<html>home</html>", url="https://www.bloomberg.com/")])
    with pytest.raises(fetch.BloombergNotFound):
        fetch.fetch_section_page("topics/artificial-intelligence")
    wired([Response("<html>tech</html>", url="https://www.bloomberg.com/technology/")])
    assert fetch.fetch_section_page("technology") == "<html>tech</html>"


# ---- the exits a lane rides ----------------------------------------------------------

@hosted_only
def test_lanes_and_their_exits(wired):
    assert fetch.exits(fetch.JSON_LANE) == [None, "datacenter:isp", "datacenter:clean-fast"]
    assert fetch.exits(fetch.PAGE_LANE) == ["datacenter:isp", "datacenter:clean-fast"]
    made = wired([Response([]), Response("<html>ok</html>"), Response([])])
    fetch.fetch_popular()
    fetch.fetch_author_page("AXDw5O79HNg/nicola-m-white")
    fetch.fetch_popular()
    assert [call["exit"] for call in made] == [None, "datacenter:isp", None]
    assert made[0]["session"] is made[2]["session"]            # the JSON lane keeps its session


@hosted_only
def test_a_refusal_on_the_own_address_sets_it_aside_for_every_call(wired):
    made = wired([Response(ROBOT_PAGE, status=403), Response([]), Response([])])
    assert fetch.fetch_popular() == []
    assert [call["exit"] for call in made] == [None, "datacenter:isp"]
    assert fetch.current_exit(fetch.JSON_LANE) == "datacenter:isp"
    fetch.fetch_popular()
    assert made[2]["exit"] == "datacenter:isp"                 # no second try on the address the site refused
    later = fetch.time.monotonic() + config.BLOOMBERG_BLOCK_HOLD_S + 1
    assert fetch.current_exit(fetch.JSON_LANE, now=later) is None


@hosted_only
def test_a_refusal_after_a_redirect_counts(wired):
    made = wired([Response("<html></html>", url="https://www.bloomberg.com/tosv.html?url=L2xhdGVzdA=="), Response([])])
    assert fetch.fetch_popular() == []
    assert [call["exit"] for call in made] == [None, "datacenter:isp"]


@hosted_only
def test_a_pool_is_set_aside_only_after_refusals_in_a_row(wired, monkeypatch):
    monkeypatch.setattr(config, "BLOOMBERG_POOL_REFUSALS_TO_HOLD", 3)
    monkeypatch.setattr(config, "BLOOMBERG_MAX_RETRIES", 4)
    refused = Response(ROBOT_PAGE, status=403)
    made = wired([refused, refused, Response("<html>ok</html>")])
    fetch.fetch_author_page("a/b")
    assert [call["exit"] for call in made] == ["datacenter:isp"] * 3   # a new address of the same pool each time
    assert len({id(call["session"]) for call in made}) == 3
    made.clear()
    wired([refused, refused, refused, Response("<html>ok</html>")])    # the pass above reset the count
    fetch.fetch_author_page("a/b")
    assert [call["exit"] for call in made] == ["datacenter:isp"] * 3 + ["datacenter:clean-fast"]
    assert fetch.current_exit(fetch.PAGE_LANE) == "datacenter:clean-fast"
    assert fetch.current_exit(fetch.JSON_LANE) is None                 # the other lane's first exit is untouched


@hosted_only
def test_when_every_exit_is_set_aside_the_one_free_first_is_used(wired, monkeypatch):
    now = 1000.0
    fetch.note_refusal(None, now=now)
    for name in ("datacenter:isp", "datacenter:clean-fast"):
        for _ in range(config.BLOOMBERG_POOL_REFUSALS_TO_HOLD):
            fetch.note_refusal(name, now=now + (5 if name.endswith("isp") else 9))
    assert fetch.current_exit(fetch.JSON_LANE, now=now + 10) is None
    assert fetch.current_exit(fetch.PAGE_LANE, now=now + 10) == "datacenter:isp"


@hosted_only
def test_a_page_session_carries_a_few_pages_then_a_new_address(wired, monkeypatch):
    monkeypatch.setattr(config, "BLOOMBERG_PAGE_CALLS_PER_SESSION", 3)
    made = wired([Response("<html>ok</html>")] * 7)
    for _ in range(7):
        fetch.fetch_author_page("a/b")
    sessions = [id(call["session"]) for call in made]
    assert sessions[0] == sessions[1] == sessions[2] != sessions[3]
    assert sessions[3] == sessions[4] == sessions[5] != sessions[6]
    assert made[0]["session"].closed and not made[6]["session"].closed


@hosted_only
def test_fallbacks_can_be_switched_off(wired, monkeypatch):
    monkeypatch.setattr(config, "BLOOMBERG_FALLBACK_EXITS", ())
    monkeypatch.setattr(config, "BLOOMBERG_MAX_RETRIES", 2)
    assert fetch.exits(fetch.JSON_LANE) == [None] and fetch.exits(fetch.PAGE_LANE) == ["datacenter:isp"]
    made = wired([Response(ROBOT_PAGE, status=403), Response(ROBOT_PAGE, status=403)])
    with pytest.raises(fetch.BloombergBlocked):
        fetch.fetch_popular()
    assert [call["exit"] for call in made] == [None, None]
