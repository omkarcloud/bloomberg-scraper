"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from bloomberg import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # Apple's full quote: price, change, volume, market cap, P/E, dividend, 52-week range and company profile
    save("quotes_details.json", run(schemas.TickerSchema, api.quotes_details, ticker='AAPL:US'))

    # Every security named like "bitcoin": Bloomberg's bitcoin indexes, bitcoin ETFs and funds, companies
    save("quotes_search.json", run(schemas.QuotesSearchSchema, api.quotes_search, query='bitcoin'))

    # Apple's daily prices over the last year (period=1d gives 2-minute points, 5y weekly ones)
    save("quotes_history.json", run(schemas.QuoteHistorySchema, api.quotes_history, ticker='AAPL:US'))
