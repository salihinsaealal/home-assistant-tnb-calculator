# TNB AFA Rate Scraper v3.1.1

A Docker service that fetches TNB's AFA (Automatic Fuel Adjustment) rates with **dual-strategy scraping** for reliability and instant API responses.

## Features

- **Dual Strategy**: Primary: fetches `rates.js` directly (authoritative JS source from TNB, < 1s). Fallback: Playwright headless browser
- **Smart Caching**: Daily refresh from 6am, keeps previous cache if new scrape fails
- **Instant Responses**: API calls return cached data (< 10ms)
- **Non-blocking Startup**: Server starts immediately, cache loads in background
- **Persistent Storage**: Cache survives container restarts
- **Manual Refresh**: Re-scrape when needed, at most once per 10 minutes

## Requirements

- Docker
- Docker Compose

## Quick Start

```bash
# Clone or copy this folder to your server
cd tnb-afa-scraper

# Build and run
docker compose up -d --build

# Check it's running (server responds instantly, cache loads in background)
docker logs -f tnb-afa-scraper

# Test health endpoint
curl http://localhost:8001/

# Test AFA endpoint (instant from cache)
curl http://localhost:8001/afa/simple
```

## API Endpoints

| Endpoint | Method | Description | Speed |
|----------|--------|-------------|-------|
| `/` | GET | Health check + cache status | Instant |
| `/afa/simple` | GET | Current month's AFA rate | Instant (cached) |
| `/afa/all` | GET | All AFA rates (all periods) | Instant (cached) |
| `/complete` | GET | Complete tariff data (AFA + base rates + ICT) | Instant (cached) |
| `/refresh` | GET | Re-scrape all data (see below) | < 3s (rates.js) |
| `/debug` | GET | Debug info + raw scrape; off by default | Varies |

### `/refresh`

TNB is contacted at most once per 10 minutes. Scheduled and failed fetches count towards this, and only one fetch runs at a time. A fetch that takes over 3 minutes is stopped and counts as failed.

```json
{
    "status": "cached",
    "source": "rates.js",
    "afa_rate": 0.0379,
    "afa_rate_raw": 0.0379,
    "effective_date": "2026-12-01",
    "last_scraped": "2026-12-26T06:00:00",
    "all_rates_count": 21,
    "next_refresh_in_seconds": 480
}
```

- `status` is `refreshed` when new rates were just saved. It is `cached` when the saved rates are returned instead, because TNB was contacted recently or the new fetch failed (see the logs).
- `next_refresh_in_seconds` is only present with `cached`.
- HTTP 503 means there are no saved rates to return yet.

### `/debug`

Returns 404 unless the service runs with `AFA_DEBUG=1`:

```bash
AFA_DEBUG=1 docker compose up -d
```

It contacts TNB, so it shares the 10 minute limit with `/refresh` and answers 429 when called too soon.

### Response Format (`/afa/simple`)

```json
{
    "afa_rate": 0.0359,
    "afa_rate_raw": 0.0359,
    "effective_date": "2026-07-01",
    "period": "Julai 2026",
    "last_scraped": "2026-07-14T06:00:00",
    "source": "rates.js"
}
```

- `afa_rate`: AFA rate in **RM/kWh** — **signed** (negative = rebate, positive = surcharge)
- `effective_date`: First day of the rate's effective month
- `period`: Human-readable month name
- `last_scraped`: When the data was last fetched from TNB
- `source`: Data source (`rates.js` or `playwright`)

**Note:** Unlike v3.0.0, the rate is now **signed** (not `abs()`). Negative = rebate, positive = surcharge. This matches the HA integration's calculation convention exactly.

## Home Assistant Integration

Once the scraper is running, use it with TNB Calculator:

```yaml
service: tnb_calculator.fetch_afa_rate
data:
  api_url: "http://<your-server-ip>:8001/afa/simple"
```

With TNB Calculator 5.0 or newer, it is simpler to save this address in the **AFA API URL** field of the device **TNB Calculator Rates & AFA**. It is then fetched every week, and **Auto Fetch Tariffs** does not replace its rate.

### Daily Automation

```yaml
automation:
  - alias: "Update TNB AFA Rate Daily"
    trigger:
      - platform: time
        at: "06:05:00"
    action:
      - service: tnb_calculator.fetch_afa_rate
        data:
          api_url: "http://<your-server-ip>:8001/afa/simple"
```

## How It Works

### Primary Strategy (rates.js direct fetch)
1. Fetches `index.html` from TNB to discover the latest `rates.js?v=X.X.XX` URL
2. Downloads `rates.js` directly — no browser needed
3. Parses the `FUEL_BY_MONTH` JavaScript object (authoritative monthly AFA rates in RM/kWh)
4. Parses `DOMESTIC` and `DOMESTIC_TOU` constants for base tariff rates
5. Returns the rate matching the current month — **signed** (no `abs()`)

### Fallback Strategy (Playwright)
1. If `rates.js` fetch fails, falls back to Playwright (headless Chromium)
2. Loads the TNB tariff page and extracts table data
3. Parses rates and periods from page text

### Schedule
- Fetches once a day, as soon as possible after 6am if nothing has succeeded since then
- Checks hourly while this month's rate is missing or only a forecast
- After a failure: retries every 6 hours (up to 4 attempts), and never more than one scheduled attempt an hour

### Safety
- If validation fails on new scrape → keeps previous cache
- If both strategies fail → keeps previous cache
- Validation requires ≥3 rates, valid range, current/prev month coverage, each month once, and no confirmed month after an unconfirmed one
- A month in `rates.js` is confirmed only if its comment is empty or `update-monthly`; commented-out entries are ignored
- A separate comment line about forecasts inside `FUEL_BY_MONTH` rejects the file

## Troubleshooting

### Check logs

```bash
docker logs tnb-afa-scraper
```

### Rebuild after changes

```bash
docker compose up -d --build
```

### Stop the service

```bash
docker compose down
```

## Technical Details

- **Version:** 3.1.1
- **Base Image:** `mcr.microsoft.com/playwright/python:v1.40.0-focal`
- **Framework:** FastAPI + Uvicorn
- **Primary method:** Direct HTTP fetch (`aiohttp`)
- **Fallback method:** Chromium headless (Playwright)
- **Port:** 8001 (mapped from 8000 in container - exposed on host port 8001 for external access). If 8001 is taken, choose another: `AFA_PORT=8011 docker compose up -d`
- **Forecasts:** TNB publishes forecast rates for coming months. They appear in `/complete` with `"forecast": true` and are never served as the current rate. `confirmed_for_month` is `false` until TNB confirms this month's rate.
