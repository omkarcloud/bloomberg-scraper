"""Configuration for the Bloomberg Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT              port the API listens on (default 8000)
    BLOOMBERG_PROXY   optional proxy URL for every request, e.g. http://user:pass@host:port
                      (default: none, requests go out from your own connection, which is
                      all the API needs). Set it to a rotating datacenter proxy only when
                      you call /authors/details, /companies/details or /sections/articles
                      many times in a row: Bloomberg lets one address open only a few of its
                      pages in a row, then refuses it for a while.
    CACHE             0 fetches anew on every call (default 1: an answer is kept in memory for
                      a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

BLOOMBERG_PROXY = os.environ.get("BLOOMBERG_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
BLOOMBERG_BLOCK_HOLD_S = 1800
BLOOMBERG_EXIT = BLOOMBERG_PROXY      # the exit every session leaves through: your proxy, or direct
BLOOMBERG_FALLBACK_EXITS = ()
BLOOMBERG_FULL_ARTICLE_BODY = False
BLOOMBERG_MAX_RETRIES = 4
BLOOMBERG_PAGE_CALLS_PER_SESSION = 3
BLOOMBERG_PAGE_EXIT = BLOOMBERG_PROXY      # the service's 'datacenter:isp' exit: in a direct run, your proxy, or direct
BLOOMBERG_POOL_REFUSALS_TO_HOLD = 6
BLOOMBERG_RETRY_BACKOFF = 0.5
BLOOMBERG_SHOW_UNSHOWN_FIELDS = False
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
MAX_RETRIES = 3
RETRY_BACKOFF = 2
