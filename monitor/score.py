"""Turn three tests into one plain risk level.

The cut-offs were fixed BEFORE looking at any result: 1.81/2.99 are Altman's own, 1.5 is a common
lender warning line for interest cover, and 1.5/3 yearly swings are round numbers. Tuning them
on ten bankruptcies would only teach the model those ten.
"""
from __future__ import annotations
import math
from datetime import date, timedelta
from . import models
from .accounts import Accounts, accounts_asof

CUTS = {"market": (1.5, 3.0), "accounts": (1.81, 2.99), "interest": (1.5, 3.0)}  # (bad below, caution below)
WEIGHTS = {"market": 2, "accounts": 1, "interest": 1}  # the share-price test counts double
LEVELS = ["Lower", "Watch", "High"]


def points(test: str, x: float | None) -> int | None:
    if x is None:
        return None
    bad, caution = CUTS[test]
    return 2 if x < bad else 1 if x < caution else 0


def combine(pts: dict) -> tuple[float, str]:
    """Weighted average of the tests we could run: 0 = all fine, 2 = all failed."""
    got = {k: v for k, v in pts.items() if v is not None}
    avg = sum(WEIGHTS[k] * v for k, v in got.items()) / sum(WEIGHTS[k] for k in got)
    return avg, LEVELS[2 if avg >= 1.25 else 1 if avg >= 0.5 else 0]


def weekly_vol(closes: dict, asof: date) -> float:
    """How much the share price swings in a year, from one year of weekly moves."""
    weeks: dict = {}
    for d in sorted(closes):
        if asof - timedelta(days=378) <= d <= asof:
            weeks[d.isocalendar()[:2]] = closes[d]
    if asof.weekday() < 4 and asof.isocalendar()[:2] in weeks:
        del weeks[asof.isocalendar()[:2]]  # skip the unfinished week
    p = list(weeks.values())
    moves = [math.log(b / a) for a, b in zip(p, p[1:])]
    if len(moves) < 40:
        raise ValueError("less than a year of share prices")
    m = sum(moves) / len(moves)
    return math.sqrt(sum((x - m) ** 2 for x in moves) / (len(moves) - 1) * 52)


def assess(facts: dict, prices: dict, rate: float, asof: date) -> dict:
    return rate_company(accounts_asof(facts, asof), prices, rate, asof)


def rate_company(a: Accounts, prices: dict, rate: float, asof: date) -> dict:
    days = [d for d in prices["closes"] if d <= asof]
    if not days or (asof - max(days)).days > 14:
        raise ValueError("no recent share price")
    price_day = max(days)
    shares = a.shares
    for d, f in prices["splits"]:  # closes are in today's shares, so convert the old share count too
        if d > a.shares_filed:
            shares *= f
    equity = prices["closes"][price_day] * shares
    vol = weekly_vol(prices["closes"], asof)
    # Default point (Moody's KMV rule of thumb): bills due within a year + half of everything later.
    bills = a.current_liabilities + 0.5 * (a.liabilities - a.current_liabilities)
    m = models.merton(equity, vol, bills, rate)
    z, cov = models.altman_z(a, equity), models.coverage(a)
    pts = {"market": points("market", m["distance"]), "accounts": points("accounts", z), "interest": points("interest", cov)}
    avg, level = combine(pts)
    return {"asof": asof, "price_day": price_day, "accounts_date": a.period_end, "equity": equity, "vol": vol,
            "bills": bills, "liabilities": a.liabilities, "rate": rate, "value": m["value"], "distance": m["distance"],
            "prob": m["prob"], "cushion": 1 - bills / m["value"], "z": z, "coverage": cov, "interest": a.interest,
            "ebit": a.ebit, "points": pts, "score": avg, "level": level}
