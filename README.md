# 🚀 Bloomberg Scraper

Bloomberg Scraper is a **free and open-source** scraper that gets you **unlimited** Bloomberg market data and news for free.

## ✨ What Can I Get?

- 📈 **Live quotes on 200K+ stocks, ETFs, funds, indexes, currencies & commodities** — price, change, volume, market cap, P/E, dividend yield, 52-week range, 5 years of price history and quarterly financials
- 🏢 **Profiles of 700K+ public and private companies** — description, sector, industry, founding date, headcount, address, website, phone, executives and board
- 📰 **365K+ Bloomberg stories, 200+ new every day** — headline, summary, authors, opening text, tags, tickers, photos and videos, by keyword, section or author
- 🌍 **23 live market boards with 600+ rows** — world indexes, stock futures, FX rates, gold, oil, grains, government bond yields and US mortgage rates

## 📈 Example: A Full Bloomberg Quote

```json
{
  "ticker": "AAPL:US",
  "name": "Apple Inc",
  "link": "https://www.bloomberg.com/quote/AAPL:US",
  "type": "company",
  "exchange": "NASDAQ GS",
  "currency": "USD",
  "price": { "last": 341.43, "change": -10.84, "change_percent": -3.077185, "day_low": 340.87, "day_high": 351.78, "year_low": 243.42, "year_high": 360.83, "volume": 40289250 },
  "extended_hours": { "post_market_price": 341.4, "post_market_change_percent": -0.008786216 },
  "market": { "status": "ACTV", "is_open": false, "delay": "15 Minutes", "last_update": "2026-12-11T01:00:10Z" },
  "returns": { "one_year_percent": 23.23 },
  "fundamentals": { "market_cap": 4962000000000, "shares_outstanding": 14532000000, "price_to_earnings": 38.06, "price_to_book": 44.26, "earnings_per_share": 8.98, "dividend_yield_percent": 0.32 },
  "description": "Apple Inc. designs and manufactures electronics products. The Company offers smartphones, personal computers, tablets, wearables and accessories, and sells a variety of related services. Apple serves customers worldwide.",
  "sector": "Technology",
  "founded_date": "1977-01-03",
  "employee_count": 150000,
  "address": "One Apple Park Way\nMS 927-4GC\nCupertino, CA 95014\nUnited States",
  "website": "https://www.apple.com",
  "phone": "1-408-996-1010"
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free Bloomberg Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/bloomberg-scraper
cd bloomberg-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

Bloomberg sits behind PerimeterX bot protection, and the scraper gets through it over plain HTTP from your own connection. No browser, no proxy, no API key.

Calling the author, company or section endpoints many times in a row? Bloomberg lets one address open only a few of its pages in a row. Set `BLOOMBERG_PROXY=http://user:pass@host:port` to a rotating datacenter proxy and keep going.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/quotes/details?ticker=AAPL:US"
```

```json
{
  "ticker": "AAPL:US",
  "name": "Apple Inc",
  "link": "https://www.bloomberg.com/quote/AAPL:US",
  "type": "company",
  "exchange": "NASDAQ GS",
  "currency": "USD",
  "price": { "last": 341.43, "change": -10.84, "change_percent": -3.077185, "previous_close": 352.27, "year_low": 243.42, "year_high": 360.83, "volume": 40289250 },
  "market": { "status": "ACTV", "is_open": false, "delay": "15 Minutes", "last_update": "2026-12-11T01:00:10Z" },
  "fundamentals": { "market_cap": 4962000000000, "price_to_earnings": 38.06, "earnings_per_share": 8.98, "dividend_yield_percent": 0.32 },
  "sector": "Technology",
  "founded_date": "1977-01-03",
  "employee_count": 150000,
  "address": "One Apple Park Way\nMS 927-4GC\nCupertino, CA 95014\nUnited States",
  "website": "https://www.apple.com",
  "phone": "1-408-996-1010"
}
```

All 15 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

15 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Quote Details | `/quotes/details` | Price, volume, market cap, P/E, dividend and company profile in one call (website contacts: hosted API only) |
| Search Quotes | `/quotes/search` | The ticker of any stock, ETF, fund, index or currency |
| Price History | `/quotes/history` | One day in 2-minute points, up to 5 years weekly |
| Financials | `/quotes/financials` | Revenue, net income, margins, assets and cash flows by quarter and year |
| Quote News | `/quotes/news` | The 20 newest Bloomberg stories about any security |
| Bulk Quotes | `/quotes/bulk` | Live prices for up to 200 tickers in one call |
| Market Boards | `/markets/list` | World indexes, futures, FX, commodities, bond yields and mortgage rates |
| Company Profile | `/companies/details` | Description, industry, address, website, phone, executives and board (website contacts: hosted API only) |
| Search News | `/articles/search` | 365K+ stories by keyword, type and date, 10 per page |
| Article Details / Bulk Articles | `/articles/details`, `/articles/bulk` | A whole story record, or up to 50 stories in one call |
| Latest News / Most Read | `/articles/latest`, `/articles/popular` | Bloomberg's newest stories, 50 per page, and today's most read |
| Section News | `/sections/articles` | Any section's stories, newest first, plus its featured stories |
| Author Details | `/authors/details` | An author's title, bio, photo and 20 newest stories |

## 🔍 Exploring Parameters

The same API is hosted on Omkar Cloud, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Try the endpoints in the playground](https://www.omkar.cloud/tools/bloomberg-scraper/playground?utm_source=github&utm_medium=readme&utm_campaign=bloomberg-scraper&utm_content=exploring-parameters). Every parameter is pre-filled, so you see real data in one click. No sign-up needed.
2. [Sign up free](https://www.omkar.cloud/auth/sign-up?redirect=/tools/bloomberg-scraper/playground&utm_source=github&utm_medium=readme&utm_campaign=bloomberg-scraper&utm_content=exploring-parameters-sign-up) for 1,000 calls every month, no credit card.
3. Open the **Code** tab, copy the code, replace `https://bloomberg-scraper.omkar.cloud` with `http://localhost:8000` and drop the `API-Key` header. It now runs against your local API.

```python
import requests

# copied from the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/quotes/details",
    params={"ticker": "AAPL:US"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about Bloomberg Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/bloomberg-scraper-github-whatsapp)

[![Ask Us by Email about Bloomberg Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20Bloomberg%20Scraper%20API&body=I%20need%20help%20using%20the%20Bloomberg%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/bloomberg-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/bloomberg-scraper)
