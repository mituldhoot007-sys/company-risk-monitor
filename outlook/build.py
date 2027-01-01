"""Weekly job: learn from history and write the outlook for every company.   python -m outlook.build

Run python -m outlook.download first. Writes docs/companies/outlook/<first two letters>.json, lessons.json and data/outlook/*.
"""
import csv, datetime as dt, json, sys
import numpy as np, pandas as pd
from sklearn.linear_model import Ridge
from . import news, panel, predict
from .download import ROOT, everyone, shelf

OUT, KEEP = ROOT / "docs/companies/outlook", ROOT / "data/outlook"
REASONS = {  # fact: (words when the company ranks high, words when it ranks low)
    "momentum": ("Shares have been rising more than most over the past year", "Shares have lagged most others over the past year"),
    "half_year": ("The past six months have been stronger than most", "The past six months have been weaker than most"),
    "last_month": ("It jumped last month", "It dropped last month"),
    "long_run": ("It rose a lot in earlier years", "It did poorly in earlier years"),
    "jumpiness": ("The price swings more than most", "The price is calmer than most"),
    "beta": ("It exaggerates the market's ups and downs", "It moves less than the market"),
    "below_high": ("It's close to its one-year high", "It's far below its one-year high"),
    "trading": ("It's one of the most traded shares", "Few of its shares change hands"),
    "age": ("It has been listed for a long time", "It listed recently"),
    "size": ("It's a very large company", "It's a small company"),
    "earnings_yield": ("Profits are high for the price", "Profits are low or negative for the price"),
    "sales_yield": ("Sales are high for the price", "Sales are low for the price"),
    "book_yield": ("You pay little for what it owns", "You pay a lot for what it owns"),
    "cash_yield": ("It makes plenty of spare cash for the price", "It makes little or no spare cash for the price"),
    "profitability": ("It makes good use of what it owns", "It earns little from what it owns"),
    "asset_growth": ("It has been expanding fast", "It hasn't been expanding much"),
    "sales_growth": ("Sales are growing faster than most", "Sales are growing slower than most"),
    "new_shares": ("It has been issuing new shares, which waters down owners", "It hasn't been issuing many new shares"),
    "research": ("It spends heavily on research for its price", "It spends little on research"),
    "results_reaction": ("Investors liked its latest results", "Investors disliked its latest results"),
    "boss_changes": ("There have been several boss or director changes", "There have been few boss or director changes"),
    "warnings": ("It has filed warnings, such as write-downs or job cuts", "It hasn't filed warnings lately")}


def r4(x, n=3):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def story(p, close, market):
    """What owning it since listing would have been like."""
    p = p.dropna()
    m = market.reindex(p.index).ffill()
    years = (p.index[-1] - p.index[0]).days / 365.25
    fall = p / p.cummax() - 1
    low = fall.idxmin()
    yearly = p.groupby(p.index.year).last().pct_change().dropna()
    c = close.reindex(p.index).ffill()
    monthly = c.groupby([c.index.year, c.index.month]).last()
    return dict(since=str(p.index[0].date()), grew=r4(p.iloc[-1] / p.iloc[0], 4), market=r4(m.iloc[-1] / m.iloc[0], 4), years=r4(years, 1),
                worst=r4(fall.min()), worstFrom=str(p[:low].idxmax().date()), worstTo=str(low.date()),
                up=int((yearly > 0).sum()), of=len(yearly), last=str(p.index[-1].date()),
                line=[float(f"{v:.4g}") for v in monthly])


def main(quick=None):
    who = everyone()
    if quick:
        who = who[::quick]
    market_f, _ = panel.read("^GSPC")
    total_f, _ = panel.read("^SP500TR")
    cal = market_f.index[market_f.index >= "1990-01-01"]
    market = market_f.adj.reindex(cal)
    full = total_f.adj.reindex(cal)                          # with dividends, from 1988
    adj, close, vol, factor = panel.load_prices([c["t"] for c in who], cal)
    print("prices", adj.shape, flush=True)
    who = [c for c in who if c["t"] in adj]
    cols = list(adj.columns)
    ret, mret = adj.pct_change(fill_method=None).astype("float32"), market.pct_change()
    abn, beta = panel.abnormal(ret, mret)
    filings = panel.load_filings(who, cols, cal)
    flows, shares = panel.accounts(who, set(cols))
    months = panel.month_ends(cal)
    facts, usable = panel.facts(adj, close, vol, factor, beta, abn, filings, flows, shares, months)
    print("facts", int(usable.values.sum()), "filings", len(filings), flush=True)

    last = adj.ffill(limit=10).reindex(months)
    ahead = last.shift(-predict.AHEAD) / last - 1
    index = full.reindex(months)
    beyond = ahead.sub(index.shift(-predict.AHEAD) / index - 1, axis=0)
    X, y, m, c = predict.stack(facts, usable, beyond)
    total = ahead.values[m, c]
    y, total = np.where(np.isfinite(y), np.clip(y, -1.5, 3), np.nan), np.where(np.isfinite(total), np.clip(total, -1, 3), np.nan)
    s = predict.walk_forward(X, y, m, months)
    jumpy = predict.ranks(facts["jumpiness"], usable).values[m, c]
    simple = predict.by_month(X[:, panel.FACTS.index("momentum")], m)
    place, checked = predict.check_odds(s, jumpy, y, total, m, months, 2012)
    test = dict(model=predict.report(place, y, total, m, months, 2012), lately=predict.report(place, y, total, m, months, 2018),
                momentum=predict.report(np.where(np.isfinite(place), simple, np.nan), y, total, m, months, 2012), odds=checked)
    print(json.dumps(test, indent=0), flush=True)

    now = len(months) - 1
    done = (m + predict.AHEAD <= now) & np.isfinite(y)
    target = pd.Series(y).groupby(m).rank(pct=True).sub(.5).values
    models = predict.learn(X[done], target[done])
    here = m == now
    live = predict.by_month(predict.score(models, X[here]), np.zeros(here.sum()))
    chance = predict.odds(s, jumpy, y, total, m, now + 1)(live, jumpy[here])
    final = predict.by_month(chance["beat"], np.zeros(here.sum()))      # the place shown on the page
    weights = Ridge(alpha=10).fit(X[here], final).coef_                # which facts explain today's places
    row_of = {cols[k]: i for i, k in enumerate(c[here])}
    Xh = X[here]

    industry = pd.Series({c["t"]: c["industry"] for c in who})
    sizes = industry.value_counts()
    groups = {g: ret[industry.index[industry == g]].median(axis=1).values for g in sizes.index[sizes >= 8]}
    traded = (close * factor).astype("float32")
    typical = {k: r4(chance[k].mean()) for k in ("beat", "lose")}
    world, bosses = news.learn_events(adj, abn, market, industry)
    lessons = dict(filings=news.learn_filings(filings, abn, traded), world=world, bosses=bosses, test=test, typical=typical,
                   labels=news.NAME, asof=str(cal[-1].date()), companies=len(cols), rated=int(here.sum()), filed=len(filings))
    lessons["days"] = {e["date"]: e["title"] for e in news.events() if not e["ticker"]}
    lessons["stories"] = {}
    for e in news.events():
        if e["ticker"]:
            lessons["stories"].setdefault(e["ticker"], {})[e["date"]] = [e["title"], e["source"]]
    rank = {code: i for i, (code, _) in enumerate(news.LABELS)}
    filed = {}
    for co, day, items, ref in filings.itertuples(index=False):
        code = news.label(items)
        if code and ((co, day) not in filed or rank[code] < rank[filed[co, day][0]]):
            filed[co, day] = (code, ref)
    special = {}
    for e in news.events():
        if e["ticker"]:
            special.setdefault(e["ticker"], []).append(cal.get_loc(e["day"]))
    OUT.mkdir(parents=True, exist_ok=True)
    books = {}
    for k, x in enumerate(who):
        t = x["t"]
        k = cols.index(t)
        d = dict(story(adj[t], close[t], full), moves=news.big_moves(t, k, ret, abn, mret.values, groups, industry, traded, filed, special.get(t, []), cal))
        d["recent"] = [[cal[i].strftime("%Y-%m-%d"), *filed[k, i], r4(ret[t].iloc[i], 4)] for i in range(len(cal) - 1, len(cal) - 64, -1) if (k, i) in filed][:5]
        if t in row_of:
            i = row_of[t]
            push = weights * Xh[i]
            words = lambda order: [REASONS[panel.FACTS[j]][0 if Xh[i, j] > 0 else 1] for j in order]
            big = np.abs(Xh[i]) > .15
            good = [j for j in np.argsort(-push) if push[j] > 0 and big[j]][:3]
            bad = [j for j in np.argsort(push) if push[j] < 0 and big[j]][:3]
            d["view"] = dict(rank=r4(final[i] + .5), good=words(good), bad=words(bad), **{q: r4(v[i]) for q, v in chance.items()})
        else:
            d["noView"] = "new" if adj[t].notna().sum() < 252 else "small"
        books.setdefault(shelf(t), {})[t] = d
    for old in [*OUT.glob("??.json"), *OUT.glob("?.json")]:
        old.unlink()
    for letter, book in books.items():
        (OUT / f"{letter}.json").write_text("{\n" + ",\n".join(f"{json.dumps(t)}:{json.dumps(v, separators=(',', ':'), allow_nan=False)}" for t, v in sorted(book.items())) + "\n}\n")
    (OUT / "lessons.json").write_text(json.dumps(lessons, separators=(",", ":"), allow_nan=False))
    if not quick:
        record(months[now], [(t, d["view"]) for b in books.values() for t, d in b.items() if "view" in d])
    print("written", sum(len(b) for b in books.values()))


def record(month, views):
    """Once a month, save every prediction before its outcome is known."""
    path = KEEP / f"predictions/{month:%Y-%m}.csv"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["made", "ticker", "rank", "beat", "lose"])
            w.writerows([dt.date.today().isoformat(), t, v["rank"], v["beat"], v["lose"]] for t, v in sorted(views))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
