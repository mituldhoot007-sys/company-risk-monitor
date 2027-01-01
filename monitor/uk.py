"""Weekly job: read the accounts of companies listed in London.   Usage: python -m monitor.uk

UK listed companies must publish yearly accounts with each figure labelled so computers can read it.
XBRL International collects those files at filings.xbrl.org and lets anyone use them. This job:

1. Asks that library which UK filings are new since last week, and downloads only those.
2. Keeps the handful of labelled figures we need, exactly as published, in data/uk_filings.json.
3. `companies()` turns them into the same Accounts records the US companies use, so one rating fits both.

Nothing is estimated. If a company did not label a figure we need, it is listed but not rated.
"""
from __future__ import annotations
import csv, json, math, re, sys, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import requests
from . import prices, sources
from .accounts import Accounts
from .universe import pack

SITE = "https://filings.xbrl.org"
OUT = sources.ROOT / "data/uk_filings.json"
TICKERS = sources.ROOT / "data/uk_tickers.csv"  # which London ticker belongs to which company, checked by hand
VERSION = 3  # raise this when figures() learns to read more, so that failed filings are tried again
LATE = 490  # UK firms publish once a year and have four months to do it, so figures can be 16 months old

# Our name -> the official labels (IFRS) it can appear under, best first.
POINT = {"assets": ["Assets"], "later_assets": ["NoncurrentAssets"], "current_assets": ["CurrentAssets"], "current_liabilities": ["CurrentLiabilities"],
         "liabilities": ["Liabilities"], "later_liabilities": ["NoncurrentLiabilities"], "equity": ["Equity", "NetAssetsLiabilities"],
         "retained": ["RetainedEarnings"], "cash": ["CashAndCashEquivalents"],
         "shares": ["NumberOfSharesOutstanding"]}
YEAR = {"revenue": ["Revenue", "RevenueFromContractsWithCustomers"], "operating": ["ProfitLossFromOperatingActivities"],
        "pretax": ["ProfitLossBeforeTax"], "interest": ["InterestExpense", "FinanceCosts"],
        "cash_flow": ["CashFlowsFromUsedInOperatingActivities"],
        "owners_profit": ["ProfitLossAttributableToOrdinaryEquityHoldersOfParentEntity",
                          "ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
        "stopped": ["ProfitLossFromDiscontinuedOperations"],
        "eps": ["BasicEarningsLossPerShare", "BasicAndDilutedEarningsLossPerShare"],
        "eps_continuing": ["BasicEarningsLossPerShareFromContinuingOperations",
                           "BasicAndDilutedEarningsLossPerShareFromContinuingOperations"], "average_shares": ["WeightedAverageShares"]}
STANDARD = {"concept", "entity", "period", "unit", "language", "noteId"}
RETAINED = {"ifrs-full:ComponentsOfEquityAxis": "ifrs-full:RetainedEarningsMember"}


def _day(stamp: str) -> date:
    """The files write 31 December as midnight at the start of 1 January."""
    d = date.fromisoformat(stamp[:10])
    return d - timedelta(days=1) if stamp[10:19] in ("", "T00:00:00") else d


def figures(doc: dict) -> dict:
    """Pick our figures out of one filing. Raises ValueError if there is no usable balance sheet."""
    point, year, retained, columns = {}, {}, {}, {}
    for f in doc.get("facts", {}).values():
        dims = f.get("dimensions", {})
        space, _, tag = dims.get("concept", "").partition(":")
        if space != "ifrs-full" or "unit" not in dims or f.get("value") in (None, ""):
            continue
        extra = {k: v for k, v in dims.items() if k not in STANDARD}
        try:
            val = float(f["value"])
        except ValueError:
            continue
        digits = f.get("decimals")
        digits = len(str(f["value"]).partition(".")[2]) if digits is None else digits
        row = (digits, val, dims["unit"])
        start, _, end = dims["period"].partition("/")
        if not end:
            if not extra:
                point.setdefault((tag, _day(start)), []).append(row)
            elif extra == RETAINED and tag == "Equity":
                retained.setdefault(_day(start), []).append(row)
        elif not extra and 345 <= (date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days <= 385:
            year.setdefault((tag, _day(end)), []).append(row)
        elif "PerShare" in tag and len(extra) == 1 and re.search("reported|statutory|total", str(*extra.values()).lower()):
            columns.setdefault((tag, _day(end)), []).append(row)  # some firms show official and "adjusted" results side by side
    # Some balance sheets show net assets at the bottom and never a total for assets, only its two halves.
    year = columns | year
    ends = [d for t, d in point if t == "CurrentLiabilities" and (("Assets", d) in point or
            ("CurrentAssets", d) in point and ("NoncurrentAssets", d) in point)]
    if not ends:
        raise ValueError("layout")
    day = max(ends)
    money = max(point["CurrentLiabilities", day])[2]
    best = lambda rows, ok: max((r for r in rows if ok(r[2])), default=None, key=lambda r: r[0])
    out = {"end": day.isoformat(), "currency": money.rpartition(":")[2]}
    cash_units, count_units = (lambda u: u == money), (lambda u: u.endswith("shares") and "/" not in u)
    for group, book in ((POINT, point), (YEAR, year)):
        for name, tags in group.items():
            ok = count_units if name in ("shares", "average_shares") else \
                (lambda u: u.startswith(money + "/")) if name.startswith("eps") else cash_units
            hit = next((r for r in (best(book.get((t, day), []), ok) for t in tags) if r), None)
            if hit:
                out[name] = hit[1]
                if name.startswith("eps"):
                    out[name.replace("eps", "eps_digits")] = hit[0]
    if "retained" not in out and (r := best(retained.get(day, []), cash_units)):
        out["retained"] = r[1]
    if "eps" not in out and "eps_continuing" in out and not out.get("stopped"):
        out |= {"eps": out["eps_continuing"], "eps_digits": out["eps_digits_continuing"]}  # nothing was sold or closed, so the two are the same
    if "assets" not in out:
        out["assets"] = out["current_assets"] + out["later_assets"]
    return out


def share_count(f: dict) -> float | None:
    """Shares in issue. Few UK firms label the count itself, but all label two figures that give it away:
    profit for shareholders, and that profit per share. Dividing one by the other gives the average
    count over the year. Published profit per share is rounded, so skip it when rounding could
    shift the answer by more than 3%."""
    for k in ("shares", "average_shares"):
        if f.get(k, 0) > 1e5:
            return f[k]
    eps, profit = f.get("eps"), f.get("owners_profit")
    if not eps or not profit or eps * profit < 0:
        return None
    digits = max(f["eps_digits"], len(f"{eps:.6f}".rstrip("0").partition(".")[2]))  # trust the figure over its rounding label
    if digits < 2:
        return None  # nobody rounds to 10p a share: this is pence labelled as pounds by mistake
    if 0.5 * 10 ** -digits / abs(eps) > 0.03:
        return None
    n = profit / eps
    return n if 1e5 < n < 1e12 else None


def accounts(f: dict, known: date) -> Accounts:
    total = f.get("liabilities")
    if total is None and "later_liabilities" in f:
        total = f["current_liabilities"] + f["later_liabilities"]
    if total is None and "equity" in f:
        total = f["assets"] - f["equity"]
    if total is None or not total >= f["current_liabilities"] > 0:
        raise ValueError("layout")
    if "equity" in f and abs(f["assets"] - total - f["equity"]) > 0.02 * f["assets"]:
        raise ValueError("layout")  # the parts don't add up, so something sits outside the labels we read
    n = share_count(f)
    if not n:
        raise ValueError("shares")
    interest = abs(f["interest"]) if f.get("interest") else None
    ebit = f.get("operating")
    if ebit is None and "pretax" in f:
        ebit = f["pretax"] + (interest or 0)
    end = date.fromisoformat(f["end"])
    # The count is an average over the year, so any share split after the year ended still has to be applied.
    return Accounts(end, f["assets"], f.get("current_assets"), f["current_liabilities"], total, f.get("retained"),
                    f.get("revenue"), ebit, interest, n, end, f.get("cash"), f.get("cash_flow"))


def companies(today: date) -> list[dict]:
    """UK companies in the same shape as data/universe.json, plus the currency and a link to the report."""
    filed, out = json.loads(OUT.read_text()), []
    for row in csv.DictReader(TICKERS.open()):
        c = {"cik": None, "t": row["ticker"], "also": [], "name": row["name"], "industry": row["industry"],
             "why": row["why"] or None, "court": None, "snaps": [], "currency": None, "quote": row["quote"], "report": None}
        problem = "missing"
        for f in sorted(filed.get(row["lei"], []), key=lambda f: (f["added"], f.get("end", ""))):
            c["report"] = SITE + f["report"]
            if c["why"]:
                continue
            problem = f.get("error")
            try:
                a = None if problem else accounts(f, date.fromisoformat(f["added"]))
            except ValueError as e:
                problem = str(e)
            if problem:
                continue
            if c["currency"] not in (None, f["currency"]):
                c["snaps"] = []  # switched currency: older figures no longer compare
            c["currency"] = f["currency"]
            c["snaps"].append([f["added"], pack(a)])
            c["earned"] = [f.get("owners_profit") or 0, f.get("eps_digits") or 0]
            newest = a.period_end
        if not c["why"]:
            if problem:  # if the newest report can't be used, last year's is no substitute
                c["why"], c["snaps"] = problem, []
            elif (today - newest).days > LATE:
                c["why"], c["snaps"] = "late", []
        out.append(c)
    return out


def same_units(closes: dict) -> dict:
    """Yahoo sometimes slips between pence and pounds for a few days. A jump of about 100 times that is
    undone later is such a slip, so put every day on the scale used on most recent days."""
    shift, last, scale = 0, None, {}
    for d in sorted(closes):
        if last:
            jump = math.log10(closes[d] / last)
            shift += 2 if jump > 1.8 else -2 if jump < -1.8 else 0
        last, scale[d] = closes[d], shift
    recent = [scale[d] for d in sorted(scale)[-30:]]
    usual = Counter(recent).most_common(1)[0][0] if recent else 0
    return {d: p * 10 ** (usual - scale[d]) for d, p in closes.items()}


def doubtful(c: dict, closes: dict, splits: list) -> bool:
    """Is there a sign that the share count doesn't belong with the price?"""
    added, row = date.fromisoformat(c["snaps"][-1][0]), c["snaps"][-1][1]
    if any(date.fromisoformat(d) > date.fromisoformat(row[0]) and f < 0.5 for d, f in splits):
        return True  # merging shares into fewer ones usually comes with a rescue that creates many new ones
    near = [d for d in closes if 0 <= (d - added).days <= 30]
    if not near:
        return False
    # A year's profit worth over half the company means profit per share was labelled 100 times too big.
    # Big losses can be real, so there we also need a figure too rounded to have been worked out in pence.
    profit, digits = c["earned"]
    share = abs(profit) / (closes[min(near)] * row[9])
    return share > 0.5 and (profit > 0 or digits <= 2)


def plunged(closes: dict) -> bool:
    """Did the price lose over 60% in one day? That is usually a rescue selling many new shares cheaply, which
    yearly accounts can't show yet (Capita and Vistry, November 2026). The old share count would mislead."""
    px = [closes[d] for d in sorted(closes)][-260:]
    return any(b < 0.4 * a for a, b in zip(px, px[1:]))


def in_accounts_currency(found: list[dict], closes: dict, fx: dict) -> dict:
    """London prices are mostly in pence, while some firms report in dollars or euros. Restate each
    price in the currency of the accounts at the latest exchange rate, so that exchange-rate moves
    don't look like share-price moves. `fx` is the value of one unit of each currency in pounds."""
    out = {}
    for c in found:
        px = closes.get(c["t"])
        if not px or c["currency"] not in fx:
            continue
        unit = 0.01 if c["quote"] == "GBp" else fx[c["quote"]]
        out[c["t"]] = {d: p * unit / fx[c["currency"]] for d, p in same_units(px).items()}
    return out


def exchange_rates(currencies: set[str]) -> dict:
    """Value of one unit of each currency in pounds."""
    pairs = {f"{c}GBP=X": c for c in currencies - {"GBP"}}
    got = prices.closes(list(pairs))
    return {"GBP": 1.0} | {pairs[t]: px[max(px)] for t, px in got.items()}


# ---- downloading ----
_s = requests.Session()
_s.headers["User-Agent"] = "default-risk-monitor"


def _get(path: str, tries: int = 12) -> dict | None:
    """The library is run for free and is sometimes slow to answer, so ask again patiently."""
    for i in range(tries):
        try:
            r = _s.get(SITE + path, timeout=60)
            if r.status_code == 200:
                time.sleep(0.5)
                return r.json()
            if r.status_code == 404:
                return None
        except (requests.RequestException, ValueError):
            pass
        time.sleep(5)
    raise RuntimeError(f"no answer for {path}")


def newest_filings(today: date, years: int = 3) -> dict:
    """LEI (official company number) -> its latest version of each year's UK filing."""
    found: dict = {}
    for y in range(today.year - years + 1, today.year + 1):
        doc = _get(f"/indexes/filings-{y}.json")
        if not doc:
            continue
        names = {i["id"]: i["attributes"] for i in doc["included"] if i["type"] == "entity"}
        for x in doc["data"]:
            a = x["attributes"]
            if a["country"] != "GB" or not a["json_url"]:
                continue
            e = names[x["relationships"]["entity"]["data"]["id"]]
            year = found.setdefault(e["identifier"], {"name": e["name"], "by_end": {}})["by_end"]
            if a["period_end"] not in year or a["date_added"] > year[a["period_end"]]["date_added"]:
                year[a["period_end"]] = a
    return found


def main() -> None:
    today = date.today()
    have = json.loads(OUT.read_text()) if OUT.exists() else {}
    library = newest_filings(today)
    want = {r["lei"] for r in csv.DictReader(TICKERS.open()) if not r["why"]} if TICKERS.exists() else set(library)
    print(f"{len(library)} UK filers in the library, {len(want)} wanted", flush=True)
    stop = time.time() + 150 * 60
    todo = []
    for lei in want & set(library):
        ends = sorted(library[lei]["by_end"].items(), reverse=True)[:2]
        keep = {f["id"]: f for f in have.get(lei, [])}
        have[lei] = []
        for age, (end, a) in enumerate(ends):  # this year's report first, then last year's
            f = keep.get(a["fxo_id"])
            if f and f["sha"] == a["sha256"][:12] and (f.get("v") == VERSION or "error" not in f and share_count(f)):
                have[lei].append(f)
            else:
                todo.append((age, lei, a))
    todo.sort(key=lambda x: x[:2])
    print(f"{len(todo)} to read", flush=True)
    done, failed = [], []

    def work(job: tuple) -> None:
        _, lei, a = job
        if time.time() > stop or len(failed) > 40:
            return
        f = {"id": a["fxo_id"], "sha": a["sha256"][:12], "v": VERSION, "added": a["date_added"][:10], "report": a["viewer_url"] or a["report_url"]}
        try:
            f |= figures(_get(a["json_url"]) or {})
        except ValueError as e:
            f["error"] = str(e)
        except RuntimeError as e:
            failed.append(a["fxo_id"])
            print(e, flush=True)
            return
        have[lei].append(f)
        done.append(lei)
        if len(done) % 20 == 0:
            print(f"  {len(done)} read", flush=True)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(work, todo))
    have = {k: sorted(v, key=lambda f: f["id"]) for k, v in have.items() if v}
    OUT.write_text("{\n" + ",\n".join(f"{json.dumps(k)}:{json.dumps(have[k], separators=(',', ':'))}" for k in sorted(have)) + "\n}\n")
    print(f"read {len(done)} new filings, {len(failed)} failed, {len(have)} companies saved")
    if len(failed) > 40:
        sys.exit("The library stopped answering. What we have is saved, and the next run carries on from there.")


if __name__ == "__main__":
    main()
