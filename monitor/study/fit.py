"""Step 3: learn the rating from older bankruptcies, then test it once on newer ones.

Usage: python -m monitor.study.fit     (needs only data/study/panel.csv.gz, under a minute)

Learn from days up to January 2018, whose outcome was known by January 2019. Test on days from 2019 on.
The four clues and both cut-offs were chosen on the older half only. Changing them because of the
newer half would make the test worthless.
"""
from __future__ import annotations
import json
import numpy as np
import pandas as pd
from .. import score, sources
from .collect import SAMPLE
from .panel import LEADS, OUT as PANEL

# Several companies were renamed in court or afterwards. These are the names people knew.
KNOWN_AS = {"EXPAND ENERGY Corp": "Chesapeake Energy", "Old QVC Group, Inc.": "QVC Group", "20230930-DK-Butterfly-1, Inc.": "Bed Bath & Beyond",
            "Mahwah Bergen Retail Group, Inc.": "Ascena (Ann Taylor)", "FORMER BL STORES INC": "Big Lots", "PG&E Corp": "PG&E", "EchoStar CORP": "EchoStar",
            "Optimum Communications, Inc.": "Optimum", "Frontier Communications Parent, Inc.": "Frontier Communications", "DEAN FOODS CO": "Dean Foods",
            "WINDSTREAM HOLDINGS, INC.": "Windstream", "Yellow Corp": "Yellow (trucking)"}


def load() -> pd.DataFrame:
    p = pd.read_csv(PANEL, parse_dates=["day", "failed"], keep_default_na=True)
    p["lead"] = p.lead.fillna("")
    days = (p.failed - p.day).dt.days
    p["y"] = days.between(1, 365).astype(int)
    p["w"] = np.where(p.failed.notna(), 1, 1 / SAMPLE)  # we read 40% of the survivors, so each stands for 2.5
    c = pd.DataFrame([score.clues(*r) for r in p[["distance", "borrowed", "cover", "change"]].astype(object).where(lambda d: d.notna(), None).itertuples(index=False)], index=p.index)
    for k in score.CLUES:
        p["c_" + k] = c[k].astype(float)
    pts = lambda v, bad, warn: np.where(v.isna(), np.nan, np.where(v < bad, 2, np.where(v < warn, 1, 0)))
    m, w = np.stack([pts(p.distance, 1.5, 3), pts(p.z, 1.81, 2.99), pts(p.cover, 1.5, 3)]), np.array([[2], [1], [1]])
    p["old"] = np.nansum(m * w, 0) / np.where(np.isnan(m), 0, w).sum(0)
    return p


def learn(d: pd.DataFrame) -> dict:
    """Weighted logistic regression by Newton's method, with a light pull towards zero."""
    x = d[["c_" + k for k in score.CLUES]].set_axis(score.CLUES, axis=1)
    missing = x.median()
    x = x.fillna(missing)
    typical, spread = x.mean(), x.std()
    X = np.column_stack([np.ones(len(x)), (x - typical) / spread])
    b, pull = np.zeros(X.shape[1]), np.diag([0.0] + [1.0] * len(score.CLUES))
    for _ in range(30):
        q = 1 / (1 + np.exp(-X @ b))
        b += np.linalg.solve((X * (d.w.values * q * (1 - q))[:, None]).T @ X + pull, X.T @ (d.w.values * (d.y.values - q)) - pull @ b)
    f = lambda s: {k: round(float(v), 5) for k, v in zip(score.CLUES, s)}
    return {"start": round(float(b[0]), 5), "weight": f(b[1:]), "typical": f(typical), "spread": f(spread), "missing": f(missing)}


def auc(s, y) -> float:
    """Chance that a company about to fail looks riskier than one that is not. 0.5 is a coin toss."""
    r, n = pd.Series(np.asarray(s)).rank().values, y.sum()
    return (r[y == 1].sum() - n * (n + 1) / 2) / (n * (len(y) - n))


def chances(d: pd.DataFrame, w: dict) -> np.ndarray:
    return np.array([score.chance(dict(zip(score.CLUES, [None if v != v else v for v in r])), w)
                     for r in d[["c_" + k for k in score.CLUES]].itertuples(index=False)])


def caught(d: pd.DataFrame, flag) -> dict:
    ok = d.y == 0
    return {"caught": round(float(flag[~ok].mean()), 3), "false": round(float(np.average(flag[ok], weights=d.w[ok])), 3)}


def main() -> None:
    p = load()
    grid = p[p.lead == ""]
    train, test = grid[grid.day <= "2018-01-01"], grid[(grid.day >= "2019-01-01") & (grid.day <= "2025-12-01")].copy()
    w = learn(train)
    (sources.ROOT / "data/rating_model.json").write_text(json.dumps(w, indent=1) + "\n")
    test["p"] = chances(test, w)
    lv = np.searchsorted(score.CUTS, test.p, side="right")
    old = np.where(test.old >= 1.25, 2, np.where(test.old >= 0.5, 1, 0))
    y = test.y.values
    risk = {"monitor": test.p, "old": test.old, "distance": -test.distance, "pricefall": -test.change, "altman": -test.z.fillna(test.z.median())}
    where = {c: i for c, i in test.reset_index(drop=True).groupby("cik").indices.items()}
    rng, ids, boots = np.random.default_rng(1), list(where), {k: [] for k in [*risk, "gain"]}
    for _ in range(300):  # redraw whole companies, because one company's quarters are not independent
        i = np.concatenate([where[c] for c in rng.choice(ids, len(ids))])
        got = {k: auc(v.values[i], y[i]) for k, v in risk.items()}
        for k, v in got.items():
            boots[k].append(v)
        boots["gain"].append(got["monitor"] - got["old"])
    rng95 = lambda v: [round(float(x), 3) for x in np.percentile(v, [2.5, 97.5])]
    rate = lambda f: round(float(np.average(y[f], weights=test.w[f])), 5)
    part = lambda f: round(float(np.average(f, weights=test.w)), 3)
    small = test.equity < 300
    lead = p[(p.lead != "") & (p.failed >= "2019-01-01")].copy()
    lead["p"] = chances(lead, w)
    lead["level"] = lead.p.map(score.level)
    big = lead.groupby("cik").revenue.max().sort_values(ascending=False).index[:12]
    table = []
    for c in big:
        r = lead[lead.cik == c]
        table.append({"name": KNOWN_AS.get(r["name"].iloc[0], r["name"].iloc[0]), "filed": r.failed.iloc[0].date().isoformat(),
                      **{k: {"level": v} for k, v in zip(r.lead, r.level)}})
    usable = grid[grid.y == 1].cik.nunique()
    out = {"method": score.METHOD, "failures": int(test[y == 1].cik.nunique()), "companies": int(test.cik.nunique()),
           "learned_from": int(train[train.y == 1].cik.nunique()), "usable": int(usable), "checks": len(test),
           "ranks": {k: [round(float(auc(v, y)), 3), *rng95(boots[k])] for k, v in risk.items()}, "gain": rng95(boots["gain"]),
           "high": caught(test, lv == 2), "flagged": caught(test, lv >= 1), "old_high": caught(test, old == 2),
           "small": {"new": caught(test[small], (lv == 2)[small]), "old": caught(test[small], (old == 2)[small])},
           "fail_rate": {n: rate(lv == i) for i, n in enumerate(score.LEVELS)}, "share": {n: part(lv == i) for i, n in enumerate(score.LEVELS)},
           "old_fail_rate": {n: rate(old == i) for i, n in enumerate(score.LEVELS)},
           "leads": {k: {"n": int((lead.lead == k).sum()), **{n: round(float((lead.level[lead.lead == k] == n).mean()), 3) for n in score.LEVELS}} for k in LEADS.values()},
           "table": table}
    (sources.ROOT / "data/study.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1)[:6000], "\n", w)


if __name__ == "__main__":
    main()
