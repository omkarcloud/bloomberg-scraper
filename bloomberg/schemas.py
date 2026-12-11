"""Marshmallow request schemas for every /bloomberg/* route.

ONE param per input (never a sibling `url` / `id` pair):

    article    a story id (TPS720KJH6V800) OR a bloomberg.com story link
    articles   up to 50 story ids, comma-separated
    ticker     a Bloomberg ticker with its suffix (AAPL:US, SPX:IND,
               EURUSD:CUR, GC1:COM, GT10:GOV) OR a bloomberg.com quote link
    tickers    up to 200 of those, comma-separated
    author     a bloomberg.com author link, or its last two parts
               (AXDw5O79HNg/nicola-m-white)
    section    a section's path (technology, markets/fixed-income) OR its link

Every filter is a value the site's own call takes (bloomberg/refs.py); a
value the site would ignore is refused here, with the list of the ones it
takes.
"""
from marshmallow import ValidationError, missing, validates_schema

from bloomberg import refs
from schema_fields import BaseSchema, ChoiceField, CountryCodeField, DateField, PageField, QueryField, RefField

MAX_SEARCH_PAGE = 2000      # 10 rows a page; a search of 5,164 stories ended on page 517, a page past the end is empty


class ArticleRefField(RefField):
    resolver = staticmethod(refs.resolve_article)


class ArticlesRefField(RefField):
    """'ID, ID' -> the story ids, in order, repeats dropped."""
    resolver = staticmethod(refs.resolve_articles)


class TickerRefField(RefField):
    resolver = staticmethod(refs.resolve_ticker)


class TickersRefField(RefField):
    """'AAPL:US, MSFT:US, <quote link>' -> the tickers, in order, repeats dropped."""
    resolver = staticmethod(refs.resolve_tickers)


class AuthorRefField(RefField):
    resolver = staticmethod(refs.resolve_author)


class SectionRefField(RefField):
    resolver = staticmethod(refs.resolve_section)


class DefaultedChoice(ChoiceField):
    """A choice whose empty value means its default, as a missing one does
    (StrippedString hands back None for `?sort=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


class DefaultedCountry(CountryCodeField):
    """A country code whose empty value means its default, as a missing one does."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        return self.load_default if value is None and isinstance(self.load_default, str) else value


_TICKER_DESCRIPTION = ("Bloomberg ticker with its exchange or market suffix (AAPL:US, SPX:IND, EURUSD:CUR, GC1:COM, "
                       "GT10:GOV), or a bloomberg.com quote link")


class NoParamsSchema(BaseSchema):
    """An endpoint that takes no parameter."""


class ArticlesSearchSchema(BaseSchema):
    query = QueryField(metadata={"description": "words to search stories for (nvidia, interest rates)"})
    page = PageField(max_page=MAX_SEARCH_PAGE, metadata={
        "description": "result page, 10 stories each (sort=relevance only: a time-sorted answer is one page)"})
    sort = DefaultedChoice(list(refs.SEARCH_SORTS), load_default="relevance", metadata={
        "description": "relevance (default, 10 a page), or newest / oldest: the site's top 100 matches in time order"})
    type = ChoiceField(list(refs.SEARCH_TYPES), metadata={
        "description": "only this kind of story: article, video, audio, graphics or businessweek"})
    published = ChoiceField(list(refs.SEARCH_PERIODS), metadata={
        "description": "only stories of the last 24h, week or month"})
    date_from = DateField(bound="past", metadata={
        "description": "only stories published on or after this day, YYYY-MM-DD"})
    date_to = DateField(metadata={"description": "only stories published on or before this day, YYYY-MM-DD"})

    @validates_schema
    def _one_start_and_one_page(self, data, **kwargs):
        if data.get("published") and data.get("date_from"):
            raise ValidationError("Give `published` or `date_from`, not both: each sets where the results start.",
                                  "published")
        if data.get("date_from") and data.get("date_to") and data["date_to"] < data["date_from"]:
            raise ValidationError("Must be on or after date_from.", "date_to")
        if data.get("sort") != "relevance" and (data.get("page") or 1) > 1:
            raise ValidationError(f"A time-sorted search is one page of up to {refs.SEARCH_SORTED_SIZE} stories. "
                                  "For older ones move date_to back (newest) or date_from forward (oldest).", "page")


class ArticleSchema(BaseSchema):
    article = ArticleRefField(metadata={
        "description": "story id (TPS720KJH6V800), or a bloomberg.com story link"})


class ArticlesLatestSchema(BaseSchema):
    page = PageField(max_page=refs.LATEST_MAX_PAGE, metadata={
        "description": f"result page, {refs.LATEST_PAGE_SIZE} stories each, newest first (about a month back)"})
    type = ChoiceField(list(refs.LATEST_TYPES), metadata={
        "description": "only this kind of story: article, feature, interactive, letter, explainer or video"})


class ArticlesBulkSchema(BaseSchema):
    articles = ArticlesRefField(metadata={
        "description": f"up to {refs.MAX_BULK_ARTICLES} story ids, comma-separated (TPS720KJH6V800,TPQRWMT3BZLX00)"})


class SectionArticlesSchema(BaseSchema):
    section = SectionRefField(metadata={
        "description": "section path (technology, economics, politics, markets/fixed-income), or its bloomberg.com link"})
    page = PageField(max_page=refs.SECTION_MAX_PAGE, metadata={
        "description": "result page, newest first (10 stories each in most sections, 6 in some)"})


class AuthorSchema(BaseSchema):
    author = AuthorRefField(metadata={
        "description": "bloomberg.com author link, or its last two parts (AXDw5O79HNg/nicola-m-white)"})


class QuotesSearchSchema(BaseSchema):
    query = QueryField(max_length=100, metadata={
        "description": "name or ticker to look up (nvidia, gold, AAPL, tim cook)"})
    country = DefaultedCountry(load_default="US", metadata={
        "description": "2-letter country the matches are ranked for (default US)"})


class TickerSchema(BaseSchema):
    ticker = TickerRefField(metadata={"description": _TICKER_DESCRIPTION})


class QuotesBulkSchema(BaseSchema):
    tickers = TickersRefField(metadata={
        "description": f"up to {refs.MAX_BULK_TICKERS} tickers or quote links, comma-separated (AAPL:US,SPX:IND,EURUSD:CUR)"})


class QuoteHistorySchema(BaseSchema):
    ticker = TickerRefField(metadata={"description": _TICKER_DESCRIPTION})
    period = DefaultedChoice(list(refs.HISTORY_PERIODS), load_default="1y", metadata={
        "description": "how far back: 1d (2-minute points), 1m, 6m, ytd, 1y (daily, default) or 5y (weekly)"})


class MarketsListSchema(BaseSchema):
    market = ChoiceField(list(refs.MARKETS), required=True, load_default=missing, metadata={
        "description": "stocks, currencies, commodities or rates-bonds"})
    tab = DefaultedChoice(refs.MARKET_TABS, load_default="overview", metadata={
        "description": "a tab of that market's page (default overview). stocks: futures, americas, "
                       "europe-africa-middle-east, asia-pacific; currencies: americas, europe-africa-middle-east, "
                       "asia-pacific, cross-rates, fx-fixings; commodities: energy, metals, agriculture; "
                       "rates-bonds: fixed-income-indices, us, uk, germany, japan, australia, consumer-interest-rates"})

    @validates_schema
    def _tab_of_market(self, data, **kwargs):
        tabs = refs.MARKETS.get(data.get("market") or "", {})
        if tabs and data.get("tab") not in tabs:
            raise ValidationError(f"market={data['market']} has the tabs: {', '.join(tabs)}.", "tab")
