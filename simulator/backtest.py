"""Would the odds have been right? Go back to each month since 1995, hide everything later, forecast, compare.

The test plan: start with 2,000, add 200 a month (rising with prices), for 5 or 10 years.
Forecasts are scored with CRPS, the average miss in pounds once the whole spread of outcomes is counted.
For a single-number forecast, such as an ordinary savings calculator, CRPS is simply the size of the miss.
"""
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from .model import BASE, DIVIDENDS, FEE, draw, fit, household, scenarios, span
from .sources import prev

FIRST = (1995, 1)
MIXES = (0, .5, 1)
PLAN = dict(BASE, savings=2000, pay=200)


def actual(d, start, T, h):
    """What really happened to the plan, in the prices of its first month."""
    ms = [prev(start, -k) for k in range(1, T + 1)]
    rate = np.array([[d["short"][prev(m)] for m in ms]])
    ret = np.array([[d["price"][m] / d["price"][prev(m)] - 1 + (DIVIDENDS - FEE) / 12 for m in ms]])
    level = np.cumprod([[(1 + d["yoy"][m] / 100) ** (1 / 12) for m in ms]], axis=1)
    out, _ = household(h, (rate, level, ret), np.zeros((1, T)))
    return out[0, -1] / level[0, -1]


def crps(x, y):
    x = np.sort(x)
    n = len(x)
    return float(np.abs(x - y).mean() - np.dot(2 * np.arange(1, n + 1) - n - 1, x) / n ** 2)


def calculator(T, h, growth):
    """The usual online calculator: one fixed growth rate after inflation, no uncertainty."""
    g = (1 + growth) ** (1 / 12)
    return h["savings"] * g ** T + h["pay"] * sum(g ** k for k in range(1, T + 1))


def one(job):
    """Forecast from one month, for each mix, and compare with what happened."""
    d, n, s, T, paths = job
    p = fit(d, s, cpi_end=prev(s))                # that month's inflation was not out yet
    idx, z, bills = draw(np.random.default_rng(n), len(p["months"]), paths, T)
    scen, out = scenarios(p, idx, z), []
    for w in MIXES:
        h = dict(PLAN, invested=w)
        x = household(h, scen, bills * 0)[0][:, -1] / scen[1][:, -1]
        y = actual(d, s, T, h)
        out.append((np.mean(x < y), crps(x, y), abs(calculator(T, h, .05 * w + .01 * (1 - w)) - y),
                    np.median(x), y))
    return out


def run(d, paths=1000, every=3):
    last = min(max(d[s]) for s in ("yoy", "short", "price"))
    results = []
    with ProcessPoolExecutor() as pool:
        for years in (5, 10):
            T = years * 12
            starts = span(FIRST, prev(last, T))[::every]
            jobs = [(d, n, s, T, paths) for n, s in enumerate(starts)]
            a = np.array(list(pool.map(one, jobs, chunksize=4)))      # starts x mixes x scores
            for j, w in enumerate(MIXES):
                rank, miss, simple, mid, real = a[:, j].T
                results.append(dict(
                    years=years, invested=w, tests=len(starts), separate=round(len(starts) * every / T, 1),
                    inside80=round(float(((rank >= .1) & (rank <= .9)).mean()), 3),
                    below=round(float((rank < .1).mean()), 3), above=round(float((rank > .9).mean()), 3),
                    miss_model=round(float(miss.mean())), miss_calculator=round(float(simple.mean())),
                    typical_forecast=round(float(mid.mean())), typical_actual=round(float(real.mean()))))
    return dict(first=f"{FIRST[0]}-{FIRST[1]:02d}", last=f"{last[0]}-{last[1]:02d}", results=results)
