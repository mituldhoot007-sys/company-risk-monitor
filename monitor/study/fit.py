"""Step 3: how good is a rating that keeps learning? Replay history and see.

Usage: python -m monitor.study.fit     (needs only files in the project, under a minute)

Every January since 2019, teach a rating everything known by that day, then use it on the year that follows
("walk-forward"). No test ever uses a company-year the rating had learned from. Writes data/study.json.
The four clues and both cut-offs were chosen on years before 2019 only.
"""
from __future__ import annotations
import json
import numpy as np
import pandas as pd
from .. import score, sources
from .collect import SAMPLE
from .panel import LEADS, OUT as PANEL

YEAR = pd.Timedelta(days=365)
LATE = pd.Timedelta(days=14)  # a year has ended only once its last reports have had time to arrive
LIVE, FAILURES = sources.ROOT / "data/learning/snapshots", sources.ROOT / "data/learning/failures.csv"

# Several companies were renamed in court or afterwards. These are the names people knew.
KNOWN_AS = {"EXPAND ENERGY Corp": "Chesapeake Energy", "Old QVC Group, Inc.": "QVC Group", "20230930-DK-Butterfly-1, Inc.": "Bed Bath & Beyond",
            "Mahwah Bergen Retail Group, Inc.": "Ascena (Ann Taylor)", "FORMER BL STORES INC": "Big Lots", "PG&E Corp": "PG&E", "EchoStar CORP": "EchoStar",
            "Optimum Communications, Inc.": "Optimum", "Frontier Communications Parent, Inc.": "Frontier Communications", "DEAN FOODS CO": "Dean Foods",
            "WINDSTREAM HOLDINGS, INC.": "Windstream", "Yellow Corp": "Yellow (trucking)",
            "LSC Communications, Inc.": "LSC Communications (printing)"}


def load() -> pd.DataFrame:
    """The big download up to November 2026, plus the figures this site has saved every quarter since."""
    p = pd.read_csv(PANEL, parse_dates=["day", "failed"])
    p["lead"] = p.lead.fillna("")
    wrong = pd.read_csv(sources.ROOT / "data/misticked.csv")  # healthy companies that reported a "bankruptcy" by mistake
    p = p[~(p.cik.astype(str) + p.failed.astype(str)).isin(wrong.cik.astype(str) + wrong.filed)]
    p["w"] = np.where(p.failed.notna(), 1, 1 / SAMPLE)  # we read 40% of the survivors, so each stands for 2.5
    live = [pd.read_csv(f, parse_dates=["day"]).assign(lead="", w=1.0) for f in sorted(LIVE.glob("*.csv.gz"))]
    p = pd.concat([p, *live], ignore_index=True) if live else p
    if FAILURES.exists():
        later = pd.read_csv(FAILURES).groupby("cik").date.min().to_dict()
        p["failed"] = p.failed.fillna(pd.to_datetime(p.cik.map(later)))
    p = p[~(p.failed <= p.day)].reset_index(drop=True)
    days = (p.failed - p.day).dt.days
    p["y"] = days.between(1, 365).astype(int)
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


def known(grid: pd.DataFrame, by: pd.Timestamp) -> pd.DataFrame:
    """Company-days whose following year had ended by `by`, so the answer is known."""
    return grid[grid.day + YEAR + LATE <= by]


def main() -> None:
    p = load()
    grid, today = p[p.lead == ""], pd.Timestamp.today().normalize()
    done, lead = known(grid, today), p[(p.lead != "") & (p.failed >= "2019-01-01")].copy()
    parts, lead["p"] = [], np.nan
    for year in range(2019, today.year + 1):
        start = pd.Timestamp(year, 1, 1)
        w = learn(known(grid, start))
        part = done[done.day.dt.year == year].copy()
        if len(part):
            part["p"] = chances(part, w)
            parts.append(part)
        then = lead.day.dt.year.clip(lower=2019) == year
        lead.loc[then, "p"] = chances(lead[then], w)
    test, lead = pd.concat(parts), lead.dropna(subset=["p"])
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
    lead["level"] = lead.p.map(score.level)
    big = lead.groupby("cik").revenue.max().sort_values(ascending=False).index[:12]
    table = []
    for c in big:
        r = lead[lead.cik == c]
        table.append({"name": KNOWN_AS.get(r["name"].iloc[0], r["name"].iloc[0]), "filed": r.failed.iloc[0].date().isoformat(),
                      **{k: {"level": v} for k, v in zip(r.lead, r.level)}})
    out = {"until": done.day.max().date().isoformat(), "failures": int(test[y == 1].cik.nunique()), "companies": int(test.cik.nunique()), "checks": len(test),
           "ranks": {k: [round(float(auc(v, y)), 3), *rng95(boots[k])] for k, v in risk.items()}, "gain": rng95(boots["gain"]),
           "high": caught(test, lv == 2), "flagged": caught(test, lv >= 1), "old_high": caught(test, old == 2),
           "small": {"new": caught(test[small], (lv == 2)[small]), "old": caught(test[small], (old == 2)[small])},
           "fail_rate": {n: rate(lv == i) for i, n in enumerate(score.LEVELS)}, "share": {n: part(lv == i) for i, n in enumerate(score.LEVELS)},
           "leads": {k: {"n": int((lead.lead == k).sum()), **{n: round(float((lead.level[lead.lead == k] == n).mean()), 3) for n in score.LEVELS}} for k in LEADS.values()},
           "table": table}
    (sources.ROOT / "data/study.json").write_text(json.dumps(out, indent=1) + "\n")
    print({k: out[k] for k in ("until", "failures", "companies", "ranks", "high", "old_high", "fail_rate", "share", "small")})


if __name__ == "__main__":
    main()
