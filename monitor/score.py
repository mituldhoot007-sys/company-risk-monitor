"""Turn four clues into the chance of bankruptcy within a year, then into one plain risk level.

The weights are not opinions: they are learned from US bankruptcies. monitor/learn.py teaches a new
version as results come in, and replaces this one only if the new one does better on companies neither
has learned from. data/rating_model.json holds the version in use. Method 1, used until January 2027,
averaged three tests with hand-picked cut-offs.
"""
from __future__ import annotations
import functools, json, math
from datetime import date, timedelta
from . import models, sources
from .accounts import Accounts, accounts_asof

CLUES = ["distance", "borrowed", "cover", "change"]
LIMITS = {"distance": (-1, 8), "borrowed": (0, 1), "cover": (-10, 10), "change": (-3, 1)}  # past here, more is no news
CUTS = (0.005, 0.02)  # chance of bankruptcy within a year: from 0.5% is Watch, from 2% is High
LEVELS = ["Lower", "Watch", "High"]


@functools.cache
def weights() -> dict:
    """For each clue: the typical value, its usual spread, a stand-in when it is missing, and its weight."""
    return json.loads((sources.ROOT / "data/rating_model.json").read_text())


def clues(distance: float, borrowed: float, cover: float | None, change: float) -> dict:
    """distance = yearly swings of room, borrowed = share of the business funded by debt (0 to 1),
    cover = profit / interest, change = share price move over a year (-0.5 = halved)."""
    raw = {"distance": distance, "borrowed": borrowed, "cover": cover, "change": math.log(max(0.01, 1 + change))}
    return {k: None if v is None else min(max(v, LIMITS[k][0]), LIMITS[k][1]) for k, v in raw.items()}


def pushes(c: dict, w: dict | None = None) -> dict:
    """How far each clue pushes the risk up (+) or down (-) compared with a typical company."""
    w = w or weights()
    return {k: w["weight"][k] * ((w["missing"][k] if c[k] is None else c[k]) - w["typical"][k]) / w["spread"][k] for k in CLUES}


def chance(c: dict, w: dict | None = None) -> float:
    """Chance of a bankruptcy filing within 12 months (a logistic regression)."""
    w = w or weights()
    return 1 / (1 + math.exp(-(w["start"] + sum(pushes(c, w).values()))))


def level(p: float) -> str:
    return LEVELS[sum(p >= cut for cut in CUTS)]


def mark(push: float) -> int:
    """For display only: 0 = lowers the risk, 1 = about typical, 2 = raises the risk."""
    return 0 if push < -0.25 else 2 if push > 0.25 else 1


def weekly_moves(closes: dict, asof: date) -> list[float]:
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
    return moves


def weekly_vol(closes: dict, asof: date) -> float:
    """How much the share price swings in a year, from one year of weekly moves."""
    moves = weekly_moves(closes, asof)
    m = sum(moves) / len(moves)
    return math.sqrt(sum((x - m) ** 2 for x in moves) / (len(moves) - 1) * 52)


def assess(facts: dict, prices: dict, rate: float, asof: date) -> dict:
    return rate_company(accounts_asof(facts, asof), prices, rate, asof)


def rate_company(a: Accounts, prices: dict, rate: float, asof: date) -> dict:
    """prices = {"closes": {date: price}, "splits": [(date, factor)]}, rate = one-year interest rate as a fraction."""
    days = [d for d in prices["closes"] if d <= asof]
    if not days or (asof - max(days)).days > 14:
        raise ValueError("no recent share price")
    price_day = max(days)
    shares = a.shares
    for d, f in prices["splits"]:  # closes are in today's shares, so convert the old share count too
        if d > a.shares_filed:
            shares *= f
    equity = prices["closes"][price_day] * shares
    vol, change = weekly_vol(prices["closes"], asof), math.exp(sum(weekly_moves(prices["closes"], asof))) - 1
    # Default point (Moody's KMV rule of thumb): bills due within a year + half of everything later.
    bills = a.current_liabilities + 0.5 * (a.liabilities - a.current_liabilities)
    m = models.merton(equity, vol, bills, rate)
    borrowed, cover = a.liabilities / (a.liabilities + equity), models.coverage(a)
    c = clues(m["distance"], borrowed, cover, change)
    p = chance(c)
    return {"asof": asof, "price_day": price_day, "accounts_date": a.period_end, "equity": equity, "vol": vol,
            "bills": bills, "liabilities": a.liabilities, "rate": rate, "value": m["value"], "distance": m["distance"],
            "cushion": 1 - bills / m["value"], "borrowed": borrowed, "coverage": cover, "change": change,
            "z": models.altman_z(a, equity), "interest": a.interest, "ebit": a.ebit,
            "points": {k: None if c[k] is None else mark(v) for k, v in pushes(c).items()},
            "score": 100 * p, "level": level(p)}
