"""Cache TTL per /bloomberg/* endpoint (cache.py, keyed on the validated
params), each with what moves the data. News lists move by the minute, a
story is edited for hours after it appears, prices are 15 minutes delayed
at the source for most exchanges.
"""
from datetime import timedelta

# Search results: new stories land all day; ten minutes keeps a paged walk consistent.
SEARCH_CACHE = timedelta(minutes=10)
# The newest-stories list gains a story every few minutes.
LATEST_CACHE = timedelta(minutes=3)
# The most-read list is recomputed by the site through the day.
POPULAR_CACHE = timedelta(minutes=15)
# One story: updated and corrected for hours after publication (its `updated_at`), then settled.
STORY_CACHE = timedelta(minutes=30)
# Which story a link's slug names never changes.
STORY_ID_CACHE = timedelta(days=30)
# Summary rows for many ids: headlines get rewritten while a story develops.
BULK_STORIES_CACHE = timedelta(minutes=15)
# A section's page and story list gain a story every few minutes.
SECTION_CACHE = timedelta(minutes=5)
# A section's page id, page size, name and description: changed only when the site rebuilds the section.
SECTION_RECORD_CACHE = timedelta(days=7)
# An author's page: the profile is stable, the story list gains a story a day at most.
AUTHOR_CACHE = timedelta(hours=1)
# Name lookup: securities and people are listed slowly.
LOOKUP_CACHE = timedelta(hours=6)
# Which kind of security a ticker is (company, fund, index...) does not change.
SECURITY_TYPE_CACHE = timedelta(days=30)
# One security in full: the price is delayed 15 minutes at the source for most exchanges.
# quotes/details and quotes/history slice the same cached record.
QUOTE_CACHE = timedelta(minutes=1)
# Price rows for many tickers.
PRICES_CACHE = timedelta(minutes=1)
# Financial bars move once a quarter, when a company reports.
FINANCIALS_CACHE = timedelta(hours=12)
# A security's news gains a story a few times a day.
SECURITY_NEWS_CACHE = timedelta(minutes=10)
# Markets tables: prices, delayed at the source.
MARKET_CACHE = timedelta(minutes=1)
# A company profile: description, address and the executive list change rarely.
COMPANY_CACHE = timedelta(hours=24)
