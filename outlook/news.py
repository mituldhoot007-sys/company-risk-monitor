"""What news did to share prices: for every kind of official announcement, for world events, and for each company."""
import csv, math
import numpy as np, pandas as pd
from .download import ROOT

# Most telling first. When one filing has several codes, the first match names it.
LABELS = [("1.03", "bankruptcy filing"), ("4.02", "past accounts can't be relied on"), ("3.01", "delisting warning"),
          ("2.06", "big write-down"), ("2.05", "job cuts or restructuring"), ("5.01", "new owner in control"), ("2.02", "financial results"),
          ("2.01", "bought or sold a business"), ("5.02", "boss or director change"), ("4.01", "changed auditor"),
          ("1.01", "signed a major deal"), ("1.02", "ended a major deal"), ("3.02", "sold new shares privately"),
          ("2.03", "took on new debt"), ("8.01", "company announcement"), ("7.01", "company announcement")]
NAME = dict(LABELS)
AFTER = {"month": 21, "quarter": 63, "year": 252}


def label(items):
    codes = set(items.split(","))
    return next((c for c, _ in LABELS if c in codes), None)


def events():
    rows = list(csv.DictReader((ROOT / "data/outlook/events.csv").open()))
    return [dict(r, day=pd.Timestamp(r["date"])) for r in rows]


def average(x, month):
    """Mean and its 95% range, treating everything in one month as a single draw, since shares move together."""
    g = pd.DataFrame(dict(x=x, m=month)).dropna().groupby("m").x.agg(["sum", "count"])
    n = g["count"].sum()
    mean = g["sum"].sum() / n
    se = math.sqrt(((g["sum"] - mean * g["count"]) ** 2).sum()) / n
    return round(float(mean), 4), round(float(1.96 * se), 4)


def learn_filings(filings, abn, traded):
    """Average move on the day, then what followed, split by whether the first reaction was good or bad."""
    a = np.clip(np.nan_to_num(abn.values), -.6, .6)
    total = np.vstack([np.zeros((1, a.shape[1]), "float32"), np.cumsum(a, axis=0, dtype="float32")])
    n, normal = len(a), abn.rolling(126, min_periods=40).std().shift(1).values
    f = filings.assign(code=filings["items"].map(label)).dropna(subset=["code"]).drop_duplicates(["co", "day", "code"])
    d, c = f.day.values, f.co.values
    keep = (traded.values[np.maximum(d - 1, 0), c] >= 2) & (d + 2 < n) & np.isfinite(normal[d, c])
    f, d, c = f[keep], d[keep], c[keep]
    first = total[d + 2, c] - total[d, c]                     # the day of the news and the next one
    wild = np.abs(first) / (normal[d, c] * 2 ** .5)
    month, year = (abn.index.year * 12 + abn.index.month).values[d], abn.index.year.values[d]
    later = {k: np.where(d + 2 + w <= n, total[np.minimum(d + 2 + w, n), c] - total[d + 2, c], np.nan) for k, w in AFTER.items()}
    out = []
    for code, name in LABELS[:-1]:
        is_code = (f.code == code).values if code != "8.01" else f.code.isin(["8.01", "7.01"]).values
        row = dict(code=code, name=name, n=int(is_code.sum()), move=round(float(np.median(np.abs(first[is_code]))), 4) if is_code.any() else None,
                   wild=round(float(np.median(wild[is_code])), 2) if is_code.any() else None)
        for side, pick in (("fell", first < -.05), ("rose", first > .05)):
            s = is_code & pick
            if s.sum() >= 50:
                row[side] = dict(n=int(s.sum()))
                for k, x in later.items():
                    halves = [np.nanmean(x[s & p]) if (s & p & np.isfinite(x)).sum() > 30 else np.nan for p in (year <= 2015, year > 2015)]
                    m, e = average(x[s], month[s])
                    # trust a pattern only if it clears its margin of error and shows up in both halves of history
                    row[side][k] = [m, e, bool(abs(m) > e and np.sign(halves[0]) == np.sign(halves[1]) == np.sign(m))]
        out.append(row)
    return out


def after(line, i, w):
    return float(line.iloc[i + w] / line.iloc[i] - 1) if i + w < len(line) else None


def learn_events(adj, abn, market, industry):
    """World events: the market's move and the industries hit most. Boss scandals: what the shares did next."""
    world, bosses, cal = {}, [], adj.index
    for e in events():
        if e["day"] not in cal:
            raise ValueError(f"{e['date']} was not a trading day")
        i = cal.get_loc(e["day"])
        if not e["ticker"]:
            by = abn.iloc[i].groupby(industry.where(industry != "")).agg(["median", "count"]).query("count >= 12")["median"].sort_values()
            row = dict(date=e["date"], title=e["title"], source=e["source"], market=round(float(market.iloc[i] / market.iloc[i - 1] - 1), 4),
                       month=after(market, i - 1, 21), best=[[k, round(float(v), 3)] for k, v in by[::-1][:3].items()],
                       worst=[[k, round(float(v), 3)] for k, v in by[:3].items()])
            world.setdefault(e["kind"], []).append(row)
        elif e["kind"] == "ceo" and e["ticker"] in adj:
            p, t = adj[e["ticker"]], e["ticker"]
            row = dict(date=e["date"], t=t, title=e["title"], source=e["source"], day=round(float(p.iloc[i] / p.iloc[i - 1] - 1), 4),
                       market=round(float(market.iloc[i] / market.iloc[i - 1] - 1), 4))
            for k, w in AFTER.items():
                a, b = after(p, i, w), after(market, i, w)
                row[k] = None if a is None else round(a - b, 3)
            bosses.append(row)
    return world, bosses


def why(move, own, market, group):
    """In words the page understands: was it mostly the market, the industry, or the company itself?"""
    rest = move - market
    if abs(market) >= .015 and np.sign(market) == np.sign(move) and abs(market) >= .5 * abs(move):
        return "market"
    extra = None if group is None else group - market
    if extra is not None and abs(extra) >= .01 and np.sign(extra) == np.sign(rest) and abs(extra) >= .6 * abs(rest):
        return "industry"
    return "own"


def big_moves(t, k, ret, abn, market_ret, groups, group_of, traded, filed, named, cal, ever=8, recent=10):
    """The days that mattered for one company: the biggest ever, and the biggest of the past year."""
    r, a = ret[t].values, abn[t].values
    ok = np.isfinite(r) & np.isfinite(a) & (np.nan_to_num(traded[t].shift(1).values) >= 1)
    size = np.where(ok, np.abs(a), 0)
    picks = [i for i in np.argsort(-size)[:ever] if size[i] >= .05]
    last = len(cal) - 252
    picks += [i + last for i in np.argsort(-np.where(ok[last:], np.abs(r[last:]), 0))[:recent] if abs(r[i + last]) >= .03]
    picks += [i for i in named if ok[i]]
    g = groups.get(group_of.get(t))
    out = []
    for i in sorted(set(picks), reverse=True):
        group = float(g[i]) if g is not None and np.isfinite(g[i]) else None
        item, ref = filed.get((k, i)) or (None, None)
        out.append([cal[i].strftime("%Y-%m-%d"), round(float(r[i]), 4), round(float(market_ret[i]), 4),
                    None if group is None else round(group, 4), why(r[i], a[i], market_ret[i], group), item, ref])
    return out
