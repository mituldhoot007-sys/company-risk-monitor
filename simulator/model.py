"""The maths: fit the market model on history, then simulate futures and a household in them.

Each month of a simulated future moves three things together:
  interest rate   drifts back towards what 10-year government bonds imply
  inflation       drifts back towards its recent ten-year average
  world shares    earn the interest rate, plus a reward for risk
The surprises on top are not bell curves. They are real months, drawn from history in runs of about
a year, with all three surprises taken from the same month, so crashes and inflation spikes keep their shape.
"""
import numpy as np
from .sources import prev

DIVIDENDS = 0.02      # the index leaves dividends out; about 2% a year is added back
TERM_PREMIUM = 1.0    # bonds usually pay about a point more than expected short rates
PRIOR_REWARD, PRIOR_YEARS = 0.04, 30   # cautious starting view of the reward for shares
BLOCK = 12            # average length of a run of real months
FEE = 0.003           # yearly cost of holding a tracker fund
START = (1985, 3)
LISA_LIMIT, LISA_BONUS, LISA_CHARGE = 4000.0, 0.25, 0.25


def span(a, b):
    out = []
    while a <= b:
        out.append(a)
        a = prev(a, -1)
    return out


def last_known(series, ym, back=6):
    """Latest value at or before a month. Fails loudly if the data has gone stale."""
    for k in range(back + 1):
        if prev(ym, k) in series:
            return series[prev(ym, k)]
    raise ValueError(f"no data within {back} months of {ym}")


def pull(gaps, moves):
    """How fast a series closes the gap to its anchor each month, kept to half-lives of 1 to 6 years."""
    k = float(np.dot(gaps, moves) / np.dot(gaps, gaps))
    return float(np.clip(k, 0.0096, 0.056))


def fit(d, end, cpi_end=None):
    """Fit using nothing later than `end` (inflation: nothing later than `cpi_end`)."""
    cpi_end = cpi_end or end
    yoy = {k: v for k, v in d["yoy"].items() if k <= cpi_end}
    months = [m for m in span(START, end)
              if all(m in d[s] and prev(m) in d[s] for s in ("short", "gilt", "price"))
              and m in yoy and prev(m) in yoy]
    col = lambda s, lag=0: np.array([d[s][prev(m, lag)] for m in months])
    ten = lambda m: np.mean([yoy[prev(m, k)] for k in range(120) if prev(m, k) in yoy])
    r0, p0 = col("short", 1), np.array([yoy[prev(m)] for m in months])
    dr, dp = col("short") - r0, np.array([yoy[m] for m in months]) - p0
    gap_r = col("gilt", 1) - TERM_PREMIUM - r0
    gap_p = np.array([ten(prev(m)) for m in months]) - p0
    kr, kp = pull(gap_r, dr), pull(gap_p, dp)
    excess = col("price") / col("price", 1) - 1 + DIVIDENDS / 12 - r0 / 1200
    years = len(months) / 12
    reward = (years * excess.mean() * 12 + PRIOR_YEARS * PRIOR_REWARD) / (years + PRIOR_YEARS)
    er, ep = dr - kr * gap_r, dp - kp * gap_p
    return dict(
        rate=last_known(d["short"], end), inflation=last_known(yoy, end),
        rate_anchor=last_known(d["gilt"], end) - TERM_PREMIUM,
        inflation_anchor=float(ten(max(yoy))), rate_pull=kr, inflation_pull=kp,
        reward=float(reward), history_reward=float(excess.mean() * 12),
        reward_se=float(excess.std(ddof=1) * 12 ** .5 / (years + PRIOR_YEARS) ** .5),
        months=[f"{y}-{m:02d}" for y, m in months],
        e_rate=er - er.mean(), e_inflation=ep - ep.mean(), e_shares=excess - excess.mean())


def draw(rng, n_hist, paths, T):
    """Random inputs, kept apart from the maths so the web version can be tested on the same ones."""
    idx = np.empty((paths, T), int)
    idx[:, 0] = rng.integers(n_hist, size=paths)
    for t in range(1, T):
        new = rng.random(paths) < 1 / BLOCK
        idx[:, t] = np.where(new, rng.integers(n_hist, size=paths), (idx[:, t - 1] + 1) % n_hist)
    bills = (rng.random((paths, T)) < 1 / 6) * rng.exponential(.5, (paths, T))
    return idx, rng.standard_normal(paths), bills


def scenarios(p, idx, z):
    """Interest rate (% a year), price level (1 = today) and monthly share return for each future."""
    paths, T = idx.shape
    rate, infl, level = np.full(paths, p["rate"]), np.full(paths, p["inflation"]), np.ones(paths)
    rates, prices, shares = (np.empty((paths, T)) for _ in range(3))
    reward = p["reward"] + p["reward_se"] * z     # nobody knows the true reward, so it varies too
    for t in range(T):
        i = idx[:, t]
        rates[:, t] = rate
        shares[:, t] = np.maximum(-.95, rate / 1200 + reward / 12 + p["e_shares"][i] - FEE / 12)
        level = level * (1 + infl / 100) ** (1 / 12)
        prices[:, t] = level
        rate = np.maximum(0, rate + p["rate_pull"] * (p["rate_anchor"] - rate) + p["e_rate"][i])
        infl = np.maximum(-2, infl + p["inflation_pull"] * (p["inflation_anchor"] - infl)
                          + p["e_inflation"][i])
    return rates, prices, shares


def household(h, scen, bills):
    """Month-by-month savings (in the pounds of that month) and whether the money ever ran out."""
    rates, prices, shares = scen
    paths, T = rates.shape
    free, lisa = np.full(paths, float(h["savings"])), np.zeros(paths)
    room, short = np.zeros(paths), np.zeros(paths, bool)
    before, out = np.ones(paths), np.empty((paths, T))
    step = np.ones(paths)
    w = h["invested"]
    for t in range(T):
        if t % 12 == 0:                           # pay, rent and bonus allowance reset once a year
            step, room = before.copy(), np.full(paths, LISA_LIMIT)
        year = t // 12
        pay = h["pay"] * step * (1 + h["pay_extra"]) ** year
        if h["no_pay_from"] <= t < h["no_pay_from"] + h["no_pay_months"]:
            pay = pay * 0
        rent = h["rent"] * step * (1 + h["rent_extra"]) ** year
        free = free + pay - rent - (h["spend"] + bills[:, t] * h["surprises"]) * before
        if h["lisa"]:
            need = np.minimum(np.maximum(0, -free), lisa * (1 - LISA_CHARGE))
            free, lisa = free + need, lisa - need / (1 - LISA_CHARGE)
            move = np.minimum(room, np.maximum(0, free - h["surprises"] * before))
            free, room, lisa = free - move, room - move, lisa + move * (1 + LISA_BONUS)
        short |= free < -1e-9
        free = np.maximum(0, free)
        grow = 1 + w * shares[:, t] + (1 - w) * np.maximum(0, rates[:, t] + h["margin"]) / 1200
        free, lisa, before = free * grow, lisa * grow, prices[:, t]
        out[:, t] = free + lisa
    return out, short


BASE = dict(savings=0, pay=0, rent=0, spend=0, surprises=0, invested=0, margin=-.5, pay_extra=0,
            rent_extra=0, lisa=False, no_pay_from=0, no_pay_months=0)
