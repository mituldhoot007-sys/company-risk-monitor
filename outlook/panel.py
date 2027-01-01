"""Turn raw downloads into tidy tables: daily returns, and one row per company per month of facts known at the time."""
import datetime as dt, json
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd
from .download import CACHE, everyone

NY = ZoneInfo("America/New_York")
FILING_LAG = 100      # days after a year ends before we assume its accounts were public
PRICE_FACTS = ["momentum", "half_year", "last_month", "long_run", "jumpiness", "beta", "below_high", "trading", "age"]
MONEY_FACTS = ["size", "earnings_yield", "sales_yield", "book_yield", "cash_yield", "profitability", "asset_growth",
               "sales_growth", "new_shares", "research"]
NEWS_FACTS = ["results_reaction", "boss_changes", "warnings"]
FACTS = PRICE_FACTS + MONEY_FACTS + NEWS_FACTS
WARNINGS = {"1.03", "2.05", "2.06", "3.01", "4.01", "4.02"}


def read(ticker):
    z = np.load(CACHE / f"px/{ticker}.npz")
    day = pd.to_datetime(z["t"], unit="s").normalize()
    f = pd.DataFrame({"close": z["c"], "adj": z["a"], "volume": z["v"]}, index=day)
    f = f[~f.index.duplicated()].dropna(subset=["adj"])
    f = f[(f.adj > 0) & (f.close > 0)]
    splits = [(pd.Timestamp(t, unit="s").normalize(), r) for t, r in z["s"] if r > 0]
    return f, splits


def clean(adj):
    """Remove one-day price errors: a huge jump that is undone straight away."""
    r = adj.pct_change()
    back = (1 + r) * (1 + r.shift(-1)) - 1
    bad = ((r > 1.0) | (r < -.6)) & (back.abs() < .15)
    return adj.mask(bad).ffill()


def load_prices(tickers, calendar):
    adj, close, vol, factor = {}, {}, {}, {}
    for t in tickers:
        if not (CACHE / f"px/{t}.npz").exists():
            continue
        f, splits = read(t)
        if len(f) < 60:
            continue
        adj[t], close[t], vol[t] = clean(f.adj), f.close, f.volume
        k = pd.Series(1.0, index=calendar)          # turns today's share units back into units of that day
        for day, ratio in splits:
            k[k.index < day] *= ratio
        factor[t] = k
    table = lambda d: pd.DataFrame(d).reindex(calendar).astype("float32")
    return table(adj), table(close), table(vol), table(factor)


def reaction_day(accepted, calendar):
    """The first trading day that could react: filings after 4pm in New York count for the next day."""
    t = dt.datetime.fromisoformat(accepted.replace("Z", "+00:00")).astimezone(NY)
    day = pd.Timestamp(t.date()) + pd.Timedelta(days=int(t.hour >= 16))
    i = calendar.searchsorted(day)
    return i if i < len(calendar) else None


def load_filings(who, columns, calendar):
    """One row per filing: company column, day number, item codes, SEC reference."""
    place, rows = {t: i for i, t in enumerate(columns)}, []
    for c in who:
        p = CACHE / f"ev/{c['cik']}.json"
        if c["t"] not in place or not p.exists():
            continue
        for filed, accepted, items, ref in json.loads(p.read_text())["ev"]:
            if filed >= "2004-08-23":                # item codes changed meaning that day
                i = reaction_day(accepted, calendar)
                if i is not None:
                    rows.append((place[c["t"]], i, items, ref))
    return pd.DataFrame(rows, columns=["co", "day", "items", "ref"])


def accounts(who, columns):
    """Yearly accounts per company with the date each year became usable."""
    col = {c["cik"]: c["t"] for c in who if c["t"] in columns}

    def gather(tag):
        out = {}
        for f in CACHE.glob(f"fr/{tag}_CY*.json"):
            for cik, end, val in json.loads(f.read_text()):
                if cik in col:
                    out[col[cik], end] = val
        s = pd.Series(out, dtype=float)
        return s.sort_index() if len(s) else s
    flows = pd.DataFrame({"income": gather("NetIncomeLoss"), "gross": gather("GrossProfit"),
                          "cash": gather("NetCashProvidedByUsedInOperatingActivities"),
                          "spent": gather("PaymentsToAcquirePropertyPlantAndEquipment"),
                          "research": gather("ResearchAndDevelopmentExpense"),
                          "sales": gather("RevenueFromContractWithCustomerExcludingAssessedTax")
                          .combine_first(gather("Revenues")).combine_first(gather("SalesRevenueNet"))})
    flows = flows[flows.income.notna()]
    for name, tag in [("assets", "Assets"), ("equity", "StockholdersEquity")]:
        flows[name] = gather(tag).reindex(flows.index)
    return flows, gather("EntityCommonStockSharesOutstanding")


def asof(series_by_co, months, columns, lag):
    """Month x company table holding the latest value known `lag` days earlier."""
    out = pd.DataFrame(np.nan, index=months, columns=columns, dtype="float64")
    for t, s in series_by_co.groupby(level=0):
        days = pd.to_datetime(s.index.get_level_values(1)) + pd.Timedelta(days=lag)
        x = pd.Series(s.values, index=days).sort_index()
        x = x[~x.index.duplicated(keep="last")]
        v = x.reindex(months, method="ffill")
        age = pd.Series(x.index, index=x.index).reindex(months, method="ffill")
        out[t] = v.where((months - age.values).days < 450).values       # ignore figures over a year old
    return out


def month_ends(calendar, start="1995-01-01"):
    s = pd.Series(calendar, index=calendar)
    return pd.DatetimeIndex(s[s.index >= start].groupby([s[s.index >= start].index.year, s[s.index >= start].index.month]).max())


def abnormal(ret, market):
    """Daily move beyond what the market's own move explains, using each company's past-year link to the market."""
    m = market.astype("float32")
    mm = m.rolling(252, min_periods=60)
    beta = (ret.mul(m, axis=0).rolling(252, min_periods=60).mean() - ret.rolling(252, min_periods=60).mean().mul(mm.mean(), axis=0)).div(mm.var(ddof=0), axis=0)
    beta = (beta.clip(-1, 4) * .7 + .3).fillna(1).astype("float32")
    return ret - beta.shift(1).fillna(1).mul(m, axis=0), beta


def facts(adj, close, vol, factor, beta, abn, filings, flows, shares, months):
    """Dictionary of month x company tables. Everything uses data up to that month end only."""
    at = lambda x: x.reindex(months)
    ret = adj.pct_change(fill_method=None)
    f = {"momentum": at(adj.shift(21) / adj.shift(252) - 1), "half_year": at(adj.shift(21) / adj.shift(126) - 1),
         "last_month": at(adj / adj.shift(21) - 1), "long_run": at(adj.shift(252) / adj.shift(1008) - 1),
         "jumpiness": at(ret.rolling(126, min_periods=60).std()), "beta": at(beta),
         "below_high": at(adj / adj.rolling(252, min_periods=60).max() - 1),
         "trading": at(np.log10((close * vol).rolling(63, min_periods=30).median() + 1))}
    first = adj.notna().idxmax()
    f["age"] = pd.DataFrame({t: np.log1p(np.maximum((months - first[t]).days, 0) / 365) for t in adj}, index=months)
    cols = adj.columns
    known = {k: asof(flows[k].dropna(), months, cols, FILING_LAG) for k in flows}
    prior = {k: asof(flows[k].dropna(), months, cols, FILING_LAG + 365) for k in ("assets", "sales")}
    k_days = pd.Series(shares.values, index=shares.index)
    units = [(t, e, v * factor[t].asof(pd.Timestamp(e))) if t in factor and pd.Timestamp(e) >= factor.index[0] else (t, e, v)
             for (t, e), v in k_days.items()]        # share counts restated in today's units
    now = pd.Series({(t, e): v for t, e, v in units})
    count, before = asof(now, months, cols, 45), asof(now, months, cols, 45 + 365)
    size = (count * at(close)).where(lambda x: x > 1e6)
    f["size"] = np.log10(size)
    f["earnings_yield"], f["sales_yield"] = known["income"] / size, known["sales"] / size
    f["book_yield"], f["cash_yield"] = known["equity"] / size, (known["cash"] - known["spent"].fillna(0)) / size
    f["profitability"] = known["gross"].fillna(known["income"]) / known["assets"]
    f["asset_growth"], f["sales_growth"] = known["assets"] / prior["assets"] - 1, known["sales"] / prior["sales"] - 1
    f["new_shares"] = count / before - 1
    f["research"] = known["research"] / size
    n, d = len(adj.index), len(cols)
    three = (abn + abn.shift(-1).fillna(0)).values   # the day of the news and the next one
    jump, boss, warn = np.full((n, d), np.nan, "float32"), np.zeros((n, d), "float32"), np.zeros((n, d), "float32")
    for co, day, items, _ in filings.itertuples(index=False):
        codes = set(items.split(","))
        if "2.02" in codes and day + 1 < n:
            jump[day + 1, co] = three[day, co]
        boss[day, co] += "5.02" in codes
        warn[day, co] += bool(codes & WARNINGS)
    day_table = lambda x: pd.DataFrame(x, index=adj.index, columns=cols)
    f["results_reaction"] = at(day_table(jump).ffill(limit=70))
    f["boss_changes"], f["warnings"] = (at(day_table(x).rolling(252, min_periods=1).sum()) for x in (boss, warn))
    alive = at(adj.notna() & (adj.notna().rolling(260, min_periods=1).sum() > 200))
    traded = at(close * factor)                      # the price people actually saw that day
    usable = alive & (traded >= 2) & (f["trading"] >= 5.7)   # at least $2 a share and about $500,000 a day
    return {k: f[k].astype("float32") for k in FACTS}, usable
