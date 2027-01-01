"""Download free public data: SEC (accounts), Yahoo (share prices), FRED (lending costs).

Responses are cached on disk for a few hours so re-runs are quick and polite.
"""
from __future__ import annotations
import csv, io, json, os, time
from datetime import date, datetime, timezone
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"
# The SEC asks automated tools to say who they are. Set SEC_CONTACT to your own email.
CONTACT = os.environ.get("SEC_CONTACT") or "student-project contact-not-set"
SEC_HEADERS = {"User-Agent": f"default-risk-monitor ({CONTACT})"}
WEB_HEADERS = {"User-Agent": "Mozilla/5.0 (default-risk-monitor)"}
FRED_HEADERS: dict = {}  # FRED hangs up on unusual browser names, so use the library's default
_last: dict[str, float] = {}


def _get(url: str, headers: dict, name: str, max_age_h: float) -> str:
    path = CACHE / name
    if path.exists() and time.time() - path.stat().st_mtime < max_age_h * 3600:
        return path.read_text()
    host = url.split("/")[2]
    err = None
    for attempt in range(4):
        gap = 0.25 - (time.time() - _last.get(host, 0))  # at most 4 calls a second per site
        if gap > 0:
            time.sleep(gap)
        _last[host] = time.time()
        try:
            r = requests.get(url, headers=headers, timeout=40)
            if r.status_code == 200:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(r.text)
                return r.text
            err = f"HTTP {r.status_code}"
            if r.status_code == 404:
                break
        except requests.RequestException as e:
            err = type(e).__name__
        time.sleep(2 ** attempt)
    raise RuntimeError(f"Could not download {host} data for {name}: {err}")


def find_cik(ticker: str) -> int:
    """Look up a company's SEC number. Only needed when companies.csv leaves the cik column empty.

    This one SEC page refuses tools that do not give a contact email, so set SEC_CONTACT first.
    """
    raw = json.loads(_get("https://www.sec.gov/files/company_tickers.json", SEC_HEADERS, "tickers.json", 24 * 7))
    for v in raw.values():
        if v["ticker"] == ticker:
            return int(v["cik_str"])
    raise ValueError("not in the SEC's current company list")


def company_info(cik: int) -> dict:
    d = json.loads(_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", SEC_HEADERS, f"info/{cik}.json", 24 * 7))
    return {"name": d.get("name", ""), "sic": int(d.get("sic") or 0), "tickers": d.get("tickers") or []}


def company_facts(cik: int, max_age_h: float = 12) -> dict:
    """Every number the company has tagged in its SEC filings, with the date each was filed."""
    return json.loads(_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", SEC_HEADERS, f"facts/{cik}.json", max_age_h))


def yahoo_prices(ticker: str, years: int = 9) -> dict:
    """Daily closes (already adjusted for share splits) and the splits themselves."""
    end = int(time.time())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?period1={end - years * 31557600}"
           f"&period2={end}&interval=1d&events=split")
    res = json.loads(_get(url, WEB_HEADERS, f"prices/{ticker}.json", 3))["chart"]["result"][0]
    day = lambda ts: datetime.fromtimestamp(ts, timezone.utc).date()
    closes = {day(t): c for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]) if c}
    splits = [(day(s["date"]), s["numerator"] / s["denominator"])
              for s in (res.get("events", {}).get("splits", {}) or {}).values()]
    return {"closes": closes, "splits": sorted(splits)}


def saved_weekly_prices(path: Path) -> dict:
    """Weekly prices of failed companies, saved in the project because live sites drop them.

    `close` is the price as traded; `adjusted` also reflects splits and dividends. A jump in
    the ratio between them that is too big for a dividend marks a split.
    """
    rows = sorted(((date.fromisoformat(r["date"]), float(r["close"]), float(r["adjusted"]))
                   for r in csv.DictReader(path.open())), key=lambda r: r[0])
    splits = []
    for (d0, c0, a0), (d1, c1, a1) in zip(rows, rows[1:]):
        if min(c0, a0, c1, a1) <= 0:
            continue
        f = (a1 / c1) / (a0 / c0)
        if f > 1.4 or f < 0.7:
            splits.append((d1, f))
    closes = {}
    for d, c, _ in rows:
        for sd, f in splits:
            if sd > d:
                c /= f
        closes[d] = c
    return {"closes": closes, "splits": splits}


def fred(series: str) -> dict[date, float]:
    text = _get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}", FRED_HEADERS, f"fred/{series}.csv", 6)
    out = {}
    for row in list(csv.reader(io.StringIO(text)))[1:]:
        try:
            out[date.fromisoformat(row[0])] = float(row[1])
        except (ValueError, IndexError):
            pass  # FRED leaves holidays blank
    if not out:
        raise RuntimeError(f"FRED returned no numbers for {series}")
    return out


def rate_on(series: dict, d: date) -> float:
    """The one-year government interest rate on a day, as a fraction."""
    return series[max(k for k in series if k <= d)] / 100
