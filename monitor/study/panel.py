"""Step 2: line up accounts and share prices into one row per company per quarter.

Each row holds only what was public that day, plus what happened next. Output: data/study/panel.csv.gz,
which is in the project, so step 3 runs without downloading anything.
"""
from __future__ import annotations
import collections, gzip, json, math, re
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
import numpy as np
import pandas as pd
from .. import models, sources
from ..accounts import accounts_asof
from .collect import DIR, chosen

OUT = sources.ROOT / "data/study/panel.csv.gz"
DAYS = [date(y, m, 1) for y in range(2010, 2027) for m in (2, 5, 8, 11) if date(y, m, 1) >= date(2010, 8, 1)]
LEADS = {365: "12 months", 182: "6 months", 91: "3 months"}

# --- Price files name shares in capitals with abbreviations, so companies are matched on their distinctive words.
NOISE = set("""INC CORP CORPORATION INCORPORATED CO COMPANY LTD LIMITED PLC LLC LP THE COM COMMON STOCK STK NEW DEL CL A B C SHS SH
PAR CLASS DE MD NV TX CA NY SHARES ORD NPV USD HLDG HLDGS HOLDINGS HOLDING HLDGE GROUP GRP AND OF N V S SA AG""".split())
NOT_SHARES = re.compile(r"\b(PFD|PREF\w*|WT|WTS|WARRANT\w*|RTS|RIGHTS?|UNIT|UNITS|NOTES?|DEB|BD|BOND|ETF|FUND|FD|CONV|CVR|PERPETUAL|DEP)\b")


def words(name: str) -> list[str]:
    s = re.sub(r"/[A-Z]{2,}/?", " ", name.upper())
    s = re.sub(r"[^A-Z0-9]+", " ", re.sub(r"\(.*?(\)|$)", " ", re.sub(r"[.'’]", "", s)))
    return [w for w in s.split() if w not in NOISE] or s.split()


def same(a: list[str], b: list[str]) -> bool:
    n = min(len(a), len(b))
    for x, y in zip(a, b):
        short = min(len(x), len(y))
        if x != y and not (short >= (4 if n > 1 else 7) and (x.startswith(y) or y.startswith(x))):
            return False
    shorter = a if len(a) < len(b) else b
    return len(a) == len(b) or (n >= 2 and sum(map(len, shorter)) >= 9 and abs(len(a) - len(b)) == 1)


def share_lines(px: pd.DataFrame) -> dict:
    idx = collections.defaultdict(list)
    g = px.groupby("cusip", observed=True)
    for cusip, desc, n in zip(g.desc.last().index, g.desc.last(), g.size()):
        w = words(str(desc))
        if n >= 5 and w and not NOT_SHARES.search(str(desc).upper()):
            idx[w[0][:4]].append((w, cusip))
    return idx


def cusips_of(company: dict, idx: dict) -> set[str]:
    names = [words(n) for n in [company["name"]] + company["former"]]
    return {c for n in names if n for w, c in idx.get(n[0][:4], []) if same(n, w)}


# --- One company on one day
def market(lines: list, asof: date) -> dict | None:
    """Price, yearly swing and year's move, from whichever share line has the most prices in the past year."""
    best = None
    for d, p in lines:
        i = np.searchsorted(d, np.datetime64(asof), "right")
        j = np.searchsorted(d, np.datetime64(asof - timedelta(days=378)))
        lag = (asof - d[i - 1].item()).days if i else 999
        if lag <= 35 and (best is None or i - j > len(best[1])):
            best = d[j:i], p[j:i], d, p
    if best is None or len(best[1]) < 12:
        return None
    d, p, all_d, all_p = best
    years, moves = np.diff(d).astype("timedelta64[D]").astype(float) / 365.25, np.diff(np.log(p))
    if years.sum() < 0.45:
        return None
    real = np.abs(moves) < math.log(3.5)  # a bigger weekly jump is a share split, not the market
    return {"px": float(p[-1]), "vol": math.sqrt((moves[real] ** 2).sum() / years[real].sum()),
            "change": math.exp(moves[real].sum()) - 1, "line": (all_d, all_p)}


def check(facts: dict, line: tuple, equity: float, day: date) -> bool:
    """Does price x shares match the value the company itself reported for shares held by outsiders?
    Companies often mistype that value by thousands or millions, which we forgive."""
    dei = facts["facts"].get("dei", {})
    known = lambda tag, unit: [r for r in dei.get(tag, {}).get("units", {}).get(unit, []) if r["filed"] <= day.isoformat() and r["val"]]
    gap = lambda a, b: abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
    floats, counts = sorted(known("EntityPublicFloat", "USD"), key=lambda r: (r["end"], r["filed"])), known("EntityCommonStockSharesOutstanding", "shares")
    for f in reversed(floats):
        i = np.searchsorted(line[0], np.datetime64(date.fromisoformat(f["end"]) + timedelta(days=10))) - 1
        if i < 0 or gap(line[0][i].item().isoformat(), f["end"]) > 30 or not counts:
            continue
        n = min(counts, key=lambda r: gap(r["end"], f["end"]))
        if gap(n["end"], f["end"]) < 300:
            r = line[1][i] * n["val"] / f["val"]
            return any(0.5 <= r / k <= 8 for k in (1, 1e3, 1e-3, 1e6, 1e-6, 1e9))
    return not floats or 0.02 <= equity / floats[-1]["val"] <= 15


def snapshot(facts: dict, lines: list, day: date) -> dict | None:
    m = market(lines, day)
    if not m:
        return None
    try:
        a = accounts_asof(facts, day)
    except (ValueError, TypeError, KeyError):
        return None
    equity = m["px"] * a.shares
    if (day - a.period_end).days > 300 or equity <= 0 or not check(facts, m["line"], equity, day):
        return None
    rate = RATES[max(k for k in RATES if k <= day)] / 100
    try:
        d = models.merton(equity, max(m["vol"], 0.05), a.current_liabilities + 0.5 * (a.liabilities - a.current_liabilities), rate)["distance"]
    except (ValueError, OverflowError, ZeroDivisionError):
        return None
    return {"day": day, "distance": d, "borrowed": a.liabilities / (a.liabilities + equity), "cover": models.coverage(a),
            "change": m["change"], "z": models.altman_z(a, equity), "equity": equity / 1e6, "revenue": (a.revenue or 0) / 1e6}


def one_company(job: tuple) -> list[dict]:
    r, lines, failed = job
    path = DIR / f"facts/{r['cik']}.json.gz"
    if not path.exists() or not lines:
        return []
    facts = json.load(gzip.open(path, "rt"))
    days = [(d, "") for d in DAYS if not failed or d < failed]
    if failed:
        days += [(failed - timedelta(days=n), label) for n, label in LEADS.items()]
    rows = []
    for day, lead in days:
        s = snapshot(facts, lines, day)
        if s:
            rows.append({"cik": r["cik"], "name": r["name"], "failed": failed, "lead": lead, **s})
    return rows


def start(rates: dict) -> None:
    global RATES
    RATES = rates


def main() -> None:
    px = pd.read_pickle(DIR / "px.pkl")
    idx, (bust, rest) = share_lines(px), chosen()
    found = {r["cik"]: cusips_of(r, idx) for r in bust + rest}
    px = px[px.cusip.isin(set().union(*found.values()))].sort_values(["cusip", "d"])
    line = {c: (g.d.values.astype("datetime64[D]"), g.px.values) for c, g in px.groupby("cusip", observed=True)}
    first = lambda r: date.fromisoformat(min(h for h in r["hits"] if h > "2010-06"))
    jobs = [(r, [line[c] for c in sorted(found[r["cik"]]) if c in line], first(r) if r["hits"] else None) for r in bust + rest]
    with ProcessPoolExecutor(4, initializer=start, initargs=(sources.fred("DGS1"),)) as ex:
        rows = [x for part in ex.map(one_company, jobs, chunksize=8) for x in part]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).round({"distance": 3, "borrowed": 4, "cover": 2, "change": 4, "z": 2, "equity": 1, "revenue": 1}).to_csv(OUT, index=False)
    print(len(bust), "listed companies that went bankrupt,", len(rest), "that did not,", len(rows), "rows")


if __name__ == "__main__":
    main()
