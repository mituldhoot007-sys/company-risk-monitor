"""Predict the next 12 months for every company, and test the predictions the honest way.

For each year the model learns only from 12-month outcomes that had already finished, then forecasts that year.
Two simple learners are averaged: a straight-line model and small decision trees. That choice, the facts used and
the settings were fixed before looking at any test result.
"""
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from .panel import FACTS

AHEAD, FIRST_TEST = 12, 2005


def ranks(table, usable):
    """Each fact becomes a place in that month's queue, from -0.5 to 0.5. Unknown counts as the middle."""
    return (table.where(usable).rank(axis=1, pct=True) - .5).fillna(0).astype("float32")


def stack(facts, usable, outcome):
    keep = usable.values
    m, c = np.nonzero(keep)
    X = np.column_stack([ranks(facts[k], usable).values[m, c] for k in FACTS])
    return X, outcome.values[m, c], m, c


def learn(X, y, seed=0, parts=("line", "trees")):
    if parts == ("line",):
        return (Ridge(alpha=1000).fit(X, y),)
    line = Ridge(alpha=1000).fit(X, y)
    trees = HistGradientBoostingRegressor(max_iter=120, learning_rate=.04, max_leaf_nodes=12, min_samples_leaf=800,
                                          l2_regularization=10, random_state=seed).fit(X, y)
    return (line, trees) if "line" in parts else (trees,)


def score(models, X):
    z = [m.predict(X) for m in models]
    return sum((a - a.mean()) / (a.std() + 1e-9) for a in z)


def by_month(values, m):
    s = pd.Series(values)
    return (s.groupby(m).rank(pct=True) - .5).values


def recent(m, cut, years):
    """Months whose results were known before month `cut`, optionally only the newest `years` of them."""
    return (m + AHEAD < cut) & (m >= cut - AHEAD - 12 * years if years else True)


def walk_forward(X, y, m, months, parts=("line", "trees"), years=None):
    """Out-of-sample score for each row from FIRST_TEST on."""
    target = pd.Series(y).groupby(m).rank(pct=True).sub(.5).values
    out, year = np.full(len(y), np.nan), months.year.values[m]
    for Y in range(FIRST_TEST, months.year.max() + 1):
        start = np.searchsorted(months, pd.Timestamp(Y, 1, 1))
        train = recent(m, start, years) & np.isfinite(y)
        test = year == Y
        if train.sum() > 5000 and test.any():
            out[test] = score(learn(X[train], target[train], parts=parts), X[test])
    return by_month(np.where(np.isnan(out), np.nan, out), m)


def report(s, y, total, m, months, since):
    """How good were the forecasts? `y` is the 12-month return minus the S&P 500's, `total` the return itself."""
    ok = np.isfinite(s) & np.isfinite(y) & (months.year.values[m] >= since)
    f = pd.DataFrame(dict(s=s, y=y, t=total, m=m))[ok]
    ic = f.groupby("m").apply(lambda g: g.s.corr(g.y, method="spearman"), include_groups=False)
    f["fifth"] = np.minimum(((f.s + .5) * 5).astype(int), 4)
    per = f.groupby(["m", "fifth"]).agg(y=("y", "mean"), t=("t", "mean"), mid=("t", "median"), beat=("y", lambda v: (v > 0).mean()),
                                        lost=("t", lambda v: (v < 0).mean()))
    fifths = per.groupby("fifth").mean()
    gap = per.y.unstack().pipe(lambda g: g[4] - g[0])
    yearly = gap.groupby(months.year.values[gap.index]).mean()
    return dict(since=since, until=str(months[f.m.max()].date())[:7], forecasts=len(f), link=round(float(ic.mean()), 3),
                link_years_positive=int((ic.groupby(months.year.values[ic.index]).mean() > 0).sum()), years=len(yearly),
                gap=round(float(gap.mean()), 3), gap_years_positive=int((yearly > 0).sum()),
                by_year={int(k): round(float(v), 3) for k, v in yearly.items()},
                fifths=[{k: round(float(v), 3) for k, v in r.items()} for r in fifths.to_dict("records")])


def odds(s, jumpy, y, total, m, cut, years=None, caution=0):
    """Turn scores into chances, using only past forecasts whose outcome is known (before month `cut`).

    `caution` pulls every chance that far towards the average: 0 leaves it alone, 1 gives every share the same."""
    ok = np.isfinite(s) & np.isfinite(y) & recent(m, cut, years)
    Z = lambda a, b: np.column_stack([a, b, a * b, b ** 2])
    w = 1 / pd.Series(m[ok]).map(pd.Series(m[ok]).value_counts()).values      # every month counts the same
    fit = lambda label: LogisticRegression(C=10, max_iter=500).fit(Z(s[ok], jumpy[ok]), label, sample_weight=w / w.mean())
    beat, lose, halve = fit(y[ok] > 0), fit(total[ok] < 0), fit(total[ok] < -.5)
    bands = pd.DataFrame(dict(b=np.minimum(((jumpy[ok] + .5) * 10).astype(int), 9), t=total[ok])).groupby("b").t.quantile([.1, .5, .9]).unstack()

    def use(a, b):
        z = Z(a, b)
        k = np.minimum(((b + .5) * 10).astype(int), 9)
        p = lambda model: (v := model.predict_proba(z)[:, 1]) + caution * (v.mean() - v)
        return dict(beat=p(beat), lose=p(lose), halve=p(halve),
                    lo=bands[.1].values[k], mid=bands[.5].values[k], hi=bands[.9].values[k])
    return use


def forecasts(s, jumpy, y, total, m, months, since, years=None, caution=0):
    """What would have been said about every share since `since`, with the odds refitted each January, and what happened.

    Also returns each share's place in its month by chance of beating the market, which is the ranking the page shows."""
    rows, chance = [], np.full(len(s), np.nan)
    for Y in range(since, months.year.max() + 1):
        cut = np.searchsorted(months, pd.Timestamp(Y, 1, 1))
        t = (months.year.values[m] == Y) & np.isfinite(s) & np.isfinite(y)
        if t.any():
            u = odds(s, jumpy, y, total, m, cut, years, caution)(s[t], jumpy[t])
            chance[t] = u["beat"]
            past = np.isfinite(s) & np.isfinite(y) & (m + AHEAD < cut)        # the plain average, for comparison
            rows.append(pd.DataFrame(dict(m=m[t], p=u["beat"], hit=y[t] > 0, q=u["lose"], lost=total[t] < 0, base=(y[past] > 0).mean(),
                                          inside=(total[t] >= u["lo"]) & (total[t] <= u["hi"]))))
    return by_month(chance, m), pd.concat(rows)


def check_odds(f):
    """Compare what was said with what happened."""
    bins = f.groupby(pd.cut(f.p, [0, .35, .4, .45, .5, .55, 1]), observed=True).agg(said=("p", "mean"), happened=("hit", "mean"), n=("p", "size"))
    return dict(miss=round(float(((f.p - f.hit) ** 2).mean()), 4), miss_same_for_all=round(float(((f.base - f.hit) ** 2).mean()), 4),
                lose_miss=round(float(((f.q - f.lost) ** 2).mean()), 4), lose_miss_same_for_all=round(float(f.lost.mean() * (1 - f.lost.mean())), 4),
                inside80=round(float(f.inside.mean()), 3), bins=[{k: round(float(v), 3) for k, v in r.items()} for r in bins.to_dict("records")])
