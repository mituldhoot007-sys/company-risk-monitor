"""Turn raw SEC data into the handful of figures we need, using only what was public on a given day.

Why it matters: accounts for a quarter ending in March may not be published until May. Testing
the model on March numbers in April would be cheating ("look-ahead bias"), so every lookup here
ignores anything filed after the `asof` date.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, timedelta

REVENUE = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
           "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"]
EBIT = ["OperatingIncomeLoss"]
PRETAX = ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
          "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"]
INTEREST = ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt",
            "InterestAndDebtExpense", "InterestIncomeExpenseNonoperatingNet", "InterestIncomeExpenseNet"]
CASH = ["CashCashEquivalentsAndShortTermInvestments", "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"]
SHORT_TERM = ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"]
EQUITY = ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "StockholdersEquity"]


@dataclass
class Accounts:
    period_end: date          # date of the balance sheet
    assets: float
    current_assets: float | None
    current_liabilities: float
    liabilities: float
    retained_earnings: float | None
    revenue: float | None     # last 12 months
    ebit: float | None        # operating profit, last 12 months
    interest: float | None    # interest bill, last 12 months
    shares: float
    shares_filed: date
    cash: float | None = None
    cash_flow: float | None = None  # cash made or burned by day-to-day business, last 12 months


def _rows(facts: dict, tag: str, asof: date, space: str = "us-gaap", unit: str = "USD") -> list[dict]:
    """Every value filed for `tag` up to `asof`. Dates are parsed once per company, then reused."""
    store = facts.setdefault("_parsed", {})
    if (space, tag) not in store:
        node = facts.get("facts", {}).get(space, {}).get(tag, {}).get("units", {}).get(unit, [])
        store[space, tag] = [{"start": date.fromisoformat(r["start"]) if "start" in r else None,
                              "end": date.fromisoformat(r["end"]), "val": r["val"],
                              "filed": date.fromisoformat(r["filed"])}
                             for r in node if r.get("form", "").startswith(("10-K", "10-Q", "8-K"))]
    return [r for r in store[space, tag] if r["filed"] <= asof]


def _at(facts: dict, tags: list[str], end: date, asof: date) -> float | None:
    """Balance-sheet value on `end`, in its latest version known by `asof`."""
    for tag in tags:
        rows = [r for r in _rows(facts, tag, asof) if r["end"] == end]
        if rows:
            return float(max(rows, key=lambda r: r["filed"])["val"])
    return None


def last_12_months(facts: dict, tags: list[str], asof: date, newest: date) -> float | None:
    """Sum of the latest 12 months.

    Filings give full years and year-to-date totals, so:
    last 12 months = last full year + this year so far - same stretch of last year.
    """
    best = None
    for tag in tags:
        latest: dict[tuple, dict] = {}
        for r in _rows(facts, tag, asof):
            if r["start"]:
                k = (r["start"], r["end"])
                if k not in latest or r["filed"] > latest[k]["filed"]:
                    latest[k] = r
        rows = list(latest.values())
        for end in sorted({r["end"] for r in rows}, reverse=True)[:6]:
            val = _ttm_at(rows, end)
            if val is not None:
                if best is None or end > best[0]:
                    best = (end, val)
                break
    # Ignore figures the company stopped reporting more than about a year ago.
    if best is None or (newest - best[0]).days > 370:
        return None
    return float(best[1])


def _ttm_at(rows: list[dict], end: date) -> float | None:
    days = lambda r: (r["end"] - r["start"]).days
    here = [r for r in rows if r["end"] == end]
    full = [r for r in here if 345 <= days(r) <= 380]
    if full:
        return full[0]["val"]
    for ytd in sorted((r for r in here if days(r) < 345), key=days, reverse=True):
        year = [r for r in rows if 345 <= days(r) <= 380 and abs((ytd["start"] - r["end"]).days) <= 7]
        prior = [r for r in rows if abs((end - r["end"]).days - 365) <= 10 and abs(days(r) - days(ytd)) <= 10]
        if year and prior:
            return year[0]["val"] + ytd["val"] - prior[0]["val"]
    return None


def _retained(facts: dict, end: date, asof: date) -> float | None:
    """Retained profits. Some firms only publish this once a year, so accept one up to a year older."""
    rows = [r for r in _rows(facts, "RetainedEarningsAccumulatedDeficit", asof) if 0 <= (end - r["end"]).days <= 370]
    return float(max(rows, key=lambda r: (r["end"], r["filed"]))["val"]) if rows else None


def _shares(facts: dict, asof: date) -> tuple[float, date] | None:
    cover = _rows(facts, "EntityCommonStockSharesOutstanding", asof, "dei", "shares")
    avg = _rows(facts, "WeightedAverageNumberOfSharesOutstandingBasic", asof, "us-gaap", "shares") \
        or _rows(facts, "WeightedAverageNumberOfDilutedSharesOutstanding", asof, "us-gaap", "shares")
    sheet = _rows(facts, "CommonStockSharesOutstanding", asof, "us-gaap", "shares")
    newest = lambda rows: max(rows, key=lambda r: (r["end"], r["filed"])) if rows else None
    for r in cover + avg + sheet:
        if 0 < r["val"] < 1e5:  # no listed company has this few shares: the count was typed in thousands
            r["val"] *= 1000
        elif r["val"] > 3e10:  # nor this many: somebody added three zeros
            r["val"] /= 1000
    c, a, s = newest(cover), newest(avg), newest(sheet)
    main = c or s
    fresh = lambda r: r and (asof - r["end"]).days < 400
    if fresh(main) and main["val"] > 0:
        if a and 500 < main["val"] / max(a["val"], 1) < 2000:  # the average was typed in thousands: trust the cover
            return float(main["val"]), main["filed"]
        # Firms with several share classes may list only one on the cover: use the average count then.
        if fresh(a) and a["val"] > 0 and abs((a["filed"] - main["filed"]).days) < 120 and not 0.6 < main["val"] / a["val"] < 1.8:
            return float(a["val"]), a["filed"]
        return float(main["val"]), main["filed"]
    return (float(a["val"]), a["filed"]) if fresh(a) and a["val"] > 0 else None


def accounts_asof(facts: dict, asof: date) -> Accounts:
    """The company's figures exactly as an outsider could have read them on `asof`."""
    ends = [r["end"] for r in _rows(facts, "Assets", asof) if r["end"] > asof - timedelta(days=550)]
    for end in sorted(set(ends), reverse=True):
        assets = _at(facts, ["Assets"], end, asof)
        cur_l = _at(facts, ["LiabilitiesCurrent"], end, asof)
        total_l = _at(facts, ["Liabilities"], end, asof)
        if total_l is None:
            eq = _at(facts, EQUITY, end, asof)
            total_l = assets - eq if eq is not None else None
        if None not in (assets, cur_l, total_l) and assets > 0 and total_l >= cur_l > 0:
            break
    else:
        raise ValueError("balance sheet does not split out bills due within a year")
    sh = _shares(facts, asof)
    if not sh:
        raise ValueError("number of shares not reported")
    interest = last_12_months(facts, INTEREST, asof, end)
    interest = abs(interest) if interest else None
    ebit = last_12_months(facts, EBIT, asof, end)
    if ebit is None:
        pretax = last_12_months(facts, PRETAX, asof, end)
        ebit = pretax + (interest or 0) if pretax is not None else None
    return Accounts(end, assets, _at(facts, ["AssetsCurrent"], end, asof), cur_l, total_l,
                    _retained(facts, end, asof),
                    last_12_months(facts, REVENUE, asof, end), ebit, interest, *sh, _cash(facts, end, asof),
                    last_12_months(facts, ["NetCashProvidedByUsedInOperatingActivities"], asof, end))


def _cash(facts: dict, end: date, asof: date) -> float | None:
    """Cash plus investments that can be sold within a year."""
    both = _at(facts, CASH[:1], end, asof)
    if both is not None:
        return both
    cash = _at(facts, CASH[1:], end, asof)
    return None if cash is None else cash + (_at(facts, SHORT_TERM, end, asof) or 0)
