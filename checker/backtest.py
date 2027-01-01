"""Would the 'bad month' figure have been right? Replays it every four weeks using only earlier prices.

Settings were picked on 2005-2014 and then scored once on 2015-2026, which played no part in the choice.
Usage: python -m checker.backtest <cache file>      (downloads about 25 years of prices the first time)
"""
import json
import sys

import numpy as np
import pandas as pd

from . import longrun, model
from .prices import weekly_returns

WINDOW, LEAST, STEP = 522, 260, 4
SIZES = [1, 1, 3, 5, 10]


def portfolios(weekly, kinds, since, count, seed):
    rng = np.random.default_rng(seed)
    long_enough = [s for s in weekly if weekly[s][since:].notna().mean() > 0.995]
    funds = [s for s in long_enough if "fund" in kinds[s] or "trust" in kinds[s] or "gold" in kinds[s]]
    shares = [s for s in long_enough if "company" in kinds[s]]
    made = []
    for i in range(count):
        size = SIZES[i % len(SIZES)]
        pool = [funds, shares][(i // len(SIZES)) % 2] if i % 3 else funds + shares
        picks = rng.choice(pool, size, replace=False)
        made.append(weekly[picks][since:].fillna(0).values @ rng.dirichlet(np.ones(size) * 2))
    return np.array(made), weekly[since:].index, len(funds), len(shares)


def forecasts(past, options):
    months = model.four_week(past)
    out = {"Plain history": model.bad_month(months)[0], "Bell curve": 1.645 * past.std() * 2 - past.mean() * 4}
    for decay, blend in options:
        out[(decay, blend)] = model.bad_month(model.scenarios(past, decay, blend))[0]
    return out


def replay(series, dates, first, last, options):
    """One row per portfolio, month and method: predicted loss, actual return."""
    rows = []
    first, last = pd.Timestamp(first), pd.Timestamp(last)
    for t in range(LEAST, len(dates) - 4, STEP):
        if not first <= dates[t] <= last:
            continue
        for p, line in enumerate(series):
            actual = np.prod(1 + line[t + 1 : t + 5]) - 1
            for method, loss in forecasts(line[max(0, t + 1 - WINDOW) : t + 1], options).items():
                rows.append((p, dates[t], method, loss, actual))
    return pd.DataFrame(rows, columns=["portfolio", "date", "method", "loss", "actual"])


def score(table):
    """breach = how often losses were worse than predicted (should be 5%). penalty = quantile loss, lower is better."""
    table = table.assign(breach=table.actual < -table.loss)
    gap = table.actual + table.loss
    table["penalty"] = np.where(gap < 0, -0.95 * gap, 0.05 * gap)
    out = {}
    for method, part in table.groupby("method", sort=False):
        grid = part.pivot(index="date", columns="portfolio", values="breach").astype(float).values
        after = grid[1:][grid[:-1] == 1].mean()
        by_date = grid.mean(axis=1)
        rng = np.random.default_rng(1)
        starts = rng.integers(0, len(by_date) - 5, (2000, len(by_date) // 6 + 1))
        resampled = [by_date[(s[:, None] + np.arange(6)).ravel()].mean() for s in starts]
        out[method] = dict(breach=part.breach.mean(), low=np.quantile(resampled, 0.025), high=np.quantile(resampled, 0.975),
                           breach_after_breach=after, worst_date=by_date.max(), penalty=part.penalty.mean() * 1000)
    return pd.DataFrame(out).T


def main(cache):
    daily = longrun.load(cache)
    kinds = pd.read_csv("data/investments/universe.csv").set_index("symbol").kind
    grid = pd.date_range(end=daily.index[-1], periods=1410, freq="7D")
    weekly = pd.DataFrame({s: weekly_returns(daily[s].dropna(), grid) for s in daily})
    options = [(d, b) for d in (0.90, 0.94, 0.97) for b in (0.25, 0.5, 0.75, 1.0)]
    series, dates, *_ = portfolios(weekly, kinds, "2000-01-01", 100, 11)
    tuning = score(replay(series, dates, "2005-01-01", "2014-12-31", options))
    print("Choosing settings, 2005-2014\n", tuning.round(3).to_string())
    best = min(options, key=lambda o: tuning.loc[[o], "penalty"].iloc[0])
    print("best:", best)
    assert best == (model.DECAY, model.BLEND), "update model.py to the chosen settings first"
    series, dates, funds, shares = portfolios(weekly, kinds, "2009-12-01", 300, 23)
    table = replay(series, dates, "2015-01-01", "2026-12-31", [best])
    table["method"] = table.method.map(lambda m: "This model" if isinstance(m, tuple) else m)
    result = score(table)
    print("Scored once, 2015-2026\n", result.round(3).to_string())
    size = np.array([SIZES[i % len(SIZES)] for i in range(300)])
    own = table[table.method == "This model"]
    by_size = (own.actual < -own.loss).groupby(size[own.portfolio]).mean()
    print(by_size)
    json.dump(dict(chosen=best, portfolios=300, months=int(own.date.nunique()), funds=funds, shares=shares,
                   test=result.round(4).to_dict("index"), by_size={int(k): round(v, 4) for k, v in by_size.items()}),
              open("data/investments/backtest.json", "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
