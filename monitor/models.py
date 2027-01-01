"""The finance maths. Small on purpose: every formula here should be explainable on a whiteboard."""
from __future__ import annotations
import math
from scipy.optimize import brentq


def cdf(x: float) -> float:
    """Chance that a bell-curve number is below x."""
    return 0.5 * math.erfc(-x / math.sqrt(2))


def merton(equity: float, equity_vol: float, debt: float, rate: float, years: float = 1.0) -> dict:
    """Merton (1974): owning shares is like a call option on the whole business.

    If the business is worth more than its bills when they fall due, shareholders keep the rest.
    If not, they walk away with nothing. We can see the share value and how much it swings; we
    solve for the value of the whole business (V) and how much *that* swings (s):
        equity              = V*N(d1) - debt*exp(-rT)*N(d2)
        equity_vol * equity = N(d1) * s * V
    Distance to default (d2) = how many typical yearly swings sit between V and the bills.
    """
    if min(equity, equity_vol, debt) <= 0:
        raise ValueError("equity, volatility and debt must be positive")
    disc, rt = debt * math.exp(-rate * years), math.sqrt(years)

    def value(s: float) -> float:  # business value that explains today's share value, given s
        def gap(v):
            d1 = (math.log(v / debt) + (rate + s * s / 2) * years) / (s * rt)
            return v * cdf(d1) - disc * cdf(d1 - s * rt) - equity
        return brentq(gap, equity * 0.999, equity + disc + 1e-9 * debt, xtol=debt * 1e-10)

    def mismatch(s: float) -> float:
        v = value(s)
        d1 = (math.log(v / debt) + (rate + s * s / 2) * years) / (s * rt)
        return cdf(d1) * s * v / equity - equity_vol

    s = brentq(mismatch, 1e-3, equity_vol * 1.0001, xtol=1e-9)
    v = value(s)
    d2 = (math.log(v / debt) + (rate - s * s / 2) * years) / (s * rt)
    return {"value": v, "value_vol": s, "distance": d2, "prob": cdf(-d2)}


def altman_z(a, equity: float) -> float | None:
    """Altman (1968) Z-score: the classic accounts-based test, and our yardstick to beat."""
    if None in (a.current_assets, a.retained_earnings, a.ebit, a.revenue):
        return None
    return (1.2 * (a.current_assets - a.current_liabilities) + 1.4 * a.retained_earnings
            + 3.3 * a.ebit + 1.0 * a.revenue) / a.assets + 0.6 * equity / a.liabilities


def coverage(a) -> float | None:
    """How many times over last year's operating profit pays the interest bill."""
    if a.ebit is None or not a.interest:
        return None
    return a.ebit / a.interest
