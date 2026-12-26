"""
TNB AFA Rate Scraper API v3.1.1

Dual-strategy scraping:
1. PRIMARY: Fetch rates.js directly (fast, reliable, no browser needed)
2. FALLBACK: Playwright headless browser (for page text parsing fallback)

Smart Caching Strategy:
- Daily schedule: fetches once there has been no success since 6am
- Checks hourly while this month's rate is missing or only a forecast
- On failure: keeps previous cache, retries every 6h (max 4 attempts),
  never more than one scheduled attempt an hour
- One live fetch at a time; /refresh and /debug at most one per 10 minutes
- Stricter validation: rejects if <3 rates, out-of-range values, or missing month
- Prev rate retention: if new scrape fails validation, old cache is preserved

Endpoints:
GET /           -> health check
GET /health     -> detailed monitoring status
GET /afa/simple -> cached current month rate (signed: negative=rebate, positive=surcharge)
GET /complete   -> all rates + tariffs (cached)
GET /refresh    -> re-scrape, or saved rates if TNB was contacted recently
GET /debug      -> debug info (live scrape); 404 unless AFA_DEBUG=1
"""

import asyncio
import json
import logging
import math
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
from fastapi import FastAPI, HTTPException
from playwright.async_api import async_playwright

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Cache configuration
CACHE_FILE = Path("/app/data/afa_cache.json")
INDEX_URL = "https://www.mytnb.com.my/tariff/index.html"
RATES_JS_BASE = "https://www.mytnb.com.my/tariff/js/rates.js"
AFA_URL = "https://www.mytnb.com.my/tariff/index.html#afa"
MIN_FETCH_INTERVAL = 600  # seconds between live fetches asked for over HTTP
FETCH_TIMEOUT = 180  # seconds for one live fetch, browser fallback included
CLOSE_TIMEOUT = 15  # further seconds to close the browser of a fetch cut off

# Global cache (in-memory, backed by file)
_cache: Dict[str, Any] = {}
_scheduler_task: Optional[asyncio.Task] = None
# Held during every live fetch. Made on first use: Python 3.8 binds a lock to
# the event loop it is created in.
_fetch_lock: Optional[asyncio.Lock] = None

# Retry state for smart scheduling
_retry_state: Dict[str, Any] = {
    "last_attempt": None,  # last fetch that could update the cache
    "last_live_fetch": None,  # last contact with TNB, including /debug
    "daily_run": None,  # the 6am the scheduler has already run for
    "consecutive_failures": 0,
    "last_success": None,
    "last_scrape_duration": 0.0,
    "rates_found_count": 0,
}


def _load_cache() -> Dict[str, Any]:
    """Load cache from file if exists."""
    global _cache
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r") as f:
                _cache = json.load(f)
                logger.info("Loaded cache from %s (last_scraped: %s)", 
                           CACHE_FILE, _cache.get("last_scraped"))
        except Exception as e:
            logger.error("Failed to load cache: %s", e)
            _cache = {}
    return _cache


def _save_cache(data: Dict[str, Any]) -> None:
    """Save cache to file."""
    global _cache
    _cache = data
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(CACHE_FILE, "w") as f:
            json.dump(data, f, indent=2)
        logger.info("Saved cache to %s", CACHE_FILE)
    except Exception as e:
        logger.error("Failed to save cache: %s", e)


def _validate_rates(all_rates: List[Dict[str, Any]]) -> Tuple[bool, str]:
    """
    Validate scraped AFA rates with stricter checks.
    
    Returns:
        Tuple of (is_valid, reason)
    """
    if not all_rates:
        return False, "No rates found"
    
    # Need at least 3 rates (should always have several months)
    if len(all_rates) < 3:
        return False, f"Only {len(all_rates)} rates found — suspicious (need >= 3)"
    
    # Check all rates are in valid RM range (-2 to +2 RM/kWh)
    for r in all_rates:
        rate_rm = r.get("rate_rm", 0)
        if not (-2.0 <= rate_rm <= 2.0):
            return False, f"Rate {rate_rm} out of valid range (-2 to +2 RM/kWh)"
    
    # TNB lists each month once and confirms months in order
    months = [(r["year"], r["start_month"]) for r in all_rates]
    if len(set(months)) != len(months):
        return False, "A month is listed twice"
    confirmed = [m for m, r in zip(months, all_rates) if not r.get("forecast")]
    unconfirmed = [m for m, r in zip(months, all_rates) if r.get("forecast")]
    if confirmed and unconfirmed and max(confirmed) > min(unconfirmed):
        return False, (
            f"{max(confirmed)} is confirmed but {min(unconfirmed)} is not"
        )
    
    # Check for current or previous month coverage
    now = datetime.now()
    months_covered = {(r["year"], r["start_month"]) for r in all_rates}
    current = (now.year, now.month)
    prev_month = now.month - 1 if now.month > 1 else 12
    prev_year = now.year if now.month > 1 else now.year - 1
    prev = (prev_year, prev_month)
    
    if current not in months_covered and prev not in months_covered:
        return False, f"Neither current ({current}) nor previous ({prev}) month covered"
    
    try:
        _select_current_rate(all_rates, now)
    except ValueError as e:
        return False, str(e)
    
    logger.info(f"Validation passed: {len(all_rates)} rates found")
    return True, "OK"


def _last_six_am(now: datetime) -> datetime:
    """Return the latest 6am that is not after `now`."""
    six = now.replace(hour=6, minute=0, second=0, microsecond=0)
    return six if now >= six else six - timedelta(days=1)


def _succeeded_since(moment: datetime) -> bool:
    """Return True if the saved rates were fetched at or after `moment`."""
    try:
        return datetime.fromisoformat(_cache["last_scraped"]) >= moment
    except (KeyError, TypeError, ValueError):
        return False


def _rate_missing(now: datetime) -> bool:
    """Return True if there is no confirmed rate for this month."""
    if not _cache:
        return True
    return "all_rates" in _cache and not _has_confirmed_rate(_cache["all_rates"], now)


def _check_need_scrape() -> Tuple[bool, str]:
    """
    Check if we need to scrape based on cache status.
    
    Returns:
        Tuple of (should_scrape, reason)
    """
    now = datetime.now()
    
    # No cache at all
    if not _cache:
        return True, "No cache exists"
    
    # Cache written before forecasts were flagged cannot be trusted
    if any("forecast" not in r for r in _cache.get("all_rates", [])) and _cache.get("source") == "rates.js":
        return True, "Cache predates forecast flags"
    
    # This month's rate is missing or still only a forecast (checked hourly)
    if _rate_missing(now):
        return True, "Missing current month rate"
    
    # Daily refresh
    if not _succeeded_since(_last_six_am(now)):
        return True, "No successful scrape since 6am"
    
    return False, "Scraped successfully since 6am"


def _seconds_until_fetch_allowed() -> int:
    """Return how long /refresh and /debug must still wait; 0 if not at all."""
    last = _retry_state["last_live_fetch"]
    if last is None:
        return 0
    elapsed = (datetime.now() - last).total_seconds()
    # A negative age means the clock was set back; do not block on that.
    if not 0 <= elapsed < MIN_FETCH_INTERVAL:
        return 0
    return math.ceil(MIN_FETCH_INTERVAL - elapsed)


def _seed_fetch_limit() -> None:
    """Count the fetch behind the saved rates, so a restart keeps the limit."""
    try:
        # A cache from before forecasts were flagged is fetched again at once.
        if _cache.get("source") == "rates.js" and any(
            "forecast" not in r for r in _cache.get("all_rates", [])
        ):
            return
        last = datetime.fromisoformat(_cache["last_scraped"])
        if last <= datetime.now():
            _retry_state["last_live_fetch"] = last
    except (KeyError, TypeError, ValueError):
        pass  # damaged, or no time that can be compared


async def _within_time_limit(fetch):
    """Await a live fetch, but never keep the fetch lock waiting for good.

    A fetch over FETCH_TIMEOUT is cancelled, which closes its browser. A browser
    that does not close within CLOSE_TIMEOUT is abandoned.
    """
    task = asyncio.ensure_future(fetch)
    try:
        done, _ = await asyncio.wait({task}, timeout=FETCH_TIMEOUT)
        if done:
            return task.result()
        task.cancel()
        await asyncio.wait({task}, timeout=CLOSE_TIMEOUT)
        raise asyncio.TimeoutError(f"Fetch took longer than {FETCH_TIMEOUT} seconds")
    finally:
        task.cancel()  # does nothing to a finished task


def _get_fetch_lock() -> asyncio.Lock:
    global _fetch_lock
    if _fetch_lock is None:
        _fetch_lock = asyncio.Lock()
    return _fetch_lock


async def _scrape_if_allowed() -> bool:
    """Scrape unless TNB was contacted recently; return True if it scraped.

    A caller that waited for another fetch finds it recent, so does not repeat
    it. Failures are logged and counted by _do_scrape_and_cache.
    """
    async with _get_fetch_lock():
        if _seconds_until_fetch_allowed():
            return False
        now = datetime.now()
        _retry_state["last_attempt"] = _retry_state["last_live_fetch"] = now
        try:
            await _do_scrape_and_cache()
        except Exception:
            pass  # there are no saved rates to return
        return True


async def _scheduler_tick() -> None:
    """Scrape if the schedule or the retry rules call for it now."""
    now = datetime.now()
    slot = _last_six_am(now)
    failures = _retry_state["consecutive_failures"]
    last_attempt = _retry_state["last_attempt"]
    hours_since = (
        (now - last_attempt).total_seconds() / 3600 if last_attempt else None
    )
    daily_due = _retry_state["daily_run"] != slot and not _succeeded_since(slot)
    reason = None
    
    # Reason 1: this month's rate is missing (checked every hour)
    if _rate_missing(now):
        reason = "Missing current month rate"
    # Reason 2: nothing fetched since 6am, however late we woke up
    elif daily_due:
        reason = "Daily scheduled scrape"
    # Reason 3: pending retries after a failed scrape
    elif failures >= 4:
        logger.warning("Max retries (4) reached. Will retry on next daily schedule.")
        _retry_state["consecutive_failures"] = 0
    elif failures > 0 and hours_since is not None and hours_since >= 6:
        reason = f"Retry attempt {failures + 1}/4 (last attempt: {hours_since:.1f}h ago)"
    
    if reason is None:
        return
    # At most one attempt an hour after failures
    if failures > 0 and hours_since is not None and 0 <= hours_since < 1:
        return
    
    logger.info(f"Scrape due: {reason}")
    if await _scrape_if_allowed() and daily_due:
        _retry_state["daily_run"] = slot


async def _scheduled_scraper():
    """
    Smart background scheduler:
    - Scrape once a day, when nothing has succeeded since 6am
    - Retry every 6 hours if failed (max 4 attempts = 24h)
    - Check hourly while the current month is missing
    - Preserves previous cache if new scrape fails validation
    """
    while True:
        await _scheduler_tick()
        # Sleep for 1 hour before checking again
        await asyncio.sleep(3600)


async def _fetch_and_parse() -> Tuple[List[Dict[str, Any]], Dict[str, Any], str]:
    """Fetch from TNB and return (rates, tariffs, source)."""
    all_rates = []
    tariffs = {}
    source = "none"
    
    # Strategy 1: rates.js direct fetch (primary)
    try:
        logger.info("Attempting rates.js direct fetch...")
        js_text = await _fetch_rates_js()
        all_rates = _parse_fuel_by_month(js_text)
        tariffs = _extract_tariffs_from_js(js_text)
        source = "rates.js"
        logger.info(f"rates.js fetch successful: {len(all_rates)} rates found")
    except _RejectedRates:
        raise  # the browser would show these months without their markers
    except Exception as e:
        logger.warning(f"rates.js fetch failed: {e}. Falling back to Playwright...")
    
    # Strategy 2: Playwright fallback (if rates.js failed)
    if not all_rates:
        logger.info("Attempting Playwright page scrape...")
        body_text, debug_log = await _scrape_raw()
        all_rates = _extract_rate_table(body_text) or _extract_rates(body_text)
        tariffs = _extract_tariffs(body_text)
        source = "playwright"
    
    return all_rates, tariffs, source


async def _do_scrape_and_cache() -> Dict[str, Any]:
    """Perform scrape and update cache with validation.

    Strategy (Option C):
    1. Try rates.js direct fetch (fast, authoritative, no browser)
    2. Fallback to Playwright page scrape
    3. If both fail or validation fails, keep previous cache
    """
    global _retry_state
    
    logger.info("Starting scrape...")
    scrape_start = datetime.now()
    
    try:
        all_rates, tariffs, source = await _within_time_limit(_fetch_and_parse())
        
        if not all_rates:
            raise ValueError("All scrape strategies failed: no rates extracted")
        
        # Measure scrape duration
        scrape_duration = (datetime.now() - scrape_start).total_seconds()
        _retry_state["last_scrape_duration"] = scrape_duration
        _retry_state["rates_found_count"] = len(all_rates)
        
        # Validate the scraped data
        is_valid, validation_msg = _validate_rates(all_rates)
        
        if not is_valid:
            raise ValueError(f"Scrape validation failed ({source}): {validation_msg}")
        
        now = datetime.now()
        
        cache_data = {
            "last_scraped": now.isoformat(),
            "source": source,
            "all_rates": all_rates,
            "tariffs": tariffs,
            "current_rate": _build_current_rate(all_rates, now),
        }
        
        _save_cache(cache_data)
        
        # Update success metrics
        _retry_state["consecutive_failures"] = 0
        _retry_state["last_success"] = now
        
        logger.info("Scrape complete in %.2fs (source: %s). Found %d rates. Current rate: %.4f RM/kWh for %s", 
                   scrape_duration, source, len(all_rates), cache_data["current_rate"]["afa_rate"],
                   cache_data["current_rate"]["period"])
        
        return cache_data
        
    except Exception as e:
        scrape_duration = (datetime.now() - scrape_start).total_seconds()
        _retry_state["last_scrape_duration"] = scrape_duration
        _retry_state["consecutive_failures"] += 1
        logger.error("Scrape failed after %.2fs: %r", scrape_duration, e)
        
        # Keep old cache if scrape fails
        if _cache:
            logger.warning("Keeping old cache due to scrape failure")
            return _cache
        else:
            raise


async def _fetch_rates_js() -> str:
    """Fetch rates.js content directly from TNB website.

    Two-stage fetch:
    1. Fetch index.html to discover the precise rates.js URL (with version query param)
    2. Fetch rates.js using the discovered URL

    Falls back to unversioned URL if version extraction fails.

    Returns:
        Raw JavaScript text content of rates.js
    """
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        # Stage 1: Discover versioned URL from index.html
        rates_url = RATES_JS_BASE
        try:
            async with session.get(INDEX_URL) as resp:
                resp.raise_for_status()
                html = await resp.text()
            match = re.search(r'src="js/rates\.js\?v=([\d.]+)"', html)
            if match:
                rates_url = f"{RATES_JS_BASE}?v={match.group(1)}"
                logger.info(f"Discovered rates.js URL with version v{match.group(1)}")
            else:
                logger.info("No version param found in index.html, using unversioned URL")
        except Exception as e:
            logger.warning(f"Failed to fetch index.html for version discovery: {e}. Using unversioned URL.")
        
        # Stage 2: Fetch rates.js
        async with session.get(rates_url) as resp:
            resp.raise_for_status()
            text = await resp.text()
            logger.info(f"Fetched {len(text)} bytes from {rates_url}")
            return text


class _RejectedRates(ValueError):
    """rates.js was read, but which months are confirmed cannot be told."""


# Strings are matched too, so that "//" inside one does not start a comment.
_JS_TOKEN = re.compile(
    r""" "(?:\\.|[^"\\\n])*" | '(?:\\.|[^'\\\n])*' | `(?:\\.|[^`\\])*`
    | (?P<comment> //[^\n]* | /\*.*?(?:\*/|\Z) )""",
    re.VERBOSE | re.DOTALL,
)


def _split_comments(js_text: str) -> Tuple[str, List[Tuple[int, str]]]:
    """Separate JavaScript comments from the code.

    Returns:
        The text with comments blanked out (same length and line breaks), and
        each comment as (offset, text without its delimiters).
    """
    comments: List[Tuple[int, str]] = []

    def blank(match: "re.Match") -> str:
        comment = match.group("comment")
        if comment is None:
            return match.group(0)
        body = comment[2:]
        if comment.startswith("/*") and body.endswith("*/"):
            body = body[:-2]
        comments.append((match.start(), body.strip()))
        return re.sub(r"[^\n]", " ", comment)

    return _JS_TOKEN.sub(blank, js_text), comments


def _parse_fuel_by_month(js_text: str) -> List[Dict[str, Any]]:
    """Parse FUEL_BY_MONTH object from rates.js.

    Handles format:
        const FUEL_BY_MONTH = {
          "2025-07": -0.0,
          "2026-07": +0.0359,
          ...
        };

    Sign convention: passes rates.js value AS-IS.
    - Negative = rebate (reduces bill)
    - Positive = surcharge (increases bill)
    Integration uses: afa = import_total * afa_rate
    So signed values work correctly with the integration.

    A month is confirmed when its line has no comment, or only
    "update-monthly"; any other comment makes it a forecast. Commented-out
    entries are ignored.

    Returns:
        List of rate dicts with year, start_month, end_month, rate_rm, rate_sen, period
    """
    code, comments = _split_comments(js_text)
    
    # Extract the FUEL_BY_MONTH block using balanced brace matching
    start_match = re.search(r'const\s+FUEL_BY_MONTH\s*=\s*\{', code)
    if not start_match:
        raise ValueError("FUEL_BY_MONTH not found in rates.js")
    
    block_start = start_match.end()
    depth = 1
    block_end = block_start
    for i, c in enumerate(code[block_start:]):
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                block_end = block_start + i
                break
    
    # Parse each "YYYY-MM": value entry
    entry = re.compile(r'"(\d{4})-(\d{2})"\s*:\s*([+-]?\d+\.?\d*)')
    entries = list(entry.finditer(code, block_start, block_end))
    
    if not entries:
        raise ValueError("No FUEL_BY_MONTH entries found in rates.js")
    
    def line_of(offset: int) -> int:
        return code.count("\n", 0, offset)
    
    entry_lines = {line_of(m.start()) for m in entries}
    # A commented-out line: an entry, then at most a comma and a comment.
    entry_only = re.compile(entry.pattern + r'\s*,?\s*(?://.*)?')
    marked = set()  # lines whose comment leaves their entries unconfirmed
    for offset, text in comments:
        if not block_start <= offset < block_end:
            continue
        line = line_of(offset)
        if line in entry_lines:
            if "".join(text.lower().split()) not in ("", "update-monthly", "*update-monthly"):
                marked.add(line)
        # A comment about forecasts on its own line could cover the entries
        # below it, which would then pass as confirmed. A commented-out entry
        # is just ignored.
        elif any(
            "forecast" in part.lower() and not entry_only.fullmatch(part.strip())
            for part in text.splitlines()
        ):
            raise _RejectedRates(f"Unclear forecast comment: {text[:80]!r}")
    
    month_names = {
        1: "Januari", 2: "Februari", 3: "Mac", 4: "April",
        5: "Mei", 6: "Jun", 7: "Julai", 8: "Ogos",
        9: "September", 10: "Oktober", 11: "November", 12: "Disember",
    }
    
    results = []
    for match in entries:
        year_str, month_str, rate_str = match.groups()
        year = int(year_str)
        month = int(month_str)
        rate_rm = float(rate_str)
        rate_sen = round(rate_rm * 100, 4)
        
        results.append({
            "period": f"{month_names[month]} {year}",
            "rate_sen": rate_sen,
            "rate_rm": rate_rm,
            "start_month": month,
            "end_month": month,
            "year": year,
            "forecast": line_of(match.start()) in marked,
        })
    
    logger.info(f"Parsed {len(results)} AFA rates from FUEL_BY_MONTH")
    return results


def _extract_js_const(js_text: str, name: str) -> Optional[str]:
    """Extract a JavaScript const block by name with balanced brace matching.

    Args:
        js_text: Full JavaScript source text
        name: Constant name (e.g., 'DOMESTIC', 'DOMESTIC_TOU')

    Returns:
        The block content (including braces), or None if not found
    """
    pattern = r'const\s+' + re.escape(name) + r'\s*=\s*(\{)'
    match = re.search(pattern, js_text)
    if not match:
        return None
    
    start = match.start(1)
    depth = 0
    for i, c in enumerate(js_text[start:]):
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return js_text[start:start + i + 1]
    return None


def _extract_tariffs_from_js(js_text: str) -> Dict[str, Any]:
    """Extract tariff components from rates.js constants.

    Parses DOMESTIC, DOMESTIC_TOU, and related const blocks
    to extract generation rates, capacity, network, retailing, and ICT tiers.

    Returns same structure as _extract_tariffs() for API consistency:
    {
      "non_tou": { "tier1": {"generation": ...}, "tier2": {...}, "threshold_kwh": 1500 },
      "tou": { "tier1": {...}, "tier2": {...}, "threshold_kwh": 1500 },
      "shared": { "capacity": ..., "network": ..., "retailing": ... },
      "ict_tiers": [ ... ]
    }
    """
    result: Dict[str, Any] = {}
    js_text = _split_comments(js_text)[0]
    
    def _search_float(block: Optional[str], pattern: str, default: float = 0.0) -> float:
        """Search for a float value in a JS block using regex."""
        if block is None:
            return default
        match = re.search(pattern, block)
        if match:
            return float(match.group(1))
        return default
    
    def _parse_ict_tiers(block: Optional[str]) -> List[Dict[str, Any]]:
        """Parse INCENTIVE_TIERS array from JS block."""
        tiers = []
        if block is None:
            return tiers
        # Match pattern: { max: 200, rate: -0.25 }, { max: 250, rate: -0.245 }, ...
        pattern = r'\{\s*max\s*:\s*(\d+)\s*,\s*rate\s*:\s*([+-]?\d+\.?\d*)\s*\}'
        for match in re.finditer(pattern, block):
            max_val = int(match.group(1))
            rate_val = float(match.group(2))
            # Calculate min_kwh from previous tier's max
            prev_max = tiers[-1]["max_kwh"] if tiers else 0
            tiers.append({
                "min_kwh": prev_max + 1 if tiers else 1,
                "max_kwh": max_val,
                "rate_sen": rate_val * 100,
                "rate_rm": rate_val,
            })
        return tiers
    
    # Extract JS const blocks
    domestic = _extract_js_const(js_text, "DOMESTIC")
    domestic_tou = _extract_js_const(js_text, "DOMESTIC_TOU")
    
    # === Non-ToU from DOMESTIC ===
    non_tou = {}
    if domestic:
        tier1_gen = _search_float(domestic, r'tier1\s*:\s*\{[^}]*?energy\s*:\s*([\d.]+)')
        tier2_gen = _search_float(domestic, r'tier2\s*:\s*\{[^}]*?energy\s*:\s*([\d.]+)')
        if tier1_gen:
            non_tou["tier1"] = {"generation": tier1_gen}
            non_tou["tier2"] = {"generation": tier2_gen if tier2_gen else tier1_gen}
            high_usage = int(_search_float(domestic, r'HIGH_USAGE_THRESHOLD\s*:\s*(\d+)', 1500))
            non_tou["threshold_kwh"] = high_usage
            non_tou["note"] = f"tier1 for ≤{high_usage} kWh, tier2 for >{high_usage} kWh"
    if non_tou:
        result["non_tou"] = non_tou
    
    # === ToU from DOMESTIC_TOU ===
    tou = {}
    if domestic_tou:
        t1_peak = _search_float(domestic_tou, r'tier1\s*:\s*\{[^}]*?energyChargePeak\s*:\s*([\d.]+)')
        t1_offpeak = _search_float(domestic_tou, r'tier1\s*:\s*\{[^}]*?energyChargeOffPeak\s*:\s*([\d.]+)')
        t2_peak = _search_float(domestic_tou, r'tier2\s*:\s*\{[^}]*?energyChargePeak\s*:\s*([\d.]+)')
        t2_offpeak = _search_float(domestic_tou, r'tier2\s*:\s*\{[^}]*?energyChargeOffPeak\s*:\s*([\d.]+)')
        if t1_peak and t1_offpeak:
            tou["tier1"] = {
                "generation_peak": t1_peak,
                "generation_offpeak": t1_offpeak,
            }
            tou["tier2"] = {
                "generation_peak": t2_peak if t2_peak else t1_peak,
                "generation_offpeak": t2_offpeak if t2_offpeak else t1_offpeak,
            }
            tou["threshold_kwh"] = 1500
            tou["note"] = "tier1 for <1500 kWh, tier2 for ≥1500 kWh"
    if tou:
        result["tou"] = tou
    
    # === Shared rates from DOMESTIC ===
    shared = {}
    if domestic:
        cap = _search_float(domestic, r'tier1\s*:\s*\{[^}]*?capacity\s*:\s*([\d.]+)')
        netw = _search_float(domestic, r'tier1\s*:\s*\{[^}]*?network\s*:\s*([\d.]+)')
        retail = _search_float(domestic, r'RETAIL_CHARGE_AMOUNT\s*:\s*([\d.]+)')
        if cap:
            shared["capacity"] = cap
        if netw:
            shared["network"] = netw
        if retail:
            shared["retailing"] = retail
    if shared:
        result["shared"] = shared
    
    # === Threshold for AFA, retail charge and service tax (dated by TNB) ===
    protection = _extract_js_const(js_text, "DOMESTIC_PROTECTION")
    if protection:
        base = _search_float(protection, r'BASE_THRESHOLD\s*:\s*(\d+)')
        expanded = _search_float(protection, r'EXPANDED_THRESHOLD\s*:\s*(\d+)')
        start = re.search(r'START_DATE\s*:\s*"([\d-]+)"', protection)
        end = re.search(r'END_DATE\s*:\s*"([\d-]+)"', protection)
        if base and expanded and start and end:
            result["protection"] = {
                "base_threshold_kwh": int(base),
                "expanded_threshold_kwh": int(expanded),
                "expanded_start": start.group(1),
                "expanded_end": end.group(1),
            }
    
    # === ICT Tiers from DOMESTIC ===
    if domestic:
        ict = _parse_ict_tiers(domestic)
        if ict:
            result["ict_tiers"] = ict
    
    return result


def _has_confirmed_rate(all_rates: List[Dict], now: datetime) -> bool:
    """Return True if a confirmed (non-forecast) rate covers the current month."""
    return any(
        r["year"] == now.year
        and r["start_month"] <= now.month <= r["end_month"]
        and not r.get("forecast")
        for r in all_rates
    )


def _select_current_rate(all_rates: List[Dict], now: datetime) -> Dict[str, Any]:
    """Select the confirmed rate for this month, or the latest confirmed one before it.

    Forecasts and future months are never returned as the current rate.
    """
    confirmed = [
        r for r in all_rates
        if not r.get("forecast") and (r["year"], r["start_month"]) <= (now.year, now.month)
    ]
    if not confirmed:
        raise ValueError("No confirmed AFA rate for this month or earlier")
    return max(confirmed, key=lambda r: (r["year"], r["end_month"]))


def _build_current_rate(all_rates: List[Dict], now: datetime) -> Dict[str, Any]:
    """Build the current_rate payload.

    afa_rate is signed: negative=rebate, positive=surcharge.
    """
    current = _select_current_rate(all_rates, now)
    return {
        "afa_rate": current["rate_rm"],
        "afa_rate_raw": current["rate_rm"],
        "effective_date": f"{current['year']:04d}-{current['start_month']:02d}-01",
        "period": current["period"],
        "rate_sen": current["rate_sen"],
        # False while TNB has not confirmed this month's rate yet
        "confirmed_for_month": _has_confirmed_rate(all_rates, now),
    }


def _live_current_rate() -> Optional[Dict[str, Any]]:
    """Pick the current rate at request time, so it is right after a month change."""
    try:
        return _build_current_rate(_cache.get("all_rates", []), datetime.now())
    except ValueError:
        return _cache.get("current_rate")


def _extract_tariffs(text: str) -> Dict[str, Any]:
    """Extract all tariff components from the TNB page text.

    Parses:
    1. Non-ToU rates (Caj Tenaga without puncak/luar puncak)
    2. ToU rates (Caj Tenaga with puncak/luar puncak)
    3. Capacity and Network (shared across all)
    4. Retailing charge (Caj Peruncitan)
    5. ICT tiers (Insentif Cekap Tenaga)

    Returns a comprehensive dict in RM/kWh (or RM for fixed charges):
    {
      "non_tou": {
        "tier1": {"generation": 0.2703, "capacity": 0.0455, "network": 0.1285},
        "tier2": {"generation": 0.3703, ...},
        "threshold_kwh": 1500
      },
      "tou": {
        "tier1": {"generation_peak": 0.2852, "generation_offpeak": 0.2443, ...},
        "tier2": {"generation_peak": 0.3852, "generation_offpeak": 0.3443, ...},
        "threshold_kwh": 1500
      },
      "shared": {
        "capacity": 0.0455,
        "network": 0.1285,
        "retailing": 10.00
      },
      "ict_tiers": [
        {"min_kwh": 1, "max_kwh": 200, "rate": -0.25},
        ...
      ]
    }
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    def sen_to_rm(val: float) -> float:
        return round(val / 100.0, 6)

    def parse_last_number(line: str) -> Optional[float]:
        """Extract the last numeric value from a line."""
        # Handle tabs or multiple spaces as delimiters
        parts = [p.strip() for p in re.split(r'[\t]+', line) if p.strip()]
        if not parts:
            return None
        try:
            # Try to parse the last part as a number
            return float(parts[-1].replace(',', ''))
        except ValueError:
            return None

    # Storage for parsed values
    non_tou_gen: List[float] = []  # Non-ToU generation rates
    tou_peak: List[float] = []     # ToU peak rates
    tou_offpeak: List[float] = []  # ToU off-peak rates
    capacity_vals: List[float] = []
    network_vals: List[float] = []
    retailing_vals: List[float] = []
    ict_tiers: List[Dict[str, Any]] = []

    for line in lines:
        lower = line.lower()

        # === Non-ToU Generation ===
        # "Caj Tenaga - Untuk semua kWj" (without puncak/luar puncak)
        if "caj tenaga - untuk semua kwj" in lower and "puncak" not in lower:
            val = parse_last_number(line)
            if val is not None:
                non_tou_gen.append(val)

        # === ToU Peak ===
        # "Caj Tenaga - Untuk semua kWj semasa tempoh puncak"
        elif "caj tenaga" in lower and "tempoh puncak" in lower and "luar" not in lower:
            val = parse_last_number(line)
            if val is not None:
                tou_peak.append(val)

        # === ToU Off-Peak ===
        # "Caj Tenaga - Untuk semua kWj semasa tempoh luar puncak"
        elif "caj tenaga" in lower and "luar puncak" in lower:
            val = parse_last_number(line)
            if val is not None:
                tou_offpeak.append(val)

        # === Capacity ===
        elif "caj kapasiti - untuk semua kwj" in lower:
            val = parse_last_number(line)
            if val is not None:
                capacity_vals.append(val)

        # === Network ===
        elif "caj rangkaian - untuk semua kwj" in lower:
            val = parse_last_number(line)
            if val is not None:
                network_vals.append(val)

        # === Retailing ===
        elif "caj peruncitan" in lower and "rm/bulan" in lower:
            val = parse_last_number(line)
            if val is not None:
                retailing_vals.append(val)

        # === ICT Tiers ===
        # Pattern: "1 - 200 sen/kWj -25.0" or "901 - 1,000 sen/kWj -0.5"
        elif "sen/kwj" in lower and re.search(r'\d+\s*-\s*[\d,]+', line):
            # Check if this is an ICT tier (has negative rate or is in ICT section)
            range_match = re.search(r'(\d+)\s*-\s*([\d,]+)', line)
            rate_match = re.search(r'(-?\d+\.?\d*)\s*$', line.strip())
            if range_match and rate_match:
                min_kwh = int(range_match.group(1))
                max_kwh = int(range_match.group(2).replace(',', ''))
                rate_sen = float(rate_match.group(1))
                # ICT rates are typically negative (rebates)
                if rate_sen <= 0 or min_kwh >= 1:
                    ict_tiers.append({
                        "min_kwh": min_kwh,
                        "max_kwh": max_kwh,
                        "rate_sen": rate_sen,
                        "rate_rm": sen_to_rm(rate_sen),
                    })

    # Build result dict
    result: Dict[str, Any] = {}

    # === Non-ToU ===
    if non_tou_gen:
        non_tou_sorted = sorted(set(non_tou_gen))
        tier1_gen = non_tou_sorted[0]
        tier2_gen = non_tou_sorted[1] if len(non_tou_sorted) > 1 else tier1_gen
        result["non_tou"] = {
            "tier1": {
                "generation": sen_to_rm(tier1_gen),
            },
            "tier2": {
                "generation": sen_to_rm(tier2_gen),
            },
            "threshold_kwh": 1500,  # Energy charge steps up above 1,500 kWh
            "note": "tier1 for ≤1500 kWh, tier2 for >1500 kWh",
        }

    # === ToU ===
    if tou_peak and tou_offpeak:
        peak_sorted = sorted(set(tou_peak))
        offpeak_sorted = sorted(set(tou_offpeak))
        result["tou"] = {
            "tier1": {
                "generation_peak": sen_to_rm(peak_sorted[0]),
                "generation_offpeak": sen_to_rm(offpeak_sorted[0]),
            },
            "tier2": {
                "generation_peak": sen_to_rm(peak_sorted[1]) if len(peak_sorted) > 1 else sen_to_rm(peak_sorted[0]),
                "generation_offpeak": sen_to_rm(offpeak_sorted[1]) if len(offpeak_sorted) > 1 else sen_to_rm(offpeak_sorted[0]),
            },
            "threshold_kwh": 1500,  # From integration: uses different rates above 1500
            "note": "tier1 for <1500 kWh, tier2 for ≥1500 kWh",
        }

    # === Shared rates ===
    shared: Dict[str, Any] = {}
    if capacity_vals:
        shared["capacity"] = sen_to_rm(capacity_vals[0])
    if network_vals:
        shared["network"] = sen_to_rm(network_vals[0])
    if retailing_vals:
        shared["retailing"] = retailing_vals[0]  # Already in RM
    if shared:
        result["shared"] = shared

    # === ICT Tiers ===
    if ict_tiers:
        # Sort by min_kwh and deduplicate
        seen = set()
        unique_tiers = []
        for tier in sorted(ict_tiers, key=lambda x: x["min_kwh"]):
            key = (tier["min_kwh"], tier["max_kwh"])
            if key not in seen:
                seen.add(key)
                unique_tiers.append(tier)
        result["ict_tiers"] = unique_tiers

    return result


# Background startup scrape task reference (non-blocking)
_startup_scrape_task: Optional[asyncio.Task] = None


async def _run_startup_scrape():
    """Run a scrape on startup in the background.
    
    Non-blocking: server starts immediately, cache populates asynchronously.
    If cache already has data, it serves stale data until refresh completes.
    """
    try:
        if not _cache or "last_scraped" not in _cache:
            logger.info("No cache found, scraping in background...")
        else:
            should, reason = _check_need_scrape()
            if should:
                logger.info(f"Cache check: {reason}. Refreshing in background...")
            else:
                logger.info(f"Cache is fresh ({reason}), skipping startup scrape")
                return
        
        await _scrape_if_allowed()
    except Exception as e:
        logger.error("Startup background scrape failed: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown logic."""
    global _scheduler_task, _startup_scrape_task
    
    # Load existing cache (instant — file read, no network)
    _load_cache()
    _seed_fetch_limit()
    
    # Launch non-blocking startup scrape (server starts immediately)
    _startup_scrape_task = asyncio.create_task(_run_startup_scrape())
    
    # Start background daily scheduler
    _scheduler_task = asyncio.create_task(_scheduled_scraper())
    logger.info("Background scheduler started. Server ready — cache loading in background.")
    
    yield
    
    # Shutdown
    if _startup_scrape_task and not _startup_scrape_task.done():
        _startup_scrape_task.cancel()
    if _scheduler_task:
        _scheduler_task.cancel()
        try:
            await _scheduler_task
        except asyncio.CancelledError:
            pass
    logger.info("Scraper shutdown complete")


app = FastAPI(
    title="TNB AFA Rate Scraper",
    description="Scrapes myTNB tariff page for AFA rates with smart caching and validation. Dual-strategy: rates.js direct fetch (primary) + Playwright (fallback).",
    version="3.1.1",
    lifespan=lifespan,
)


@app.get("/")
async def root() -> Dict[str, Any]:
    """Health check with cache status."""
    return {
        "status": "ok",
        "service": "TNB AFA Rate Scraper",
        "version": "3.1.1",
        "cache_loaded": bool(_cache),
        "last_scraped": _cache.get("last_scraped"),
        "source": _cache.get("source"),
    }


@app.get("/health")
async def health_check() -> Dict[str, Any]:
    """
    Detailed health status for monitoring.
    
    Returns comprehensive status including:
    - Current month rate availability
    - Future months in cache
    - Scrape metrics
    - Retry state
    """
    now = datetime.now()
    
    # Check current month rate
    current_month_exists = False
    future_months_count = 0
    current_month_rate = None
    
    if _cache and "all_rates" in _cache:
        for r in _cache["all_rates"]:
            if r["year"] == now.year and r["start_month"] == now.month and not r.get("forecast"):
                current_month_exists = True
                current_month_rate = r["rate_sen"]
            
            rate_date = datetime(r["year"], r["start_month"], 1)
            if rate_date >= now:
                future_months_count += 1
    
    # Calculate time since last scrape
    last_scraped_str = _cache.get("last_scraped") if _cache else None
    hours_since_scrape = None
    if last_scraped_str:
        try:
            last_scraped = datetime.fromisoformat(last_scraped_str)
            hours_since_scrape = (now - last_scraped).total_seconds() / 3600
        except Exception:
            pass
    
    # Calculate time since last success
    hours_since_success = None
    if _retry_state.get("last_success"):
        hours_since_success = (now - _retry_state["last_success"]).total_seconds() / 3600
    
    # Determine overall health status
    if not current_month_exists:
        status = "critical"
        message = "Missing current month rate"
    elif _retry_state["consecutive_failures"] >= 3:
        status = "warning"
        message = f"{_retry_state['consecutive_failures']} consecutive scrape failures"
    elif future_months_count < 2:
        status = "warning"
        message = f"Only {future_months_count} future months in cache"
    else:
        status = "healthy"
        message = "All systems operational"
    
    return {
        "status": status,
        "message": message,
        "current_month": {
            "exists": current_month_exists,
            "rate_sen": current_month_rate,
            "year": now.year,
            "month": now.month,
        },
        "cache": {
            "loaded": bool(_cache),
            "source": _cache.get("source"),
            "total_rates": len(_cache.get("all_rates", [])),
            "future_months": future_months_count,
            "last_scraped": last_scraped_str,
            "hours_since_scrape": round(hours_since_scrape, 1) if hours_since_scrape else None,
        },
        "scraper_metrics": {
            "consecutive_failures": _retry_state["consecutive_failures"],
            "last_success": _retry_state["last_success"].isoformat() if _retry_state["last_success"] else None,
            "hours_since_success": round(hours_since_success, 1) if hours_since_success else None,
            "last_scrape_duration_sec": round(_retry_state["last_scrape_duration"], 2),
            "rates_found_last_scrape": _retry_state["rates_found_count"],
            "last_source": _cache.get("source"),
        },
        "next_scheduled_scrape": {
            "hour": 6,
            "description": "Every day from 6am (skips if already scraped since 6am)",
        },
    }


async def _scrape_raw() -> Tuple[str, List[str]]:
    """Use Playwright to get the full page text for parsing.
    
    Returns:
        Tuple of (body_text, debug_log)
    """
    debug_log: List[str] = []
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        page.set_default_timeout(2000)  # Hidden elements would otherwise block each click for 30s
        try:
            # TNB's page replaces itself with an error when style.css is missing (404),
            # so hand it an empty stylesheet instead.
            await page.route(
                re.compile(r"/tariff/style\.css"),
                lambda route: route.fulfill(status=200, content_type="text/css", body=""),
            )
            debug_log.append("Navigating to page...")
            await page.goto(AFA_URL, wait_until="load", timeout=40000)
            debug_log.append("Page loaded, waiting for JS...")

            # Give the page some time for JS to render
            await page.wait_for_timeout(3000)
            
            # The rate table is usually visible already, so no clicking is needed
            body_text = await page.inner_text("body")
            if _extract_rate_table(body_text):
                debug_log.append("Rate table visible without clicking")
                return body_text, debug_log
            
            # Strategy 1: Try clicking accordion items by common patterns
            # The AFA section is typically in an accordion/card that needs clicking
            accordion_selectors = [
                # Common accordion patterns
                ".accordion-item:has-text('Mekanisme Pelarasan')",
                ".accordion-item:has-text('AFA')",
                ".card:has-text('Mekanisme Pelarasan')",
                ".card:has-text('AFA')",
                "[data-toggle='collapse']:has-text('Mekanisme')",
                "button:has-text('Mekanisme Pelarasan')",
                "a:has-text('Mekanisme Pelarasan')",
                # Try clicking any element with AFA text
                "*:has-text('Mekanisme Pelarasan Kos Bahan Api Secara Automatik')",
            ]
            
            for selector in accordion_selectors:
                try:
                    locator = page.locator(selector)
                    count = await locator.count()
                    if count > 0:
                        debug_log.append(f"Found {count} elements for: {selector}")
                        await locator.first.click()
                        await page.wait_for_timeout(1500)
                        debug_log.append(f"Clicked: {selector}")
                        break
                except Exception as e:
                    debug_log.append(f"Selector failed {selector}: {str(e)[:50]}")

            # Strategy 2: Try clicking by visible text (broader search)
            text_patterns = [
                "Mekanisme Pelarasan Kos Bahan Api Secara Automatik",
                "Mekanisme Pelarasan Kos Bahan Api",
                "Automatic Fuel Adjustment",
            ]
            
            for text in text_patterns:
                try:
                    locator = page.get_by_text(text, exact=False)
                    count = await locator.count()
                    if count > 0:
                        debug_log.append(f"Found {count} elements with text: '{text}'")
                        # Try clicking each match
                        for i in range(min(count, 3)):
                            try:
                                await locator.nth(i).click()
                                await page.wait_for_timeout(1000)
                                debug_log.append(f"Clicked text match #{i+1}")
                            except Exception:
                                pass
                except Exception as e:
                    debug_log.append(f"Text search failed '{text}': {str(e)[:50]}")
            
            # Strategy 3: Look for and click any collapsed/expandable sections
            try:
                # Click all accordion buttons/headers that might reveal content
                expandables = page.locator("[aria-expanded='false'], .collapsed, .accordion-button:not(.show)")
                count = await expandables.count()
                debug_log.append(f"Found {count} expandable elements")
                for i in range(min(count, 5)):
                    try:
                        await expandables.nth(i).click()
                        await page.wait_for_timeout(500)
                    except Exception:
                        pass
            except Exception as e:
                debug_log.append(f"Expandables search failed: {str(e)[:50]}")

            # Wait a bit more for any animations
            await page.wait_for_timeout(2000)

            body_text = await page.inner_text("body")
            debug_log.append(f"Scraped {len(body_text)} chars of text")
            
            return body_text, debug_log
        finally:
            await browser.close()


def _parse_month_year(s: str) -> Optional[Tuple[int, int]]:
    """Parse '1 – 30 November 2025' -> (11, 2025).

    Kept for backwards compatibility, but more advanced range parsing
    is handled by _parse_period below.
    """
    months = {
        "januari": 1,
        "january": 1,
        "februari": 2,
        "february": 2,
        "mac": 3,
        "march": 3,
        "april": 4,
        "mei": 5,
        "may": 5,
        "jun": 6,
        "june": 6,
        "julai": 7,
        "july": 7,
        "ogos": 8,
        "august": 8,
        "september": 9,
        "oktober": 10,
        "october": 10,
        "november": 11,
        "disember": 12,
        "december": 12,
    }
    lower = s.lower()
    year_match = re.search(r"(\d{4})", s)
    if not year_match:
        return None
    year = int(year_match.group(1))

    for name, num in months.items():
        if name in lower:
            return num, year
    return None


def _parse_period(s: str) -> Optional[Tuple[int, int, int]]:
    """Parse a period line into (start_month, end_month, year).

    Examples:
    - "1 – 30 November 2025" -> (11, 11, 2025)
    - "1 Julai – 30 September 2025" -> (7, 9, 2025)
    """
    months = {
        "januari": 1,
        "january": 1,
        "februari": 2,
        "february": 2,
        "mac": 3,
        "march": 3,
        "april": 4,
        "mei": 5,
        "may": 5,
        "jun": 6,
        "june": 6,
        "julai": 7,
        "july": 7,
        "ogos": 8,
        "august": 8,
        "september": 9,
        "oktober": 10,
        "october": 10,
        "november": 11,
        "disember": 12,
        "december": 12,
    }

    lower = s.lower()
    year_match = re.search(r"(\d{4})", s)
    if not year_match:
        return None
    year = int(year_match.group(1))

    # Find all month name occurrences with positions
    positions: List[Tuple[int, int]] = []
    for name, num in months.items():
        for match in re.finditer(name, lower):
            positions.append((match.start(), num))

    if not positions:
        return None

    positions.sort(key=lambda x: x[0])

    # Single month mentioned -> start=end
    if len(positions) == 1:
        month = positions[0][1]
        return month, month, year

    # Multiple months -> treat first as start, last as end
    start_month = positions[0][1]
    end_month = positions[-1][1]
    return start_month, end_month, year


def _extract_rate_table(text: str) -> List[Dict[str, Any]]:
    """Parse TNB's month-by-month table, using the rate charged to customers.

    A header row of "Mei 2026<tab>Jun 2026..." is followed by several rows. Only
    the "yang Dikenakan kepada Pengguna" row is what appears on a bill.
    """
    months = {
        "jan": 1, "feb": 2, "mac": 3, "mar": 3, "apr": 4, "mei": 5, "may": 5,
        "jun": 6, "jul": 7, "ogo": 8, "aug": 8, "sep": 9, "okt": 10, "oct": 10,
        "nov": 11, "dis": 12, "dec": 12,
    }
    results: Dict[Tuple[int, int], Dict[str, Any]] = {}
    header: List[Tuple[int, int, str]] = []
    for line in text.splitlines():
        found = [
            (int(year), months[name[:3].lower()], f"{name} {year}")
            for name, year in re.findall(r"([A-Za-z]{3,9})\s+(20\d{2})", line)
            if name[:3].lower() in months
        ]
        if len(found) >= 2 and "\t" in line:
            header = found
            continue
        lower = line.lower()
        if "dikenakan kepada pengguna" not in lower and "charged to customer" not in lower:
            continue
        values = re.findall(r"[+-]?\d+\.\d+", line)
        if not header or len(values) != len(header):
            continue
        for (year, month, period), value in zip(header, values):
            results[(year, month)] = {
                "period": period,
                "rate_sen": float(value),
                "rate_rm": round(float(value) / 100, 6),
                "start_month": month,
                "end_month": month,
                "year": year,
                "forecast": False,
            }
    return [results[key] for key in sorted(results)]


def _extract_rates(text: str) -> List[Dict[str, Any]]:
    """
    Extract rates & periods from body text.

    Handles both formats:
    - Period and rate on SAME line: "1 – 31 Januari 2026 -4.99 sen / kWj"
    - Period and rate on SEPARATE lines (legacy support)
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    results: List[Dict[str, Any]] = []

    # Pass 1: only consider lines in the main "Kadar Mekanisme..." table,
    # and ignore the "Unjuran 3-Bulan" forecast table below it.
    in_current_section = False

    for i, line in enumerate(lines):
        lower_line = line.lower()

        if "kadar mekanisme pelarasan kos bahan api secara automatik" in lower_line:
            in_current_section = True
            continue

        if "unjuran 3-bulan" in lower_line or "unjuran" in lower_line:
            in_current_section = False
            continue

        if not in_current_section:
            continue

        # Look for 'sen / kWj' or 'sen/kwj' in the line
        if "sen" in lower_line and "kw" in lower_line:
            # Skip if this is a header line (contains "Tempoh")
            if "tempoh" in lower_line:
                logger.debug(f"Skipping header line: {line}")
                continue
            
            # STRATEGY 1: Try parsing period and rate from SAME line
            period_info = _parse_period(line)
            rate_match = re.search(r"(-?\d+\.?\d*)\s*sen", line)
            
            if period_info and rate_match:
                start_month, end_month, year = period_info
                rate_sen = float(rate_match.group(1))
                
                # Extract clean period text (everything before the rate)
                period_text = line.split(str(rate_match.group(1)))[0].strip()
                # Remove trailing dashes/whitespace
                period_text = period_text.rstrip(" –-—\t")
                
                results.append({
                    "period": period_text if period_text else line.split("sen")[0].strip(),
                    "rate_sen": rate_sen,
                    "rate_rm": rate_sen / 100.0,
                    "start_month": start_month,
                    "end_month": end_month,
                    "year": year,
                })
                logger.debug(f"Parsed (same line): {year}-{start_month:02d} = {rate_sen} sen")
                continue
            
            # STRATEGY 2: Try parsing period from PREVIOUS line (legacy)
            period_line = lines[i - 1] if i > 0 else ""
            
            # Handle tab-separated columns (multiple periods & rates)
            period_cols = [p.strip() for p in period_line.split("\t") if p.strip()]
            rate_cols = [r.strip() for r in line.split("\t") if r.strip()]
            
            # If we have matching columns, parse each separately
            if len(period_cols) > 1 and len(rate_cols) == len(period_cols):
                for period_col, rate_col in zip(period_cols, rate_cols):
                    period_info = _parse_period(period_col)
                    rate_match = re.search(r"(-?\d+\.?\d*)", rate_col)
                    if period_info and rate_match:
                        start_month, end_month, year = period_info
                        rate_sen = float(rate_match.group(1))
                        results.append(
                            {
                                "period": period_col,
                                "rate_sen": rate_sen,
                                "rate_rm": rate_sen / 100.0,
                                "start_month": start_month,
                                "end_month": end_month,
                                "year": year,
                            }
                        )
                        logger.debug(f"Parsed (tab-separated): {year}-{start_month:02d} = {rate_sen} sen")
            else:
                # Fallback: parse as single line
                period_info = _parse_period(period_line)
                rate_match = re.search(r"(-?\d+\.?\d*)", line)
                if period_info and rate_match:
                    start_month, end_month, year = period_info
                    rate_sen = float(rate_match.group(1))
                    results.append(
                        {
                            "period": period_line,
                            "rate_sen": rate_sen,
                            "rate_rm": rate_sen / 100.0,
                            "start_month": start_month,
                            "end_month": end_month,
                            "year": year,
                        }
                    )
                    logger.debug(f"Parsed (separate lines): {year}-{start_month:02d} = {rate_sen} sen")

    # Pass 2: if we found nothing (maybe headings changed), fall back to
    # scanning the whole page like before.
    if not results:
        logger.warning("Pass 1 found nothing, trying full-page scan...")
        for i, line in enumerate(lines):
            lower_line = line.lower()
            if "sen" in lower_line and "kw" in lower_line:
                if "tempoh" in lower_line:
                    continue
                
                # Try same line first
                period_info = _parse_period(line)
                rate_match = re.search(r"(-?\d+\.?\d*)\s*sen", line)
                
                if period_info and rate_match:
                    start_month, end_month, year = period_info
                    rate_sen = float(rate_match.group(1))
                    period_text = line.split(str(rate_match.group(1)))[0].strip().rstrip(" –-—\t")
                    
                    results.append({
                        "period": period_text if period_text else line.split("sen")[0].strip(),
                        "rate_sen": rate_sen,
                        "rate_rm": rate_sen / 100.0,
                        "start_month": start_month,
                        "end_month": end_month,
                        "year": year,
                    })
                    continue
                
                # Legacy fallback
                period_line = lines[i - 1] if i > 0 else ""
                
                # Handle tab-separated columns
                period_cols = [p.strip() for p in period_line.split("\t") if p.strip()]
                rate_cols = [r.strip() for r in line.split("\t") if r.strip()]
                
                if len(period_cols) > 1 and len(rate_cols) == len(period_cols):
                    for period_col, rate_col in zip(period_cols, rate_cols):
                        period_info = _parse_period(period_col)
                        rate_match = re.search(r"(-?\d+\.?\d*)", rate_col)
                        if period_info and rate_match:
                            start_month, end_month, year = period_info
                            rate_sen = float(rate_match.group(1))
                            results.append(
                                {
                                    "period": period_col,
                                    "rate_sen": rate_sen,
                                    "rate_rm": rate_sen / 100.0,
                                    "start_month": start_month,
                                    "end_month": end_month,
                                    "year": year,
                                }
                            )
                else:
                    period_info = _parse_period(period_line)
                    rate_match = re.search(r"(-?\d+\.?\d*)", line)
                    if period_info and rate_match:
                        start_month, end_month, year = period_info
                        rate_sen = float(rate_match.group(1))
                        results.append(
                            {
                                "period": period_line,
                                "rate_sen": rate_sen,
                                "rate_rm": rate_sen / 100.0,
                                "start_month": start_month,
                                "end_month": end_month,
                                "year": year,
                            }
                        )
    
    # Filter out spurious entries with parentheses (e.g., "(1 Julai 2025)")
    # These are usually footnotes or historical references, not current AFA rates
    filtered_results = [r for r in results if "(" not in r["period"] and ")" not in r["period"]]
    
    # Deduplicate results (keep first occurrence)
    seen = set()
    unique_results = []
    for r in filtered_results:
        key = (r["year"], r["start_month"], r["end_month"])
        if key not in seen:
            seen.add(key)
            unique_results.append(r)
    
    logger.info(f"Extracted {len(unique_results)} AFA rates (filtered {len(results) - len(filtered_results)} spurious entries)")
    
    return unique_results


@app.get("/afa/simple")
async def get_afa_simple() -> Dict[str, Any]:
    """
    Return the AFA rate for the *current* month from cache (instant response).

    Response:
    {
      "afa_rate": -0.0891,
      "effective_date": "2025-11-01",
      "last_scraped": "2025-11-28T09:00:00"
    }

    Note: afa_rate is signed (negative=rebate, positive=surcharge).
    """
    current = _live_current_rate() if _cache else None
    if not current:
        raise HTTPException(
            status_code=503,
            detail="Cache not yet loaded. Server is still fetching data from TNB. Try again in a few seconds."
        )
    
    return {
        "afa_rate": current["afa_rate"],          # Signed (neg=rebate, pos=surcharge)
        "afa_rate_raw": current.get("afa_rate_raw", current["afa_rate"]),
        "effective_date": current["effective_date"],
        "period": current.get("period"),
        "confirmed_for_month": current.get("confirmed_for_month"),
        "last_scraped": _cache.get("last_scraped"),
        "source": _cache.get("source"),
    }


@app.get("/refresh")
async def refresh_all() -> Dict[str, Any]:
    """
    Re-scrape the TNB website and update cache.
    Use this if you need fresh data immediately.
    
    TNB is contacted at most once per 10 minutes. Otherwise, or if the scrape
    fails, the saved rates are returned with "status": "cached".
    
    Returns summary of refreshed data.
    """
    logger.info("Manual refresh triggered via /refresh")
    fetched = await _scrape_if_allowed()
    refreshed = fetched and _retry_state["consecutive_failures"] == 0
    wait = _seconds_until_fetch_allowed()
    current = _live_current_rate() if _cache else None
    if not current:
        raise HTTPException(
            status_code=503,
            detail=f"No rates are saved yet and TNB was contacted recently without saving any. Try again in {wait} seconds.",
        )
    
    reply = {
        "status": "refreshed" if refreshed else "cached",
        "source": _cache.get("source"),
        "afa_rate": current["afa_rate"],          # Signed
        "afa_rate_raw": current.get("afa_rate_raw"),
        "effective_date": current["effective_date"],
        "last_scraped": _cache.get("last_scraped"),
        "all_rates_count": len(_cache.get("all_rates", [])),
    }
    if not refreshed:
        reply["next_refresh_in_seconds"] = wait
    return reply


@app.get("/afa/all")
async def get_all_rates() -> Dict[str, Any]:
    """
    Return all cached AFA rates (current + upcoming months).
    """
    if not _cache or "all_rates" not in _cache:
        raise HTTPException(
            status_code=503,
            detail="Cache not yet loaded. Server is still fetching data from TNB. Try again in a few seconds."
        )
    
    return {
        "last_scraped": _cache.get("last_scraped"),
        "source": _cache.get("source"),
        "current_rate": _live_current_rate(),
        "all_rates": _cache.get("all_rates", []),
    }


@app.get("/complete")
async def get_complete_data() -> Dict[str, Any]:
    """
    Return complete cached tariff data (AFA + base rates + future ToU/ICT).
    
    This endpoint provides:
    - last_scraped: When data was fetched from TNB
    - current_rate: The AFA rate applicable for the current month
    - all_rates: All AFA rates with rate_rm (signed) and rate_rm_abs (always positive)
    - tariffs: Base tariff rates (generation/capacity/network)
    - metadata: Additional info about the data
    
    AFA rate_rm convention:
    - Negative = rebate (reduces bill)
    - Positive = surcharge (increases bill)
    """
    if not _cache or "all_rates" not in _cache:
        raise HTTPException(
            status_code=503,
            detail="Cache not yet loaded. Server is still fetching data from TNB. Try again in a few seconds."
        )
    
    # Enrich all_rates with absolute values for backward compat
    enriched_rates = []
    for rate in _cache.get("all_rates", []):
        enriched = rate.copy()
        enriched["rate_rm_abs"] = abs(rate.get("rate_rm", 0))
        enriched_rates.append(enriched)
    
    return {
        "last_scraped": _cache.get("last_scraped"),
        "source": _cache.get("source"),
        "current_rate": _live_current_rate(),
        "all_rates": enriched_rates,
        "tariffs": _cache.get("tariffs", {}),
        "metadata": {
            "source": "https://www.mytnb.com.my/tariff/js/rates.js (primary) | index.html (fallback)",
            "rates_count": len(enriched_rates),
            "note": "rate_rm is signed (negative=rebate, positive=surcharge); rate_rm_abs is always positive",
        },
    }


@app.get("/debug")
async def get_debug_data() -> Dict[str, Any]:
    """Debug endpoint - performs LIVE scrape (slow) to see raw data.
    
    Uses rates.js first, falls back to Playwright. Off unless AFA_DEBUG=1.
    Shares the lock and the 10 minute limit with /refresh.
    """
    if os.environ.get("AFA_DEBUG") != "1":
        raise HTTPException(status_code=404, detail="Not Found")
    async with _get_fetch_lock():
        wait = _seconds_until_fetch_allowed()
        if wait:
            raise HTTPException(
                status_code=429,
                detail=f"TNB was contacted recently. Try again in {wait} seconds.",
            )
        _retry_state["last_live_fetch"] = datetime.now()
        try:
            return await _within_time_limit(_debug_scrape())
        except asyncio.TimeoutError as e:
            raise HTTPException(status_code=504, detail=str(e))


async def _debug_scrape() -> Dict[str, Any]:
    """Scrape for /debug without saving anything."""
    now = datetime.now()
    source = "rates.js"
    all_rates = []
    tariffs = {}
    body_text = ""
    debug_log = []
    tariff_lines = []
    
    # Try rates.js first
    try:
        js_text = await _fetch_rates_js()
        all_rates = _parse_fuel_by_month(js_text)
        tariffs = _extract_tariffs_from_js(js_text)
    except Exception as e:
        source = "playwright"
        debug_log.append(f"rates.js failed: {e}")
        # Fallback to Playwright
        body_text, debug_log = await _scrape_raw()
        all_rates = _extract_rate_table(body_text) or _extract_rates(body_text)
        tariffs = _extract_tariffs(body_text)
        
        # Find lines containing tariff-related keywords
        for ln in body_text.splitlines():
            lower = ln.lower().strip()
            if any(kw in lower for kw in ["sen/kwj", "rm/kwj", "caj ", "kadar", "puncak", "luar puncak", "blok", "insentif"]):
                tariff_lines.append(ln.strip())
    
    return {
        "current_date": now.isoformat(),
        "source": source,
        "debug_log": debug_log,
        "afa_rates_found": all_rates,
        "tariffs_found": tariffs,
        "tariff_lines": tariff_lines[:100],
        "body_text_length": len(body_text),
        "body_text_full": body_text if source == "playwright" else "(rates.js source not included — use /debug?full=1 for full JS)",
    }
