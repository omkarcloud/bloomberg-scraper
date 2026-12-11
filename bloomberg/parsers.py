"""Raw JSON / HTML of www.bloomberg.com -> clean dicts for every
/bloomberg/* endpoint. Pure functions, no I/O.

The fixtures in fixtures/ are the site's own answers, captured 2026-12-10,
with the stories' text past what a signed-out visitor sees cut to placeholders.

Three families of answer:

  stories     one story in full (the article call) and four shapes of story
              row: the search's, the story lists' (latest, a section, an
              author, the many-id call), the popular list's and a security's
              news.
  securities  the quote call (97 fields, whatever the kind of security: a
              company, an index, a currency, a commodity, a bond, a fund),
              the price row, the financial bars and the markets tables.
  pages       the data a page carries: a section's page id, an author, a
              company profile (a public company's page is a Next.js page, a
              private company's an older page whose data is URL-encoded).

A story's body is a tree of blocks (paragraph, heading, list, blockquote,
table, media, ad, ...). The site's own story page prints the first
PREVIEW_PARAGRAPHS paragraphs to a visitor who is not signed in and keeps the
rest behind its paywall, so parse_story() returns that same opening unless it
is told to return the whole body (config.BLOOMBERG_FULL_ARTICLE_BODY).

The site writes most market numbers as display text ("31,715,296.00",
"5.119T", "0.31%", "–7.38%"): every such value comes back as a number.
"""
import json
import re
from datetime import datetime, timezone
from urllib.parse import unquote

from bloomberg.refs import SITE, author_link, quote_link
from scraper_utils import pages
from scraper_utils.dates import iso_date, iso_datetime
from scraper_utils.links import website_of
from scraper_utils.text import clean, multiline, plain
from scraper_utils.values import as_dict, as_list, bool_or_none, g, number, to_int_round
from scraper_utils.values import scaled_number_financial as scaled

PREVIEW_PARAGRAPHS = 2      # what the story page prints before its paywall (five kinds of story, 2026-12-10)

# Kinds whose page prints the whole text (a video's description, a podcast's notes).
_OPEN_KINDS = {"video", "audio"}
_KINDS = {"newsletter_campaign": "newsletter", "explainers": "explainer"}


# ---- small helpers ---------------------------------------------------------------------

def _kind(value):
    """The site's story type as one lower-case word."""
    text = (clean(value) or "").lower()
    return _KINDS.get(text, text) or None


def _link(value):
    """An absolute bloomberg.com link without the site's own tracking query."""
    text = clean(value)
    if not text:
        return None
    if text.startswith("/"):
        text = SITE + text
    return re.sub(r"[?&]srnd=[^&#]*", "", text)


def _seconds(milliseconds):
    value = number(milliseconds)
    return to_int_round(value / 1000) if value else None


def _clock_seconds(value):
    """'56:23' / '1:02:03' -> seconds."""
    parts = (clean(value) or "").split(":")
    if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        return None
    total = 0
    for part in parts:
        total = total * 60 + int(part)
    return total


def _date_ms(value):
    """Epoch milliseconds -> 'YYYY-MM-DD' (UTC)."""
    value = number(value)
    if not value:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None


def _num(value):
    """A number the site sends as one, without the float noise some carry
    (3776.7000000000003 -> 3776.7)."""
    value = number(value)
    return number(round(value, 10)) if isinstance(value, float) else value


def _percent(value):
    return scaled(value)


def _title(value):
    """A table title: the site sends a text or {id, defaultMessage}."""
    if isinstance(value, dict):
        value = value.get("defaultMessage")
    return clean(value)


def _html_text(value):
    """A caption or credit the site wraps in tags -> plain text."""
    return plain(value) if isinstance(value, str) else None


def _picture(raw):
    """A story's picture, from either of the two shapes the site uses."""
    raw = as_dict(raw)
    link = clean(raw.get("baseUrl") or raw.get("url"))
    if not link:
        return None
    return {
        "link": link,
        "alt": clean(raw.get("alt")),
        "caption": _html_text(raw.get("caption")),
        "credit": _html_text(raw.get("credit")),
        "width": number(raw.get("origWidth") or raw.get("width")),
        "height": number(raw.get("origHeight") or raw.get("height")),
    }


# ---- story body ------------------------------------------------------------------------

_SKIPPED_BLOCKS = {"ad", "inline-newsletter", "inline-recirc", "media", "footnotes", "br"}


def _inline_text(node):
    """The text of a block's inline content (text, links, entities)."""
    if isinstance(node, list):
        return "".join(_inline_text(child) for child in node)
    if not isinstance(node, dict):
        return ""
    if node.get("type") == "text":
        return str(node.get("value") or "")
    if node.get("type") == "br":
        return "\n"
    return _inline_text(node.get("content"))


def _block_texts(node):
    """[(kind, text)] for a block and the blocks inside it, in reading order."""
    if not isinstance(node, dict):
        return []
    kind = node.get("type")
    content = as_list(node.get("content"))
    if kind in _SKIPPED_BLOCKS:
        return []
    if kind in ("paragraph", "heading"):
        text = multiline(_inline_text(content))
        return [(kind, text)] if text else []
    if kind == "list":
        items = [multiline(_inline_text(item)) for item in content]
        text = "\n".join(f"- {item}" for item in items if item)
        return [("list", text)] if text else []
    if kind == "tabularData":
        rows = []
        for row in content:
            cells = [clean(_inline_text(cell)) or "" for cell in as_list(as_dict(row).get("content"))]
            if any(cells):
                rows.append(" | ".join(cells))
        return [("table", "\n".join(rows))] if rows else []
    out = []                # document, div, blockquote and anything new: read what is inside
    for child in content:
        out += _block_texts(child)
    if kind == "blockquote":
        text = "\n".join(text for _, text in out)
        return [("quote", text)] if text else []
    return out


def parse_body(body, whole):
    """A story's body tree -> (text, is_truncated). `whole` returns every
    block; otherwise the first PREVIEW_PARAGRAPHS top-level paragraphs, which
    is what the story page prints before its paywall."""
    blocks = as_list(as_dict(body).get("content"))
    if whole:
        texts = [text for block in blocks for _, text in _block_texts(block)]
        return ("\n\n".join(texts) or None), False
    shown, rest = [], False
    for block in blocks:
        texts = _block_texts(block)
        if not texts:
            continue
        if len(shown) < PREVIEW_PARAGRAPHS and as_dict(block).get("type") == "paragraph":
            shown.append(texts[0][1])
        else:
            rest = True
    return ("\n\n".join(shown) or None), rest


def parse_footnotes(document):
    """A story's footnotes document -> text, one note a paragraph. The
    document holds one `footnotes` block (the kind a body skips) with the
    notes inside it, so they are read from inside that block."""
    notes = []
    for block in as_list(as_dict(document).get("content")):
        block = as_dict(block)
        for note in (as_list(block.get("content")) if block.get("type") == "footnotes" else [block]):
            texts = [text for _, text in _block_texts(note)] or [multiline(_inline_text(note))]
            notes += [text for text in texts if text]
    return "\n\n".join(notes) or None


# ---- one story -------------------------------------------------------------------------

def _story_author(raw, unshown):
    raw = as_dict(raw)
    author = {
        "id": clean(raw.get("id")),
        "name": clean(raw.get("name")),
        "link": author_link(clean(raw.get("slug") or raw.get("profileUrl"))),
        "bio": _html_text(raw.get("bio")),
        "location": clean(g(raw, "attributionPreferences", "locationPreference", default=None)),
        "image": clean(g(raw, "thumbnail", "url", default=None)) if raw.get("photoDisplayed") is not False else None,
        "roles": [role for role in (clean(r) for r in as_list(raw.get("roles"))) if role],
        "is_editorial_board": bool_or_none(raw.get("editorialBoard")),
    }
    if unshown:
        author["twitter"] = clean(raw.get("twitter"))
    return author


def _story_video(raw):
    raw = as_dict(raw)
    if not raw.get("id") and not raw.get("bmmrId"):
        return None
    return {
        "id": clean(raw.get("id") or raw.get("bmmrId")),
        "title": clean(raw.get("title")),
        "caption": _html_text(raw.get("caption")),
        "link": _link(raw.get("url")),
        "stream_link": clean(g(raw, "streams", 0, "url", default=None)),
        "duration_seconds": _seconds(raw.get("duration")),
        "thumbnail": clean(g(raw, "thumbnail", "url", default=None)),
    }


def _story_audio(raw):
    raw = as_dict(raw)
    return {
        "id": clean(raw.get("id")),
        "title": clean(raw.get("title")),
        "description": multiline(raw.get("description")),
        "audio_link": clean(raw.get("url")),
        "duration_seconds": _seconds(raw.get("duration")),
        "image": clean(g(raw, "image", "url", default=None)),
    }


def _story_lede(raw):
    """The picture or video at the top of a story."""
    raw = as_dict(raw)
    kind = (clean(raw.get("type")) or "").lower()
    if kind == "video":
        video = _story_video(raw)
        return {"type": "video", **video} if video else None
    picture = _picture(raw)
    return {"type": "image", **picture} if picture else None


def _story_collection(raw):
    record = as_dict(as_dict(raw).get("record"))
    if not record.get("title"):
        return None
    links = []
    for nav in as_list(record.get("navLinks")):
        link = _link(g(nav, "story", "url", default=None) or as_dict(nav).get("customUrl"))
        if link:
            links.append({"id": clean(g(nav, "story", "id", default=None)), "title": clean(as_dict(nav).get("title")),
                          "link": link})
    return {"title": clean(record.get("title")), "slug": clean(record.get("slug")), "links": links}


def is_open_story(raw):
    """True for a story whose page prints its whole text: one the site does
    not meter, a video (its description) or a podcast episode (its notes)."""
    raw = as_dict(raw)
    if _kind(raw.get("type")) in _OPEN_KINDS:
        return True
    return g(raw, "contentAccess", "isMetered", default=True) is False and not raw.get("premium")


def parse_story(raw, full_body=False, unshown=False):
    """One story (the article call) -> the clean record.

    `full_body` returns the whole text, the footnotes and the read-aloud
    recording; without it `body` is the opening the story page prints before
    its paywall and `is_body_truncated` says whether more follows.
    `unshown` adds what the data carries and no page prints: the AI summary,
    the news codes and the authors' Twitter handles."""
    raw = as_dict(raw)
    link = _link(raw.get("url") or raw.get("seoCanonical"))
    whole = full_body or is_open_story(raw)
    body, truncated = parse_body(raw.get("body"), whole)
    tags = []
    for tag in as_list(raw.get("contentTags")):
        tag = as_dict(tag)
        if tag.get("name"):
            tags.append({"id": clean(tag.get("id")), "name": clean(tag.get("name")), "type": clean(tag.get("type")),
                         "relevance_score": number(tag.get("derivedScore"))})
    tickers = []
    for ticker in as_list(raw.get("terminalTickers")) + as_list(raw.get("blensSecurities")):
        ticker = clean(ticker)
        if ticker and ticker not in tickers:
            tickers.append(ticker)
    story = {
        "id": clean(raw.get("id")),
        "headline": clean(raw.get("headline")),
        "link": link,
        "type": _kind(raw.get("type")),
        "summary": _html_text(raw.get("summary")),
        "abstract": [line for line in (clean(a) for a in as_list(raw.get("abstract"))) if line],
        "byline": clean(raw.get("byline")),
        "authors": [_story_author(a, unshown) for a in as_list(raw.get("authors"))],
        "contributors": [name for name in (clean(as_dict(a).get("name")) for a in as_list(raw.get("assistance"))) if name],
        "section": clean(raw.get("brand")),
        "secondary_sections": [s for s in (clean(b) for b in as_list(raw.get("secondaryBrands"))) if s],
        "label": clean(raw.get("label")),
        "franchise": clean(raw.get("franchise")),
        "language": clean(raw.get("language")),
        "published_at": iso_datetime(raw.get("publishedAt")),
        "updated_at": iso_datetime(raw.get("updatedAt")),
        "update_note": clean(raw.get("trashline")),
        "disclaimer": clean(raw.get("disclaimer")),
        "is_premium": bool_or_none(raw.get("premium")),
        "is_metered": bool_or_none(g(raw, "contentAccess", "isMetered", default=None)),
        "has_registration_wall": bool_or_none(g(raw, "contentAccess", "registrationWall", default=None)),
        "is_opinion": "/opinion/" in (link or ""),
        "is_corrected": bool_or_none(raw.get("corrected")),
        "is_archived": bool_or_none(raw.get("archived")),
        "body": body,
        "is_body_truncated": truncated,
        "image": clean(raw.get("ledeImageUrl")) or clean(raw.get("socialImageUrl")),
        "lede": _story_lede(raw.get("lede")),
        "images": [p for p in ({"id": clean(as_dict(i).get("id")), **(_picture(i) or {})}
                               for i in as_dict(raw.get("imageAttachments")).values()) if p.get("link")],
        "videos": [v for v in (_story_video(v) for v in as_dict(raw.get("videoAttachments")).values()) if v],
        "audios": [_story_audio(a) for a in as_list(raw.get("audios")) if as_dict(a).get("id")],
        "tags": tags,
        "most_relevant_tags": [t for t in (clean(t) for t in as_list(raw.get("mostRelevantTags"))) if t],
        "keywords": [k for k in (clean(as_dict(t).get("name")) for t in as_list(raw.get("tags"))) if k],
        "tickers": tickers,
        "collection": _story_collection(raw.get("collections")),
    }
    if full_body:
        story["footnotes"] = parse_footnotes(raw.get("footnotes"))
        story["read_aloud"] = ({"audio_link": clean(raw.get("readingUrl")),
                                "duration_seconds": _seconds(raw.get("readingDuration"))}
                               if raw.get("readingUrl") else None)
    if unshown:
        story["ai_summary"] = [line for line in (clean(t) for t in as_list(g(raw, "aiSummary", "text", default=None))) if line]
        story["ai_summary_at"] = iso_datetime(g(raw, "aiSummary", "appliedAt", default=None))
        story["news_codes"] = [c for c in (clean(c) for c in as_list(raw.get("nicodes"))) if c]
    return story


def story_of_page(html):
    """The story a story page carries (its Next.js data) -> the raw story,
    the same shape the article call answers. None when the page has none
    (a graphics page, a live blog, the site's error page)."""
    data = pages.next_data(html)
    story = g(data, "props", "pageProps", "story", default=None)
    return story if isinstance(story, dict) and story.get("id") else None


# ---- story rows ------------------------------------------------------------------------

def parse_story_row(raw):
    """A row of the site's story lists (latest, a section, an author, the
    many-id call) -> the clean row."""
    raw = as_dict(raw)
    lede = as_dict(raw.get("lede"))
    video = None
    if (clean(lede.get("type")) or "").lower() == "video" and lede.get("bmmrId"):
        video = {"id": clean(lede.get("bmmrId")), "title": clean(lede.get("title")),
                 "duration_seconds": _seconds(lede.get("duration")),
                 "thumbnail": clean(g(lede, "thumbnail", "baseUrl", default=None))}
    eyebrow = as_dict(raw.get("eyebrow"))
    image = _picture(raw.get("image")) or _picture(g(raw, "media", "defaultImage", default=None))
    if image and lede.get("baseUrl") and not video:      # a picture at the top of the story: its caption and credit
        top = _picture(lede) or {}
        image["caption"] = image["caption"] or top.get("caption")
        image["credit"] = image["credit"] or top.get("credit")
    return {
        "id": clean(raw.get("id")),
        "headline": clean(raw.get("headline")),
        "link": _link(raw.get("url")),
        "type": _kind(raw.get("type")),
        "summary": _html_text(raw.get("summary")),
        "byline": clean(raw.get("byline")),
        "authors": [{"name": clean(as_dict(c).get("name")),
                     "roles": [r for r in (clean(r) for r in as_list(as_dict(c).get("roles"))) if r]}
                    for c in as_list(raw.get("credits")) if as_dict(c).get("name")],
        "section": ({"name": clean(eyebrow.get("text")), "link": _link(eyebrow.get("url"))}
                    if eyebrow.get("text") else None),
        "brand": clean(raw.get("brand")),
        "image": image,
        "video": video,
        "published_at": iso_datetime(raw.get("publishedAt")),
        "updated_at": iso_datetime(raw.get("updatedAt")),
        "is_premium": bool_or_none(raw.get("premium") if "premium" in raw else g(raw, "raw", "premium", default=None)),
    }


def parse_story_rows(rows):
    return [row for row in (parse_story_row(r) for r in as_list(rows)) if row["id"]]


def parse_stories_by_id(payload, ids):
    """The many-id call -> {"articles": [...], "not_found": [...]}: the rows
    in the order asked, and the ids the site answered nothing for."""
    found = {}
    for entry in as_list(payload):
        value = as_dict(as_dict(entry).get("value"))
        if value.get("id"):
            found[value["id"]] = parse_story_row(value)
    return {"articles": [found[i] for i in ids if i in found], "not_found": [i for i in ids if i not in found]}


def parse_search_row(raw, read_aloud=False):
    """A search or popular-list row -> the clean row. `read_aloud` adds the
    read-aloud recording of the whole story (config.BLOOMBERG_FULL_ARTICLE_BODY)."""
    raw = as_dict(raw)
    link = _link(raw.get("url"))
    kind = _kind(raw.get("subtype")) or _kind(raw.get("type"))
    if kind in ("story", "embeddedstory"):
        kind = None
    row = {
        "id": clean(raw.get("resourceId")),
        "headline": clean(raw.get("headline")),
        "link": link,
        "type": kind,
        "summary": _html_text(raw.get("summary")),
        "byline": clean(raw.get("byline")),
        "section": clean(raw.get("eyebrow")),
        "series": clean(raw.get("seriesTitle")),
        "image": clean(raw.get("thumbnail")),
        "video": ({"id": clean(raw.get("bmmpId")), "stream_link": clean(raw.get("m3u8Url"))}
                  if raw.get("bmmpId") else None),
        "published_at": iso_datetime(raw.get("publishedAt")),
        "is_opinion": raw.get("isOpinion") if isinstance(raw.get("isOpinion"), bool) else "/opinion/" in (link or ""),
    }
    if read_aloud:
        reading = as_dict(g(raw, "readings", 0, default=None))
        row["read_aloud"] = ({"audio_link": clean(reading.get("url")), "voice": clean(reading.get("voice")),
                              "duration_seconds": _seconds(reading.get("duration_ms"))}
                             if reading.get("url") else None)
    return row


def parse_search(payload, read_aloud=False):
    """The search call -> {"total", "entities", "results"}."""
    payload = as_dict(payload)
    entities = []
    for entity in as_list(g(payload, "queryMetadata", "entities", default=None)):
        entity = as_dict(entity)
        if entity.get("name"):
            entities.append({"type": clean(entity.get("type")), "name": clean(entity.get("name")),
                             "ticker": clean(entity.get("value")) if entity.get("type") == "company" else None})
    rows = [parse_search_row(r, read_aloud) for r in as_list(payload.get("results"))]
    return {
        "total": number(payload.get("total")) or 0,
        "entities": entities,
        "results": [row for row in rows if row["id"] or row["link"]],
    }


_NOT_IN_POPULAR = ("section", "series", "video")       # the popular call sends none of the three


def parse_popular(payload, read_aloud=False):
    """The most-read list -> clean rows, most read first."""
    rows = [row for row in (parse_search_row(r, read_aloud) for r in as_list(payload)) if row["id"]]
    return [{k: v for k, v in row.items() if k not in _NOT_IN_POPULAR} for row in rows]


def parse_security_news(payload):
    """A security's news -> clean rows."""
    rows = []
    for raw in as_list(payload):
        raw = as_dict(raw)
        if not raw.get("id"):
            continue
        headline = as_dict(raw.get("headline"))
        rows.append({
            "id": clean(raw.get("id")),
            "headline": clean(headline.get("text")) or clean(headline.get("seo")),
            "seo_headline": clean(headline.get("seo")),
            "link": _link(raw.get("url")),
            "type": _kind(raw.get("type")),
            "category": clean(raw.get("primaryCategory")),
            "image": clean(g(raw, "thumbnail", "url", default=None)),
            "video_duration_seconds": _clock_seconds(raw.get("duration")),
            "published_at": iso_datetime(raw.get("publishedAt")),
            "updated_at": iso_datetime(raw.get("updatedAt")),
        })
    return rows


# ---- lookup ----------------------------------------------------------------------------

# the site's group -> (type, is_private)
_LOOKUP_GROUPS = {
    "Company_Public": ("company", False), "Company_Private": ("company", True), "Fund": ("fund", None),
    "Index": ("index", None), "Currency": ("currency", None), "Commodity": ("commodity", None),
    "Bond": ("bond", None), "Author": ("author", None), "Person": ("person", None),
    "VideoSeries": ("video_series", None),
}
_SECURITY_TYPES = {"company", "fund", "index", "currency", "commodity", "bond"}


def parse_lookup(payload):
    """The lookup call -> {"groups": [{type, is_private, total_count}],
    "results": [...]}: the best matches of every group in one list, best
    score first within its group, groups in the site's order."""
    groups, results = [], []
    for group in as_list(as_dict(payload).get("lookupResults")):
        group = as_dict(group)
        kind, private = _LOOKUP_GROUPS.get(group.get("group"), ((clean(group.get("group")) or "").lower() or None, None))
        rows = as_list(group.get("results"))
        total = number(group.get("total_results")) or 0
        if not total and not rows:
            continue
        groups.append({"type": kind, "is_private": private, "total_count": total, "returned_count": len(rows)})
        for raw in rows:
            raw = as_dict(raw)
            is_security = kind in _SECURITY_TYPES
            results.append({
                "type": kind,
                "name": clean(raw.get("name")),
                "ticker": clean(raw.get("resourceId")) if is_security else None,
                "id": None if is_security else clean(raw.get("resourceId")),
                "link": _link(raw.get("url")),
                "is_private": private,
                "parent_ticker": clean(raw.get("ultimateParentTickerSymbol")),
                "image": clean(raw.get("portraitImageUrl")) or clean(raw.get("landscapeImageUrl")),
                "score": number(raw.get("score")),
            })
    return {"groups": groups, "results": results}


# ---- securities ------------------------------------------------------------------------

def _security_kind(raw):
    """'company' / 'index' / 'currency' / 'commodity' / 'bond' / 'fund'."""
    return (clean(as_dict(raw).get("mediaSecurityType")) or "").lower() or None


def _currency(raw):
    """The currency a security is priced in ('USD/t oz.' is USD per troy ounce)."""
    text = clean(as_dict(raw).get("issuedCurrency")) or ""
    return text.split("/")[0].strip() or None


def _unit(raw):
    """What one price buys, for a commodity ('USD/t oz.'); None otherwise."""
    raw = as_dict(raw)
    text = clean(raw.get("commodityUnits")) or clean(raw.get("issuedCurrency"))
    return text if text and "/" in text else None


def parse_price_row(raw):
    """A row of the price call -> the clean row. The call also names
    `volume` and `lastPostSessionPrice` and fills neither (null in all 307
    rows of three answers, 2026-12-10): they are in quotes/details."""
    raw = as_dict(raw)
    ticker = clean(raw.get("id"))
    return {
        "ticker": ticker,
        "name": clean(raw.get("securityName")) or clean(raw.get("longName")) or clean(raw.get("name")),
        "short_name": clean(raw.get("shortName")) or clean(raw.get("name")),
        "link": quote_link(ticker),
        "type": _security_kind(raw),
        "subtype": (clean(raw.get("mediaSecuritySubtype")) or "").lower() or None,
        "exchange": clean(raw.get("primaryExchange")),
        "currency": _currency(raw),
        "price": scaled(raw.get("price")),
        "change": _num(raw.get("priceChange1Day")),
        "change_percent": _num(raw.get("percentChange1Day")),
        "open": scaled(raw.get("openPrice")),
        "previous_close": _num(raw.get("previousClosingPriceOneTradingDayAgo")) or scaled(raw.get("prevClose")),
        "day_low": _num(raw.get("lowPrice")),
        "day_high": _num(raw.get("highPrice")),
        "market_status": clean(raw.get("marketStatus")),
    }


def parse_prices(payload, tickers):
    """The price call -> {"quotes": [...], "not_found": [...]}, in the order asked."""
    found = {}
    for raw in as_list(payload):
        row = parse_price_row(raw)
        if row["ticker"]:
            found[row["ticker"].upper()] = row
    return {"quotes": [found[t] for t in tickers if t in found], "not_found": [t for t in tickers if t not in found]}


def _website(value):
    return website_of(clean(value)) if clean(value) else None


def _profile(raw):
    """The profile block a quote and a company page share."""
    raw = as_dict(raw)
    return {
        "description": clean(raw.get("companyDescription")) or clean(raw.get("indexDescription")),
        "sector": clean(raw.get("bicsSector")),
        "industry": clean(raw.get("bicsIndustry")),
        "sub_industry": clean(raw.get("bicsSubIndustry")),
        "founded_date": iso_date(raw.get("foundedYear")),
        "employee_count": _num(raw.get("numberOfEmployees")),
        "address": multiline(raw.get("companyAddress")),
        "website": _website(raw.get("companyWebsite")),
        "phone": clean(raw.get("companyPhone")),
    }


def _holding(raw):
    raw = as_dict(raw)
    ticker = clean(raw.get("security"))
    return {
        "ticker": ticker,
        "name": clean(raw.get("name")),
        "link": quote_link(ticker),
        "percent_of_fund": _percent(raw.get("percentOfFund")),
        "value": scaled(raw.get("value")),
        "position": scaled(raw.get("position")),
    }


def _fund(raw):
    """The fund block of a quote; None for a security that is no fund."""
    if _security_kind(raw) != "fund":
        return None
    return {
        "type": clean(raw.get("fundType")),
        "objective": clean(raw.get("fundObjective")),
        "asset_class_focus": clean(raw.get("fundAssetClassFocus")),
        "geographic_focus": clean(raw.get("fundGeographicFocus")),
        "manager": clean(raw.get("fundManager")),
        "share_class": clean(raw.get("shareClass")),
        "inception_date": iso_date(raw.get("inceptionDate")),
        "net_asset_value": scaled(raw.get("netAssetValue")),
        "net_asset_value_date": iso_date(raw.get("netAssetValueDate")),
        "total_assets_millions": scaled(raw.get("totalAssets")),
        "total_assets_currency": clean(raw.get("totalAssetsCurrency")),
        "total_assets_date": iso_date(raw.get("totalAssetsDate")),
        "premium_percent": _percent(raw.get("percentPremium")),
        "premium_52_week_average_percent": _percent(raw.get("percentPremium52WeekAverage")),
        "average_days_to_maturity": scaled(raw.get("averageDaysToMaturity")),
        "fees": {
            "expense_ratio_percent": _percent(raw.get("expenseRatio")),
            "management_percent": _percent(raw.get("currentManagementFee")),
            "marketing_percent": _percent(raw.get("fundMarketingFee")),
            "front_load_percent": _percent(raw.get("frontLoadFee")),
            "back_load_percent": _percent(raw.get("backLoadFee")),
            "redemption_percent": _percent(raw.get("redemptionFee")),
        },
        "top_holdings": [_holding(h) for h in as_list(raw.get("fundTopHoldings"))],
    }


def _space_ticker(value):
    """'AAPL US' (the terminal's form) -> 'AAPL:US'."""
    text = clean(value)
    if not text or " " not in text:
        return text
    head, _, tail = text.rpartition(" ")
    return f"{head}:{tail}"


def parse_quote(raw):
    """The quote call -> the clean record, whatever the kind of security.
    Blocks that do not apply to the kind are null (`fund` for a company) and
    values the site has none for are null inside their block."""
    raw = as_dict(raw)
    ticker = clean(raw.get("id"))
    profile = _profile(raw)
    return {
        "ticker": ticker,
        "name": clean(raw.get("securityName")) or clean(raw.get("longName")) or clean(raw.get("name")),
        "short_name": clean(raw.get("shortName")) or clean(raw.get("name")),
        "long_name": clean(raw.get("longName")),
        "link": quote_link(ticker),
        "type": _security_kind(raw),
        "subtype": (clean(raw.get("mediaSecuritySubtype")) or "").lower() or None,
        "exchange": clean(raw.get("primaryExchange")),
        "currency": _currency(raw),
        "unit": _unit(raw),
        "price": {
            "last": scaled(raw.get("price")),
            "change": _num(raw.get("priceChange1Day")),
            "change_percent": _num(raw.get("percentChange1Day")),
            "open": scaled(raw.get("openPrice")),
            "previous_close": scaled(raw.get("prevClose")),
            "day_low": _num(raw.get("lowPrice")),
            "day_high": _num(raw.get("highPrice")),
            "year_low": _num(raw.get("lowPrice52Week")),
            "year_high": _num(raw.get("highPrice52Week")),
            "volume": scaled(raw.get("volume")),
            "average_volume_30_days": scaled(raw.get("averageVolume30Day")),
        },
        "extended_hours": {
            "pre_market_price": _num(raw.get("lastPreSessionPrice")),
            "pre_market_change": _num(raw.get("netChange1DayPreSessionRegular")),
            "pre_market_change_percent": _num(raw.get("percentChange1DayPreRegular")),
            "post_market_price": _num(raw.get("lastPostSessionPrice")),
            "post_market_change": _num(raw.get("netChange1DayPostSessionRegular")),
            "post_market_change_percent": _num(raw.get("percentChange1DayPostRegular")),
        },
        "market": {
            "status": clean(raw.get("marketStatus")),
            "is_open": bool_or_none(raw.get("isOpen")),
            "is_after_hours": bool_or_none(raw.get("isAfterHours")),
            "is_delayed": bool_or_none(raw.get("isExchangeDelayed")),
            "delay": clean(raw.get("exchangeDelay")),
            "last_update": iso_datetime(raw.get("lastUpdate")),
            "trading_date": iso_date(raw.get("tradingDate")),
            "previous_trading_date": iso_date(raw.get("previousTradingDate")),
            "trading_day_close": iso_datetime(raw.get("tradingDayClose")),
        },
        "returns": {
            "year_to_date_percent": _percent(raw.get("totalReturnYtd")),
            "three_month_percent": _percent(raw.get("totalReturn3Month")),
            "one_year_percent": _percent(raw.get("totalReturn1Year")),
            "three_year_percent": _percent(raw.get("totalReturn3Year")),
            "five_year_percent": _percent(raw.get("totalReturn5Year")),
        },
        "fundamentals": {
            "market_cap": scaled(raw.get("marketCap")),
            "shares_outstanding": scaled(raw.get("sharesOutstanding")),
            "price_to_earnings": scaled(raw.get("priceEarningsRatio")),
            "price_to_earnings_growth_and_yield": scaled(raw.get("priceEarningsToGrowthAndDividendYieldRatio")),
            "price_to_book": scaled(raw.get("priceToBookRatio")),
            "price_to_sales": scaled(raw.get("priceToSalesRatio")),
            "earnings_per_share": scaled(raw.get("earningsPerShare")),
            "dividend_yield_percent": _percent(raw.get("dividend")),
            "indicated_gross_dividend_yield_percent": _percent(raw.get("indicatedGrossDividendYield")),
            "last_dividend": scaled(raw.get("lastDividendReported")),
        },
        "description": profile["description"],
        "sector": profile["sector"],
        "is_private": bool_or_none(raw.get("companyIsPrivate")),
        "founded_date": profile["founded_date"],
        "employee_count": profile["employee_count"],
        "index_source": clean(raw.get("indexSource")),
        "address": profile["address"],
        "website": profile["website"],
        "phone": profile["phone"],
        "fund": _fund(raw),
        "related_tickers": {
            "primary_security": clean(raw.get("primarySecurityTicker")),
            "issuer_equity": _space_ticker(raw.get("issuerEquityTicker")),
            "ultimate_parent": _space_ticker(raw.get("ultimateParentTicker")),
        },
    }


def parse_history(raw, series):
    """One price series of a quote -> [{"time", "price"}], oldest first.
    `time` is a UTC time for the one-day series and a date for the others."""
    points = []
    for point in as_list(as_dict(raw).get(series)):
        point = as_dict(point)
        when = iso_datetime(point.get("dateTime"))
        price = _num(point.get("value"))
        if when and price is not None:
            points.append({"time": when, "price": price})
    return points


def quote_page_record(html):
    """The data a quote page carries -> {"quote": the same record the quote
    call answers, "bars": the same the bar call answers}; None when the page
    holds no quote (the site's error page for an unknown ticker)."""
    props = as_dict(g(pages.next_data(html), "props", "pageProps", default=None))
    quote = props.get("quote")
    if not isinstance(quote, dict) or not quote.get("id"):
        return None
    return {"quote": quote, "bars": as_dict(props.get("barCharts"))}


# the bar call's measure -> our key. Two of them are ratios in percent, the
# rest are amounts in millions of the company's reporting currency.
_BAR_MEASURES = {
    "revenue": "revenue", "income": "net_income", "profit": "profit_margin_percent",
    "assets": "total_assets", "liabilities": "total_liabilities", "debt": "debt_to_assets_percent",
    "operating": "operating_cash_flow", "investing": "investing_cash_flow", "financing": "financing_cash_flow",
}


def parse_bars(raw):
    """The bar call -> {"quarterly": [...], "annual": [...]}: one row per
    period end, oldest first, every measure of that period in it."""
    raw = as_dict(raw)
    out = {}
    for suffix, key in (("Quarterly", "quarterly"), ("Annual", "annual")):
        periods = {}
        for measure, name in _BAR_MEASURES.items():
            for bar in as_list(raw.get(measure + suffix)):
                bar = as_dict(bar)
                day = _date_ms(bar.get("timestamp"))
                if day:
                    periods.setdefault(day, {})[name] = _num(bar.get("value"))
        out[key] = [{"period_end": day, **{name: periods[day].get(name) for name in _BAR_MEASURES.values()}}
                    for day in sorted(periods)]
    return out


# ---- markets ---------------------------------------------------------------------------

# raw field -> (our key, reader); a key is in a table's rows when any row of
# the table carries the field, so every row of one table has the same keys.
_MARKET_FIELDS = (
    ("country", "country_code", clean),
    ("countryName", "country", clean),
    ("issuedCurrency", "currency", lambda v: (clean(v) or "").split("/")[0].strip() or None),
    ("commodityUnits", "unit", clean),
    ("price", "price", scaled),
    ("rate", "rate", _num),
    ("priceChange1Day", "change", _num),
    ("percentChange1Day", "change_percent", _num),
    ("openPrice", "open", scaled),
    ("highPrice", "day_high", _num),
    ("lowPrice", "day_low", _num),
    ("previousClosingPriceOneTradingDayAgo", "previous_close", _num),
    ("volume", "volume", _num),
    ("priceClose1Month", "price_one_month_ago", _num),
    ("priceChange1Month", "change_one_month", _num),
    ("percentChange1Month", "change_one_month_percent", _num),
    ("ratePrice1YearAgo", "price_one_year_ago", _num),
    ("priceChange1Year", "change_one_year", _num),
    ("percentChange1Year", "change_one_year_percent", _num),
    ("coupon", "coupon", _num),
    ("yield", "yield", _num),
    ("yieldChange1Day", "yield_change_one_day", _num),
    ("yieldChange1Month", "yield_change_one_month", _num),
    ("yieldChange1Year", "yield_change_one_year", _num),
    ("commodityContractDate", "contract_date", _date_ms),
    ("futuresContractDate", "contract_month", clean),
    ("thirdPartyUrl", "source_link", clean),
    ("lastUpdate", "last_update", iso_datetime),
)


_PAIR_RE = re.compile(r"^([A-Z]{3})([A-Z]{3}):CUR$")


def _pair_name(ticker):
    """'MXNCAD:CUR' -> 'MXN-CAD', the way the site names a pair ('USD-CAD
    X-RATE'); the fixings table sends its rows without a name."""
    match = _PAIR_RE.match(ticker or "")
    return f"{match.group(1)}-{match.group(2)}" if match else None


def _market_rows(securities):
    rows = [as_dict(s) for s in as_list(securities)]
    if rows and all("id" not in row for row in rows):          # the cross-rates grid: one row per currency
        return [{"currency": clean(row.get("name")),
                 "rates": [{"currency": code, "rate": scaled(value)} for code, value in row.items()
                           if code != "name" and scaled(value) is not None]}
                for row in rows if row.get("name")]
    fields = [f for f in _MARKET_FIELDS if any(row.get(f[0]) not in (None, "") for row in rows)]
    out = []
    for row in rows:
        ticker = clean(row.get("id"))
        if not ticker:
            continue
        clean_row = {
            "ticker": ticker,
            "name": (clean(row.get("securityName")) or clean(row.get("longName")) or clean(row.get("name"))
                     or _pair_name(ticker)),
            "full_name": clean(row.get("name")) or clean(row.get("longName")),
            "link": quote_link(ticker),
        }
        for raw_key, key, read in fields:
            clean_row[key] = read(row.get(raw_key))
        out.append(clean_row)
    return out


def parse_market(payload):
    """One tab of a markets page -> its tables."""
    tables = []
    for section in as_list(payload):
        section = as_dict(section)
        rows = _market_rows(section.get("securities"))
        tables.append({
            "key": clean(section.get("sectionKey")),
            "title": _title(section.get("title")),
            "subtitle": _title(section.get("subtitle")),
            "link": _link(section.get("url")),
            "note": clean(section.get("disclaimer")),
            "columns": [t for t in (_title(as_dict(c).get("title")) for c in as_list(section.get("columns"))) if t],
            "rows_count": len(rows),
            "rows": rows,
        })
    return tables


# ---- pages -----------------------------------------------------------------------------

def is_error_page(html):
    """True for the site's own error page (an unknown link answered as a page)."""
    data = pages.next_data(html)
    return isinstance(data, dict) and data.get("page") == "/_error"


def parse_section_page(html):
    """A section's page -> {"page_id", "page_size", "name", "description",
    "links", "has_story_list", "featured"}; None when the page is not a
    section (it carries no page id).

    `page_size` is how many stories one paging call of this section holds:
    the site sets it per section (10 for technology, 6 for politics).
    `featured` are the stories the editors placed above the section's story
    list ("More ... news"): the top stories, the explainers, the videos, the
    podcasts, in page order, each with the `group` its block is titled with
    and the `label` the editors gave it; the story list holds none of them."""
    state = g(pages.next_data(html), "props", "pageProps", "initialState", default=None)
    page = as_dict(as_dict(state).get("pageData"))
    page_id = clean(page.get("pageId"))
    if not page_id:
        return None
    modules = as_dict(as_dict(state).get("modulesById"))
    header = as_dict(modules.get("header_text"))
    archive = as_dict(modules.get("archive_story_list"))
    title = clean(header.get("title")) or re.sub(r"\s*-\s*Bloomberg\s*$", "", clean(page.get("title")) or "") or None
    links = [{"name": clean(as_dict(i).get("headline")), "link": _link(as_dict(i).get("url"))}
             for i in as_list(header.get("items")) if as_dict(i).get("url")]
    featured, seen = [], set()
    for name, module in modules.items():
        module = as_dict(module)
        if name == "archive_story_list" or module.get("type") != "lineup_content":
            continue
        for item in as_list(module.get("items")):
            row = parse_story_row(item)
            if row["id"] and row["id"] not in seen:
                seen.add(row["id"])
                row.pop("section")          # a page's own rows name no section; the story list's rows do
                featured.append({"group": clean(module.get("title")), "label": clean(as_dict(item).get("label")),
                                 **row})
    return {
        "page_id": page_id,
        "page_size": number(archive.get("nextItemOffset")) or len(as_list(archive.get("items"))) or None,
        "name": title,
        "description": clean(page.get("description")),
        "links": links,
        "has_story_list": "archive_story_list" in modules,
        "featured": featured,
    }


def parse_section_stories(payload):
    """One paging call of a section -> (rows, known): `known` is False when
    the site has no such page (it answers without a page id)."""
    module = as_dict(as_dict(payload).get("archive_story_list"))
    return parse_story_rows(module.get("items")), bool(module.get("pageId"))


def parse_author_page(html):
    """An author's page -> the author with the newest stories; None when the
    page carries no author."""
    props = g(pages.next_data(html), "props", "pageProps", default=None)
    author = as_dict(as_dict(props).get("author"))
    if not author.get("id") and not author.get("name"):
        return None
    slug = clean(author.get("slug")) or clean(as_dict(props).get("authorSlug"))
    # an author page's rows carry no credits and no premium flag
    articles = [{k: v for k, v in row.items() if k not in ("authors", "is_premium")}
                for row in parse_story_rows(author.get("items"))]
    return {
        "id": clean(author.get("id")),
        "name": clean(author.get("name")),
        "link": author_link(slug),
        "title": clean(author.get("title")),
        "bio": _html_text(author.get("bio")),
        "summary": _html_text(author.get("summary")),
        "image": (clean(g(author, "thumbnail", "baseUrl", default=None))
                  if author.get("photoDisplayed") is not False else None),
        "articles_count": len(articles),
        "articles": articles,
    }


def _person(raw):
    """An executive or a board member, from either page's shape."""
    raw = as_dict(raw)
    person_id = clean(raw.get("id"))
    link = _link(raw.get("personLink")) or (f"{SITE}/profile/person/{person_id}" if person_id else None)
    return {
        "id": person_id,
        "name": clean(raw.get("fullName")) or clean(raw.get("name")),
        "title": clean(raw.get("title")) or clean(raw.get("currentPosition")),
        "company": clean(raw.get("company")) or clean(raw.get("companyName")),
        "tenure": clean(raw.get("tenure")),
        "link": link,
        "image": clean(g(raw, "thumbnails", "default", default=None)) or clean(g(raw, "thumbnail", "src", default=None)),
    }


def _people(rows):
    return [p for p in (_person(r) for r in as_list(rows)) if p["name"]]


def _company(meta, executives, board):
    meta = as_dict(meta)
    ticker = clean(meta.get("id"))
    profile = _profile(meta)
    return {
        "ticker": ticker,
        "name": clean(meta.get("securityName")) or clean(meta.get("longName")) or clean(meta.get("name")),
        "link": f"{SITE}/profile/company/{ticker.replace(' ', '%20')}" if ticker else None,
        "quote_link": quote_link(ticker),
        "is_private": bool_or_none(meta.get("companyIsPrivate")),
        "exchange": clean(meta.get("primaryExchange")),
        "description": profile["description"],
        "sector": profile["sector"],
        "industry": profile["industry"],
        "sub_industry": profile["sub_industry"],
        "founded_date": profile["founded_date"],
        "employee_count": profile["employee_count"],
        "address": profile["address"],
        "website": profile["website"],
        "phone": profile["phone"],
        "executives": executives,
        "board_members": board,
    }


_BOOTSTRAP_RE = re.compile(r'bootstrapData\s*=\s*JSON\.parse\(decodeURIComponent\("([^"]*)"\)\)')


def bootstrap_data(html):
    """The data an older page of the site carries, URL-encoded in a script
    (`window.__bloomberg__.bootstrapData = JSON.parse(decodeURIComponent("...")`)."""
    match = _BOOTSTRAP_RE.search(html or "")
    if not match:
        return None
    try:
        value = json.loads(unquote(match.group(1)))
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def parse_company_page(html):
    """A company's profile page -> the company with its executives and board.
    A public company's page is a Next.js page, a private company's an older
    page; None when the page carries neither (the site's 404 page)."""
    props = as_dict(g(pages.next_data(html), "props", "pageProps", default=None))
    meta = as_dict(props.get("companyMetaData"))
    if meta.get("id"):
        people = as_dict(props.get("companyPeople"))
        return _company(meta, _people(people.get("executives")), _people(people.get("boardMembers")))
    quote = as_dict(as_dict(bootstrap_data(html)).get("quote"))
    if quote.get("id") and (clean(quote.get("mediaSecurityType")) or "").lower() == "company":
        return _company(quote, _people(quote.get("executives")), _people(quote.get("boardMembers")))
    return None


def company_of_quote(raw):
    """The company fields of the quote call, for when the profile page cannot
    be had: the same record without the industry and the people (null)."""
    raw = as_dict(raw)
    if _security_kind(raw) != "company":
        return None
    return _company(raw, None, None)
