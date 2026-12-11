"""Offline tests for bloomberg/parsers.py against the raw captures in
fixtures/ (taken 2026-12-10; the large ones are kept packed). The stories'
text past what a signed-out visitor sees is cut: a body keeps its first two
paragraphs, and every later block keeps its place with a placeholder text.

    python -m pytest bloomberg/test_parsers.py -q
"""
import gzip
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bloomberg import parsers  # noqa: E402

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


def keys_snake_case(value, path=""):
    """Every key of an answer is snake_case."""
    if isinstance(value, dict):
        for key, inner in value.items():
            assert re.fullmatch(r"[a-z][a-z0-9_]*", key), f"{path}.{key}"
            keys_snake_case(inner, f"{path}.{key}")
    elif isinstance(value, list):
        for inner in value:
            keys_snake_case(inner, path + "[]")


# ---- one story -----------------------------------------------------------------------

def test_story_article():
    story = parsers.parse_story(load("story_article.json"))
    keys_snake_case(story)
    assert story["id"] == "TPS720KJH6V800" and story["type"] == "article"
    assert story["headline"] == "Nvidia Warns of ‘Material’ Fines Tied to Taiwan Chip Flows"
    assert story["link"] == ("https://www.bloomberg.com/news/articles/2026-12-09/"
                             "nvidia-files-latest-quarterly-report-before-final-sec-deadline")
    assert story["summary"].startswith("Nvidia Corp. warned in a delayed regulatory filing")
    assert story["byline"] == "Nicola M White and Ian King" and story["contributors"] == ["Dylan Sloan"]
    assert story["section"] == "technology" and story["secondary_sections"] == ["technology", "markets"]
    assert story["published_at"] == "2026-12-09T21:44:32Z" and story["updated_at"] == "2026-12-10T03:21:03Z"
    assert story["update_note"] == "(Updates with BI commentary from the 16th paragraph.)"
    assert story["is_premium"] is False and story["is_metered"] is True and story["has_registration_wall"] is False
    assert story["is_opinion"] is False and story["is_corrected"] is False
    first = story["authors"][0]
    assert first == {"id": "24178916", "name": "Nicola M White",
                     "link": "https://www.bloomberg.com/authors/AXDw5O79HNg/nicola-m-white", "bio": None,
                     "location": "Washington", "image": first["image"], "roles": ["by", "reporter"],
                     "is_editorial_board": False}
    assert first["image"].startswith("https://assets.bwbx.io/images/") and len(story["authors"]) == 2
    assert story["image"].startswith("https://assets.bwbx.io/images/")
    assert story["lede"]["type"] == "video" and story["lede"]["duration_seconds"] == 176
    assert story["lede"]["id"] == "e35eba28-5128-4a0e-9c61-47d643513cd3"
    assert [i["id"] for i in story["images"]] == ["478296912", "478301983"]
    assert story["images"][0]["width"] == 2000 and story["images"][0]["alt"] == "Nvidia branding."
    assert story["videos"][0]["stream_link"].endswith(".m3u8?idType=BMMP")
    assert story["audios"][0]["duration_seconds"] == 1132 and story["audios"][0]["audio_link"].endswith("audio.mp3")
    assert story["tags"][0] == {"id": "TW", "name": "Taiwan", "type": "Country", "relevance_score": 8.390980996507896}
    assert len(story["tags"]) == 33 and story["most_relevant_tags"][0] == "Taiwan" and len(story["keywords"]) == 23
    assert story["tickers"][0] == "NVDA:US" and len(story["tickers"]) == 3
    assert story["collection"]["title"] == "Nvidia" and len(story["collection"]["links"]) == 6
    assert story["collection"]["links"][0]["link"].startswith("https://www.bloomberg.com/graphics/")


def test_story_body_is_what_the_page_prints():
    """The opening returned is exactly the paragraphs the story's own page
    carries in its markup before the paywall placeholders."""
    html = raw("story_page_article.html")
    markup = html.split('<script id="__NEXT_DATA__"')[0]
    printed = re.findall(r'<p[^>]*data-component="paragraph"[^>]*>(.*?)</p>', markup, re.S)
    assert len(printed) == parsers.PREVIEW_PARAGRAPHS == 2
    printed = [parsers.clean(re.sub(r"<[^>]+>", "", p)) for p in printed]
    story = parsers.parse_story(parsers.story_of_page(html))
    assert story["body"].split("\n\n") == printed
    assert story["is_body_truncated"] is True


def test_story_whole_body_and_unshown_fields_are_switched():
    data = load("story_article.json")
    shown = parsers.parse_story(data)
    for key in ("ai_summary", "ai_summary_at", "news_codes", "read_aloud", "footnotes"):
        assert key not in shown
    assert "twitter" not in shown["authors"][0]
    assert len(shown["body"].split("\n\n")) == 2
    whole = parsers.parse_story(data, full_body=True, unshown=True)
    assert whole["is_body_truncated"] is False and len(whole["body"].split("\n\n")) > 20
    assert whole["body"].startswith(shown["body"])
    assert "- " in whole["body"]                                 # a list block, one dash per item
    assert whole["read_aloud"]["duration_seconds"] == 492 and whole["read_aloud"]["audio_link"].endswith(".mp3")
    assert len(whole["ai_summary"]) == 3 and whole["ai_summary_at"] == "2026-12-10T03:21:09Z"
    assert len(whole["news_codes"]) == 201 and "twitter" in whole["authors"][0]
    opinion = parsers.parse_story(load("story_opinion.json"), unshown=True)
    assert opinion["authors"][0]["twitter"] == "conorsen"


def test_story_kinds():
    opinion = parsers.parse_story(load("story_opinion.json"))
    assert opinion["is_opinion"] is True and opinion["type"] == "article" and opinion["is_body_truncated"] is True
    assert opinion["disclaimer"].startswith("This column reflects the personal views")
    assert opinion["authors"][0]["bio"].startswith("Conor Sen is a former Bloomberg Opinion columnist")
    assert opinion["lede"]["type"] == "image" and opinion["label"] == "Economics"
    premium = parsers.parse_story(load("story_premium_newsletter.json"))
    assert premium["type"] == "newsletter" and premium["is_premium"] is True and premium["is_body_truncated"] is True
    assert len(premium["body"].split("\n\n")) == 2
    video = parsers.parse_story(load("story_video.json"))        # not metered: the page prints its whole description
    assert video["type"] == "video" and video["is_metered"] is False and video["is_body_truncated"] is False
    assert video["lede"]["type"] == "video" and video["lede"]["duration_seconds"] == 2646 and video["authors"] == []
    audio = parsers.parse_story(load("story_audio.json"))        # a podcast's notes are printed whole
    assert audio["type"] == "audio" and audio["is_body_truncated"] is False and len(audio["body"]) > 800
    assert audio["audios"][0]["audio_link"].startswith("https://")


def test_story_sparse():
    blog = parsers.parse_story(load("story_liveblog.json"))      # a live blog: no body, no authors
    assert blog["type"] == "liveblog" and blog["body"] is None and blog["is_body_truncated"] is False
    assert blog["authors"] == [] and blog["byline"] == "Bloomberg News" and blog["videos"] == [] and blog["audios"] == []
    assert blog["headline"] and blog["link"].startswith("https://www.bloomberg.com/news/live-blog/")
    empty = parsers.parse_story({})
    assert empty["id"] is None and empty["body"] is None and empty["authors"] == [] and empty["tags"] == []
    assert empty["lede"] is None and empty["collection"] is None and empty["is_body_truncated"] is False


def test_story_of_page():
    assert parsers.story_of_page(raw("story_page_article.html"))["id"] == "TPS720KJH6V800"
    assert parsers.story_of_page(raw("story_page_not_found.html")) is None
    assert parsers.is_error_page(raw("story_page_not_found.html")) is True
    assert parsers.is_error_page(raw("story_page_article.html")) is False
    assert parsers.story_of_page("") is None and parsers.story_of_page("<html></html>") is None


def test_body_blocks():
    body = {"type": "document", "content": [
        {"type": "inline-newsletter", "content": []},
        {"type": "paragraph", "content": [{"type": "entity", "content": [{"type": "text", "value": "Acme Corp."}]},
                                           {"type": "text", "value": " rose."}]},
        {"type": "div", "content": [{"type": "heading", "content": [{"type": "text", "value": "Inside"}]}]},
        {"type": "ad", "content": []},
        {"type": "paragraph", "content": [{"type": "text", "value": "Second."}]},
        {"type": "list", "content": [{"type": "listItem", "content": [{"type": "text", "value": "one"}]},
                                      {"type": "listItem", "content": [{"type": "text", "value": "two"}]}]},
        {"type": "tabularData", "content": [{"type": "row", "content": [
            {"type": "cell", "content": [{"type": "text", "value": "a"}]},
            {"type": "cell", "content": [{"type": "text", "value": "b"}]}]}]},
        {"type": "blockquote", "content": [{"type": "paragraph", "content": [{"type": "text", "value": "Quoted."}]}]},
        {"type": "paragraph", "content": [{"type": "text", "value": "Third."}]},
    ]}
    assert parsers.parse_body(body, False) == ("Acme Corp. rose.\n\nSecond.", True)
    assert parsers.parse_body(body, True) == (
        "Acme Corp. rose.\n\nInside\n\nSecond.\n\n- one\n- two\n\na | b\n\nQuoted.\n\nThird.", False)
    short = {"content": body["content"][:2]}
    assert parsers.parse_body(short, False) == ("Acme Corp. rose.", False)
    assert parsers.parse_body(None, False) == (None, False) and parsers.parse_body({}, True) == (None, False)


def test_footnotes_are_read_from_inside_their_block():
    data = load("story_article.json")
    assert data["footnotes"]["content"] == [{"type": "footnotes", "content": []}]     # the site's shape: one block
    assert parsers.parse_story(data, full_body=True)["footnotes"] is None            # a story without a note
    data["footnotes"]["content"][0]["content"] = [
        {"type": "footnote", "content": [{"type": "paragraph", "content": [{"type": "text", "value": "First note."}]}]},
        {"type": "footnote", "content": [{"type": "text", "value": "Second note."}]}]
    assert parsers.parse_story(data, full_body=True)["footnotes"] == "First note.\n\nSecond note."
    assert "footnotes" not in parsers.parse_story(data)
    assert parsers.parse_footnotes(None) is None and parsers.parse_footnotes({}) is None


# ---- story rows ----------------------------------------------------------------------

def test_search_page():
    parsed = parsers.parse_search(load("search_nvidia_page_2.json"))
    keys_snake_case(parsed)
    assert parsed["total"] == 5164
    assert parsed["entities"] == [{"type": "company", "name": "NVIDIA Corp", "ticker": "NVDA:US"}]
    assert len(parsed["results"]) == 10
    first = parsed["results"][0]
    assert first == {
        "id": "TPQRWMT3BZLX00", "headline": "DOJ Case Renews Focus on What Nvidia Knew of Alleged Smuggling",
        "link": first["link"], "type": "article", "summary": first["summary"], "byline": "Ian King and Maggie Eastland",
        "section": "technology", "series": None, "image": first["image"], "video": None,
        "published_at": "2026-12-09T01:22:28Z", "is_opinion": False}
    assert first["link"].startswith("https://www.bloomberg.com/news/articles/2026-12-09/")
    assert first["summary"].startswith("A freshly unsealed indictment")
    assert "read_aloud" not in first
    aloud = parsers.parse_search(load("search_nvidia_page_2.json"), read_aloud=True)["results"][0]["read_aloud"]
    assert aloud["audio_link"].endswith(".mp3") and aloud["duration_seconds"] > 60 and aloud["voice"]


def test_search_kinds_and_time_order():
    video = parsers.parse_search(load("search_nvidia_video.json"))
    assert video["total"] == 1306 and {r["type"] for r in video["results"]} == {"video"}
    assert video["results"][0]["video"]["id"] == "4c47faec-9c40-4138-8af2-c807e59f32c2"
    assert video["results"][0]["video"]["stream_link"].endswith(".m3u8?idType=BMMP")
    assert video["results"][0]["byline"] is None
    newest = parsers.parse_search(load("search_nvidia_newest.json"))
    days = [r["published_at"] for r in newest["results"]]
    assert len(days) == 100 and days == sorted(days, reverse=True) and newest["total"] == 5168
    assert {r["type"] for r in newest["results"]} == {"article", "audio", "newsletter", "video"}
    assert any(r["series"] for r in newest["results"])          # a newsletter row names its series


def test_search_empty():
    for name in ("search_no_result.json", "search_past_end.json"):
        parsed = parsers.parse_search(load(name))
        assert parsed["results"] == []
    assert parsers.parse_search(load("search_no_result.json"))["total"] == 0
    assert parsers.parse_search(load("search_past_end.json"))["total"] == 5164
    assert parsers.parse_search({}) == {"total": 0, "entities": [], "results": []}


def test_popular():
    rows = parsers.parse_popular(load("popular.json"))
    assert len(rows) == 35
    assert list(rows[0]) == ["id", "headline", "link", "type", "summary", "byline", "image", "published_at", "is_opinion"]
    assert rows[0]["id"] == "TPRB73N3N09600" and rows[0]["type"] == "article"
    assert rows[0]["link"] == ("https://www.bloomberg.com/news/articles/2026-12-10/"
                               "pharmacist-who-started-on-3-a-month-is-now-billionaire-in-india")
    assert all(r["link"].startswith("https://www.bloomberg.com/") and r["headline"] for r in rows)
    assert parsers.parse_popular([]) == [] and parsers.parse_popular(None) == []


def test_story_rows():
    rows = parsers.parse_story_rows(load("latest_page.json"))
    keys_snake_case(rows)
    assert len(rows) == 50
    first = rows[0]
    assert first["id"] == "TPTG5ST96OSH00" and first["type"] == "article" and first["is_premium"] is False
    assert first["link"] == ("https://www.bloomberg.com/news/articles/2026-12-10/"
                             "le-pen-s-party-won-t-support-friday-no-confidence-votes-tanguy")
    assert first["authors"] == [{"name": "Phil Serafino", "roles": ["by", "reporter"]}]
    assert first["section"] == {"name": "Markets", "link": "https://www.bloomberg.com/markets"}
    assert first["image"]["credit"] == "Alessia Pierdomenico/Bloomberg" and first["image"]["width"] == 2000
    assert first["published_at"] == "2026-12-10T06:52:16Z" and first["summary"] is None
    assert sum(1 for r in rows if r["summary"]) == 4            # the site sends a summary for a few rows only
    assert parsers.parse_story_rows([]) == [] and parsers.parse_story_rows(load("latest_past_end.json")) == []


def test_section_rows_take_caption_from_the_top_picture_and_drop_tracking():
    rows, known = parsers.parse_section_stories(load("section_stories_technology.json"))
    assert known is True and len(rows) == 10
    assert all("srnd=" not in r["link"] for r in rows)
    assert rows[0]["section"] == {"name": "AI", "link": "https://www.bloomberg.com/technology-ai"}
    assert any(r["image"] and r["image"]["caption"] for r in rows)
    six, known = parsers.parse_section_stories(load("section_stories_politics.json"))     # a section of 6 a page
    assert known is True and len(six) == 6
    assert parsers.parse_section_stories(load("section_stories_past_end.json")) == ([], True)
    assert parsers.parse_section_stories(load("section_stories_unknown_page.json")) == ([], False)


def test_stories_by_id():
    ids = ["ZZZZZZZZZZZZ00", "TPS720KJH6V800"]
    parsed = parsers.parse_stories_by_id(load("stories_by_id_with_unknown.json"), ids)
    assert parsed["not_found"] == ["ZZZZZZZZZZZZ00"] and [a["id"] for a in parsed["articles"]] == ["TPS720KJH6V800"]
    row = parsed["articles"][0]
    assert row["video"] == {"id": "e35eba28-5128-4a0e-9c61-47d643513cd3",
                            "title": "Nvidia Files Delayed 10-Q Report Before Final SEC Deadline",
                            "duration_seconds": 176, "thumbnail": row["video"]["thumbnail"]}
    assert row["updated_at"] == "2026-12-10T03:21:03Z"
    assert parsers.parse_stories_by_id([], ids) == {"articles": [], "not_found": ids}


def test_security_news():
    rows = parsers.parse_security_news(load("security_news_company.json"))
    keys_snake_case(rows)
    assert len(rows) == 20
    assert rows[0] == {
        "id": "TPOZVJKJH6VA00", "headline": "Apple Pushes to Launch Robotic Version of HomeView Speaker in 2027",
        "seo_headline": "Apple Eyes 2027 Launch for AI-Powered HomeView With a Robotic Arm, Larger Screen",
        "link": rows[0]["link"], "type": "article", "category": "Technology", "image": rows[0]["image"],
        "video_duration_seconds": None, "published_at": "2026-12-08T20:12:46Z", "updated_at": "2026-12-08T20:12:46Z"}
    assert 3383 in {r["video_duration_seconds"] for r in rows}  # '56:23'
    assert parsers.parse_security_news(load("security_news_unknown.json")) == []


# ---- lookup --------------------------------------------------------------------------

def test_lookup():
    parsed = parsers.parse_lookup(load("lookup_nvidia.json"))
    keys_snake_case(parsed)
    public = next(r for r in parsed["results"] if r["ticker"] == "NVDA:US")
    assert public == {"type": "company", "name": "NVIDIA Corp", "ticker": "NVDA:US", "id": None,
                      "link": "https://www.bloomberg.com/quote/NVDA:US", "is_private": False,
                      "parent_ticker": "NVDA:US", "image": None, "score": 34.835384}
    groups = {(g["type"], g["is_private"]): g["total_count"] for g in parsed["groups"]}
    assert groups[("company", False)] == 37 and groups[("company", True)] == 601 and groups[("fund", None)] == 163
    assert ("commodity", None) not in groups                    # a group without matches is left out
    euro = parsers.parse_lookup(load("lookup_euro.json"))
    kinds = {r["type"] for r in euro["results"]}
    assert kinds == {"index", "fund", "company", "person", "currency", "video_series"}
    person = next(r for r in euro["results"] if r["type"] == "person")
    assert person["ticker"] is None and person["id"] == "2530553" and "/profiles/people/" in person["link"]
    series = next(r for r in euro["results"] if r["type"] == "video_series")
    assert series["image"].startswith("https://") and series["id"] == "mmvh-app-btv-series-daybreak-europe"
    assert parsers.parse_lookup(load("lookup_no_result.json")) == {"groups": [], "results": []}


# ---- securities ----------------------------------------------------------------------

def test_quote_company():
    quote = parsers.parse_quote(load("quote_company.json"))
    keys_snake_case(quote)
    assert quote["ticker"] == "AAPL:US" and quote["name"] == "Apple Inc" and quote["type"] == "company"
    assert quote["subtype"] == "public" and quote["exchange"] == "NASDAQ GS" and quote["currency"] == "USD"
    assert quote["link"] == "https://www.bloomberg.com/quote/AAPL:US" and quote["unit"] is None
    assert quote["price"] == {"last": 352.27, "change": -1.78, "change_percent": -0.5027538, "open": 353.56,
                              "previous_close": 354.05, "day_low": 348.14, "day_high": 353.85, "year_low": 243.42,
                              "year_high": 360.83, "volume": 31715296, "average_volume_30_days": 46284462.67}
    assert quote["fundamentals"]["market_cap"] == 5119000000000          # "5.119T"
    assert quote["fundamentals"]["shares_outstanding"] == 14532000000   # "14.532B"
    assert quote["fundamentals"]["dividend_yield_percent"] == 0.31 and quote["fundamentals"]["price_to_earnings"] == 39.27
    assert quote["returns"]["one_year_percent"] == 26.8 and quote["returns"]["year_to_date_percent"] is None
    assert quote["market"]["is_open"] is False and quote["market"]["delay"] == "15 Minutes"
    assert quote["market"]["last_update"] == "2026-12-10T01:00:10Z" and quote["market"]["trading_date"] == "2026-12-10"
    assert quote["extended_hours"]["post_market_price"] == 348.9
    assert quote["founded_date"] == "1977-01-03" and quote["employee_count"] == 150000 and quote["is_private"] is False
    assert quote["website"] == "https://www.apple.com" and quote["phone"] == "1-408-996-1010"
    assert quote["address"] == "One Apple Park Way\nMS 927-4GC\nCupertino, CA 95014\nUnited States"
    assert quote["fund"] is None and quote["related_tickers"]["ultimate_parent"] == "AAPL:US"
    # the contact block ends with the phone: website contacts are placed after it
    keys = list(quote)
    assert keys.index("address") < keys.index("website") < keys.index("phone")


def test_quote_funds():
    etf = parsers.parse_quote(load("quote_etf.json"))
    assert etf["type"] == "fund" and etf["subtype"] == "etp" and etf["website"] == "https://www.spdrs.com"
    fund = etf["fund"]
    assert fund["type"] == "ETF" and fund["manager"] == "John A Tucker" and fund["inception_date"] == "1993-01-22"
    assert fund["net_asset_value"] == 724.6438 and fund["net_asset_value_date"] == "2026-12-09"
    assert fund["fees"]["expense_ratio_percent"] == 0.09 and fund["fees"]["front_load_percent"] == 0
    assert len(fund["top_holdings"]) == 10
    top = fund["top_holdings"][0]
    assert top["ticker"] == "AAPL:US" and top["link"] == "https://www.bloomberg.com/quote/AAPL:US"
    assert isinstance(top["value"], int) and isinstance(top["position"], int) and 0 < top["percent_of_fund"] < 100
    assert etf["returns"]["three_month_percent"] == -4.7                 # written with a dash for the minus
    mutual = parsers.parse_quote(load("quote_mutual_fund.json"))
    assert mutual["subtype"] == "openend" and mutual["fund"]["share_class"] == "Admiral"
    assert mutual["fund"]["type"] == "Open-End Fund" and mutual["price"]["open"] is None


@pytest.mark.parametrize("name, kind, ticker", [
    ("quote_index.json", "index", "SPX:IND"),
    ("quote_currency.json", "currency", "EURUSD:CUR"),
    ("quote_commodity.json", "commodity", "GC1:COM"),
    ("quote_bond.json", "bond", "GT10:GOV"),
])
def test_quote_other_kinds(name, kind, ticker):
    quote = parsers.parse_quote(load(name))
    keys_snake_case(quote)
    assert quote["ticker"] == ticker and quote["type"] == kind and quote["price"]["last"] > 0
    assert quote["fund"] is None and quote["website"] is None and quote["phone"] is None
    assert quote["market"]["last_update"].endswith("Z")


def test_quote_details_of_kinds():
    index = parsers.parse_quote(load("quote_index.json"))
    assert index["index_source"] == "Standard & Poor's" and index["description"].startswith("The S&P 500")
    assert index["fundamentals"]["price_to_earnings"] == 22.81
    gold = parsers.parse_quote(load("quote_commodity.json"))
    assert gold["currency"] == "USD" and gold["unit"] == "USD/t oz."
    assert gold["price"]["day_high"] == 3867.1 and gold["price"]["day_low"] == 3776.7         # no float noise
    private = parsers.parse_quote(load("quote_private_company.json"))                # a sparse record
    assert private["is_private"] is True and private["subtype"] == "private" and private["price"]["last"] is None
    assert private["website"] == "https://www.nordiamanagement.fi" and private["currency"] == "EUR"
    assert private["market"]["status"] == "PRIV" and private["founded_date"] == "1991-10-30"
    assert parsers.parse_quote({})["ticker"] is None and parsers.parse_quote({})["price"]["last"] is None


def test_history():
    data = load("quote_company.json")
    day = parsers.parse_history(data, "priceMovements1Day")
    assert day[0] == {"time": "2026-12-09T14:30:00Z", "price": 352.09} and len(day) == 195
    year = parsers.parse_history(data, "priceMovements1Year")
    assert year[0] == {"time": "2025-12-10", "price": 278.78} and year[-1]["time"] == "2026-12-09"
    assert [p["time"] for p in year] == sorted(p["time"] for p in year)
    assert parsers.parse_history(load("quote_private_company.json"), "priceMovements1Year") == []
    assert parsers.parse_history({}, "priceMovements5Years") == []


def test_prices():
    asked = ["0860434D:FH", "ZZZZZZ:US", "VFIAX:US", "SPY:US"]
    parsed = parsers.parse_prices(load("prices_private_and_unknown.json"), asked)
    keys_snake_case(parsed)
    assert parsed["not_found"] == ["ZZZZZZ:US"]
    assert [q["ticker"] for q in parsed["quotes"]] == ["0860434D:FH", "VFIAX:US", "SPY:US"]     # the order asked
    spy = parsed["quotes"][2]
    assert spy == {"ticker": "SPY:US", "name": "State Street SPDR S&P 500 ETF", "short_name": "SS S&P 500 ET-US",
                   "link": "https://www.bloomberg.com/quote/SPY:US", "type": "fund", "subtype": "etp",
                   "exchange": "NYSE Arca", "currency": "USD", "price": 724.75, "change": 0.39,
                   "change_percent": 0.05384063, "open": 722.22, "previous_close": 724.36, "day_low": 714.55,
                   "day_high": 727.64, "market_status": "ACTV"}
    assert parsed["quotes"][0]["price"] is None and parsed["quotes"][0]["market_status"] == "PRIV"
    mixed = parsers.parse_prices(load("prices_mixed.json"), ["AAPL:US", "EURUSD:CUR"])
    assert [q["type"] for q in mixed["quotes"]] == ["company", "currency"]
    assert parsers.parse_prices([], ["AAPL:US"]) == {"quotes": [], "not_found": ["AAPL:US"]}


def test_bars():
    bars = parsers.parse_bars(load("bars_company.json"))
    keys_snake_case(bars)
    assert len(bars["quarterly"]) == 4 and len(bars["annual"]) == 4
    assert bars["quarterly"][0] == {
        "period_end": "2025-12-27", "revenue": 143756, "net_income": 42097, "profit_margin_percent": 29.2836,
        "total_assets": 379297, "total_liabilities": 291107, "debt_to_assets_percent": 23.8623,
        "operating_cash_flow": 53925, "investing_cash_flow": -4886, "financing_cash_flow": -39656}
    ends = [row["period_end"] for row in bars["annual"]]
    assert ends == sorted(ends)
    assert parsers.parse_bars(load("bars_none.json")) == {"quarterly": [], "annual": []}
    assert parsers.parse_bars({}) == {"quarterly": [], "annual": []}


def test_quote_page_record():
    record = parsers.quote_page_record(raw("quote_page_slash_ticker.html"))
    quote = parsers.parse_quote(record["quote"])
    assert quote["ticker"] == "BRK/A:US" and quote["link"] == "https://www.bloomberg.com/quote/BRK/A:US"
    assert quote["price"]["last"] == 858317 and quote["website"] == "https://www.berkshirehathaway.com"
    assert len(parsers.parse_bars(record["bars"])["quarterly"]) == 4
    assert parsers.quote_page_record(raw("quote_page_not_found.html")) is None
    assert parsers.quote_page_record("") is None


# ---- markets -------------------------------------------------------------------------

def test_market_overview():
    tables = parsers.parse_market(load("market_stocks_overview.json"))
    keys_snake_case(tables)
    assert [t["key"] for t in tables] == ["americas", "emea", "apac"]
    americas = tables[0]
    assert americas["title"] == "Americas" and americas["rows_count"] == 5
    assert americas["link"] == "https://www.bloomberg.com/markets/stocks/world-indexes/americas"
    assert americas["columns"] == ["Name", "Value", "Change", "% Change", "1 Month", "1 Year", "Time (EST)"]
    dow = americas["rows"][0]
    assert dow["ticker"] == "INDU:IND" and dow["name"] == "DJIA" and dow["full_name"] == "DOW JONES INDUS. AVG"
    assert dow["price"] == 50735.17 and dow["change"] == -3.63 and dow["volume"] == 139677989
    assert dow["last_update"] == "2026-12-09T21:52:59Z" and dow["currency"] == "USD"
    assert all(list(row) == list(dow) for row in americas["rows"])       # one table, one set of keys


def test_market_tables_of_other_shapes():
    cross = parsers.parse_market(load("market_currencies_cross_rates.json"))[0]
    assert cross["rows"][0]["currency"] == "USD" and {"currency": "EUR", "rate": 1.0875} in cross["rows"][0]["rates"]
    assert all(r["currency"] != "USD" for r in cross["rows"][0]["rates"])          # the '-' of the diagonal
    fixings = parsers.parse_market(load("market_currencies_fx_fixings.json"))[0]
    assert fixings["rows_count"] == 78 and fixings["rows"][0]["rate"] == 0.0722
    assert fixings["rows"][0]["ticker"] == "MXNCAD:CUR" and fixings["rows"][0]["name"] == "MXN-CAD"
    bonds = parsers.parse_market(load("market_rates_bonds_us.json"))
    bill = bonds[0]["rows"][0]
    assert bill["ticker"] == "GB3:GOV" and bill["coupon"] == 0 and bill["yield"] == 4.3445310176
    assert bill["country_code"] == "US" and bill["country"] == "United States"
    rates = parsers.parse_market(load("market_consumer_interest_rates.json"))[0]
    assert rates["note"] == "*Rates may include points" and rates["rows"][0]["source_link"].startswith("http://www.bankrate.com/")
    gold = parsers.parse_market(load("market_commodities_metals.json"))[0]["rows"][0]
    assert gold["unit"] == "USD/t oz." and gold["currency"] == "USD" and gold["contract_date"] == "2027-02-01"
    asia = parsers.parse_market(load("market_stocks_asia_pacific.json"))
    assert len(asia) == 19 and asia[0]["title"] == "Japan" and asia[0]["rows"][0]["country_code"] == "JP"
    futures = parsers.parse_market(load("market_stocks_futures.json"))[0]["rows"][0]
    assert futures["contract_month"] == "2026-12"
    assert parsers.parse_market([]) == [] and parsers.parse_market(None) == []


# ---- pages ---------------------------------------------------------------------------

def test_section_page():
    record = parsers.parse_section_page(raw("section_page_economics.html"))
    assert record["page_id"] == "phx-economics-v2" and record["page_size"] == 10 and record["has_story_list"] is True
    assert record["name"] == "Economics" and record["description"].startswith("Get the latest US & global economy news")
    assert record["links"][0] == {"name": "Indicators", "link": "https://www.bloomberg.com/economics/indicators"}
    featured = record["featured"]
    assert len(featured) == 23 and featured[0]["id"] == "TPQ4ALKJH6VL00" and featured[0]["group"] is None
    assert [f["id"] for f in featured if f["group"] == "Tariff Tracker"] == ["STGJ95DWLU6800", "PHQFIW6JIJUV01"]
    assert {f["type"] for f in featured} == {"article", "interactive", "newsletter", "audio", "video"}
    assert list(featured[0])[:4] == ["group", "label", "id", "headline"] and "section" not in featured[0]
    assert featured[0]["is_premium"] is False                   # from the row's raw record
    assert "India Edition" in {f["label"] for f in featured}
    assert parsers.parse_section_page(raw("story_page_article.html")) is None       # a page that is no section
    assert parsers.parse_section_page(raw("author_page_not_found.html")) is None
    assert parsers.parse_section_page("") is None


def test_author_page():
    author = parsers.parse_author_page(raw("author_page.html"))
    keys_snake_case(author)
    assert author["id"] == "24178916" and author["name"] == "Nicola M White"
    assert author["link"] == "https://www.bloomberg.com/authors/AXDw5O79HNg/nicola-m-white"
    assert author["image"].endswith("80x80.jpg") and author["bio"] is None and author["title"] is None
    assert author["articles_count"] == 20 == len(author["articles"])
    row = author["articles"][0]
    assert row["id"] == "TPS720KJH6V800" and "srnd=" not in row["link"] and row["section"]["name"] == "Technology"
    assert "authors" not in row and "is_premium" not in row     # an author page's rows carry neither
    assert parsers.parse_author_page(raw("author_page_not_found.html")) is None
    assert parsers.parse_author_page("") is None


def test_company_page_public():
    company = parsers.parse_company_page(raw("company_page_public.html"))
    keys_snake_case(company)
    assert company["ticker"] == "AAPL:US" and company["name"] == "Apple Inc" and company["is_private"] is False
    assert company["link"] == "https://www.bloomberg.com/profile/company/AAPL:US"
    assert company["quote_link"] == "https://www.bloomberg.com/quote/AAPL:US"
    assert company["sector"] == "Technology" and company["industry"] == "Tech Hardware & Semiconductors"
    assert company["sub_industry"] == "Technology Hardware" and company["founded_date"] == "1977-01-03"
    assert company["website"] == "https://www.apple.com" and company["employee_count"] == 150000
    assert len(company["executives"]) == 17 and len(company["board_members"]) == 6
    assert company["executives"][1] == {
        "id": "22135753", "name": "John Ternus", "title": "Chief Executive Officer", "company": "Apple Inc",
        "tenure": "9/2026-Present", "link": "https://www.bloomberg.com/profile/person/22135753",
        "image": company["executives"][1]["image"]}
    keys = list(company)
    assert keys.index("address") < keys.index("website") < keys.index("phone") < keys.index("executives")


def test_company_page_private_and_missing():
    private = parsers.parse_company_page(raw("company_page_private.html"))    # the older page: URL-encoded data
    assert private["ticker"] == "0860434D:FH" and private["is_private"] is True and private["exchange"] is None
    assert private["industry"] == "Financial Services" and private["website"] == "https://www.nordiamanagement.fi"
    assert private["executives"] == [] and private["board_members"] == []
    assert parsers.parse_company_page(raw("company_page_not_found.html")) is None
    assert parsers.parse_company_page("") is None


def test_company_of_quote():
    company = parsers.company_of_quote(load("quote_company.json"))
    page = parsers.parse_company_page(raw("company_page_public.html"))
    assert list(company) == list(page)
    for key in ("ticker", "name", "description", "sector", "website", "phone", "address", "founded_date"):
        assert company[key] == page[key]
    assert company["industry"] is None and company["executives"] is None and company["board_members"] is None
    assert parsers.company_of_quote(load("quote_index.json")) is None
