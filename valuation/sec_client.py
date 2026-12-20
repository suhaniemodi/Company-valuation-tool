"""Downloads data from SEC EDGAR's free public API, with a small local cache.

Two files are used:
  * https://www.sec.gov/files/company_tickers.json  -> maps ticker to CIK
    (the SEC's ID number for each company)
  * https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json
    -> every number the company has tagged in its filings
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import requests

from .config import PROJECT_ROOT, load_user_agent

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
CACHE_DIR = PROJECT_ROOT / ".cache"
CACHE_MAX_AGE_SECONDS = 24 * 60 * 60  # refresh once a day


class TickerNotFound(Exception):
    pass


class SecDownloadError(Exception):
    pass


def _get_json(url: str, cache_file: Path, user_agent: str | None) -> dict:
    if cache_file.exists() and time.time() - cache_file.stat().st_mtime < CACHE_MAX_AGE_SECONDS:
        with open(cache_file) as f:
            return json.load(f)

    headers = {"User-Agent": user_agent or load_user_agent(), "Accept-Encoding": "gzip, deflate"}
    try:
        resp = requests.get(url, headers=headers, timeout=30)
    except requests.RequestException as exc:
        raise SecDownloadError(f"Could not reach the SEC ({url}): {exc}") from exc
    if resp.status_code == 404:
        raise SecDownloadError(f"The SEC has no data at {url}")
    if resp.status_code != 200:
        raise SecDownloadError(f"The SEC returned HTTP {resp.status_code} for {url}")

    data = resp.json()
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_file, "w") as f:
        json.dump(data, f)
    return data


def lookup_cik(ticker: str, user_agent: str | None = None) -> tuple[int, str]:
    """Return (CIK, company name) for a ticker such as 'AAPL'."""
    ticker = ticker.strip().upper()
    data = _get_json(TICKERS_URL, CACHE_DIR / "company_tickers.json", user_agent)
    for row in data.values():
        if row["ticker"].upper() == ticker:
            return int(row["cik_str"]), row["title"]
    raise TickerNotFound(f"Ticker '{ticker}' was not found in the SEC's company list.")


def get_company_facts(cik: int, user_agent: str | None = None) -> dict:
    """Return the SEC 'company facts' JSON for a CIK."""
    url = FACTS_URL.format(cik=cik)
    return _get_json(url, CACHE_DIR / f"companyfacts_{cik:010d}.json", user_agent)
