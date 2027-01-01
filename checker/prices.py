"""Download daily prices, repair common data faults, and turn them into weekly returns in pounds."""
import json
import math
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?period1={}&period2={}&interval=1d&events=split"
PENCE = {"GBp", "GBX"}


def download(symbol, start, tries=4):
    """Return (currency, daily adjusted closes). Adjusted closes already allow for dividends and splits."""
    url = URL.format(urllib.parse.quote(symbol), int(pd.Timestamp(start).timestamp()), int(time.time()))
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=30) as response:
                result = json.load(response)["chart"]["result"][0]
            quote = result["indicators"]
            values = (quote.get("adjclose") or [{}])[0].get("adjclose") or quote["quote"][0]["close"]
            offset = result["meta"].get("gmtoffset", 0)
            days = pd.to_datetime(np.array(result["timestamp"]) + offset, unit="s").normalize()
            prices = pd.Series(values, index=days, dtype=float).dropna()
            return result["meta"]["currency"], prices[~prices.index.duplicated(keep="last")]
        except Exception as error:  # a missing symbol and a rate limit are both worth a retry
            last = error
            time.sleep(2 ** attempt)
    raise RuntimeError(f"{symbol}: {last}")


def download_all(symbols, start, workers=6):
    def one(symbol):
        try:
            return symbol, download(symbol, start)
        except RuntimeError as error:
            return symbol, error

    with ThreadPoolExecutor(workers) as pool:
        found = dict(pool.map(one, symbols))
    good = {s: v for s, v in found.items() if not isinstance(v, Exception)}
    return good, sorted(set(found) - set(good))


def clean(prices, steady=True):
    """Undo pounds/pence mix-ups, old share splits the source forgot, and one-day spikes that reverse."""
    prices = prices[prices > 0]
    if len(prices) < 3:
        return prices
    steps = np.diff(np.log(prices.values))
    unit = np.where(np.abs(np.abs(steps) - math.log(100)) < 0.4, np.sign(steps) * math.log(100), 0.0)
    prices = prices / np.exp(np.concatenate([[0.0], np.cumsum(unit)]))
    if steady:
        steps = np.diff(np.log(prices.values))
        spike = (np.abs(steps[:-1]) > 0.25) & (np.abs(steps[:-1] + steps[1:]) < 0.2 * np.abs(steps[:-1]))
        prices = prices[~np.concatenate([[False], spike, [False]])]
        # Real moves get this big (AMC rose fourfold on 27 January 2021, Vistry lost 75% on 30 November 2026),
        # so only jumps beyond that are treated as faults.
        steps = np.diff(np.log(prices.values))
        split = np.where((steps > math.log(4.2)) | (steps < -math.log(8)), steps, 0.0)
        prices = prices / np.exp(np.concatenate([[0.0], np.cumsum(split)]))
    return prices


def fix_currency_line(prices, dollars_per_pound):
    """London funds sometimes switch between dollar and pound quotes unannounced, which looks like a
    sudden jump of exactly the exchange rate. Only used for funds, which rarely move that much in a day."""
    if len(prices) < 60:
        return prices
    steps = np.diff(np.log(prices.values))
    rate = np.log(dollars_per_pound.reindex(prices.index, method="ffill").bfill().values[1:])
    usual = 1.4826 * np.median(np.abs(steps))
    switched = (np.abs(np.abs(steps) - rate) < 0.035) & (np.abs(steps) > 8 * usual) & (np.abs(steps) > 0.15)
    shift = np.where(switched, np.sign(steps) * rate, 0.0)
    return prices / np.exp(np.concatenate([[0.0], np.cumsum(shift)]))


def in_pounds(currency, prices, rates):
    if currency in PENCE or currency == "GBP":  # a constant factor of 100 does not change returns
        return prices
    rate = rates[currency].reindex(prices.index.union(rates[currency].index)).ffill().reindex(prices.index)
    return (prices * rate).dropna()


def rate_symbols(currencies):
    """Pounds per unit of each foreign currency."""
    return {c: f"{c}GBP=X" for c in sorted(set(currencies) - PENCE - {"GBP"})}


def weekly_returns(daily, grid, max_gap=10):
    """Simple returns between grid dates. A price older than max_gap days counts as missing, not as 'no change'."""
    joined = daily.reindex(daily.index.union(grid))
    stamps = pd.Series(joined.index, index=joined.index).where(joined.notna()).ffill()
    at = joined.ffill().reindex(grid)
    age = (pd.Series(grid, index=grid) - stamps.reindex(grid)).dt.days
    at[age > max_gap] = np.nan
    return at.pct_change(fill_method=None).iloc[1:]
