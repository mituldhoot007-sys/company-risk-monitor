"""Share prices for thousands of companies without annoying Yahoo.

Prices come 20 companies per request. Yahoo's prices are already adjusted for share splits, but the
SEC's share counts are not, so we also need the splits. Those need one request per company, so each
daily run refreshes only the companies checked longest ago. If a split happens in between, we spot it
because yesterday's price, as Yahoo reports it today, no longer matches what we saved yesterday.
"""
from __future__ import annotations
import json, time
from datetime import date, datetime, timezone
import requests
from . import sources

SPLITS = sources.ROOT / "data/splits.json"   # ticker -> [date checked, [[split date, factor], ...]]
LAST = sources.ROOT / "data/last_prices.json"  # ticker -> [date, close]
_s = requests.Session()
_day = lambda ts: datetime.fromtimestamp(ts, timezone.utc).date()


def yahoo_name(ticker: str) -> str:
    """Yahoo writes BRK.B as BRK-B, but keeps the dot in London tickers such as TSCO.L."""
    return ticker if ticker.endswith(".L") else ticker.replace(".", "-")


class Blocked(Exception):
    """Yahoo has had enough of us for now."""


def _ask(path: str, params: dict, gap: float, patience: int = 4) -> dict | None:
    for attempt in range(patience):
        time.sleep(gap)
        try:
            r = _s.get("https://query1.finance.yahoo.com/v8/finance/" + path, params=params,
                       headers=sources.WEB_HEADERS, timeout=40)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (400, 404, 422):
                return None
        except (requests.RequestException, ValueError):
            pass
        if attempt < patience - 1:
            time.sleep(20 * 2 ** attempt)
    raise Blocked


def closes(tickers: list[str]) -> dict[str, dict[date, float]]:
    """Two years of daily closes for every ticker we can get."""
    out: dict = {}
    names = {yahoo_name(t): t for t in tickers}
    asked = list(names)
    for i in range(0, len(asked), 20):
        try:
            got = _ask("spark", {"symbols": ",".join(asked[i:i + 20]), "range": "2y", "interval": "1d"}, 1.0) or {}
        except Blocked:
            print(f"Yahoo stopped answering after {i} companies")
            break
        for sym, d in got.items():
            if sym in names and d.get("timestamp") and d.get("close"):
                out[names[sym]] = {_day(t): c for t, c in zip(d["timestamp"], d["close"]) if c}
    return out


def _load(path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def _save(path, d: dict) -> None:
    path.write_text("{\n" + ",\n".join(f"{json.dumps(k)}:{json.dumps(d[k], separators=(',', ':'))}" for k in sorted(d)) + "\n}\n")


def refresh_splits(tickers: list[str], how_many: int, gap: float = 1.0) -> dict:
    """Re-check the `how_many` companies we have not looked at for longest."""
    book = _load(SPLITS)
    today = date.today().isoformat()
    queue = sorted(tickers, key=lambda t: book.get(t, [""])[0])[:how_many]
    for n, t in enumerate(queue):
        if book.get(t, [""])[0] == today:
            break
        try:
            d = _ask("chart/" + yahoo_name(t), {"range": "2y", "interval": "3mo", "events": "split"}, gap)
        except Blocked:
            print(f"Yahoo stopped answering after {n} split checks, will carry on tomorrow")
            break
        res = ((d or {}).get("chart", {}).get("result") or [{}])[0]
        found = (res.get("events") or {}).get("splits") or {}
        book[t] = [today, sorted([_day(s["date"]).isoformat(), s["numerator"] / s["denominator"]] for s in found.values())]
        if n % 100 == 99:
            _save(SPLITS, book)
    _save(SPLITS, book)
    return book


def spot_new_splits(prices: dict, book: dict) -> None:
    """Compare Yahoo's version of our last saved price with what we saved."""
    last = _load(LAST)
    for t, c in prices.items():
        if t in last:
            d, old = date.fromisoformat(last[t][0]), last[t][1]
            if d in c and old and not 0.7 < old / c[d] < 1.4:
                book.setdefault(t, ["", []])[1].append([max(c).isoformat(), old / c[d]])
                book[t][0] = ""  # look at it properly next time
                print("split spotted:", t)
        last[t] = [max(c).isoformat(), round(c[max(c)], 4)]
    _save(LAST, last)
    _save(SPLITS, book)
