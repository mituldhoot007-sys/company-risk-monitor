"""Daily job: rate every company and write docs/companies/data.json for the page.

Usage: python -m monitor.build
"""
from __future__ import annotations
import csv, json, math, sys
from datetime import date, datetime, timedelta, timezone
from . import learn, prices, sources, uk
from .quiz import checker_pick
from .score import CUTS, LEVELS, LIMITS, rate_company, weights
from .universe import OUT as UNIVERSE, unpack

GROUPS = {"AAA": "BAMLC0A1CAAA", "AA": "BAMLC0A2CAA", "A": "BAMLC0A3CA", "BBB": "BAMLC0A4CBBB",
          "BB": "BAMLH0A1HYBB", "B": "BAMLH0A2HYB", "CCC": "BAMLH0A3HYC"}
# Interest cover -> estimated credit grade. Source: Prof. A. Damodaran, NYU Stern, January 2026.
GRADE = [(6.5, "AA"), (3.0, "A"), (2.5, "BBB"), (2.0, "BB"), (1.25, "B"), (-math.inf, "CCC")]


def grade(cov: float | None) -> str | None:
    if cov is None:
        return None
    return "AAA" if cov > 8.5 else next(g for cut, g in GRADE if cov >= cut)


def mood(series: dict) -> dict:
    """Is the extra cost of borrowing unusual compared with its own past year?"""
    days = sorted(series)
    now = series[days[-1]]
    past = [series[d] for d in days[:-1] if d >= days[-1] - timedelta(days=365)]
    m = sum(past) / len(past)
    sd = math.sqrt(sum((x - m) ** 2 for x in past) / (len(past) - 1)) or 1e-9
    return {"now": now, "date": days[-1].isoformat(), "avg": round(m, 2), "z": round((now - m) / sd, 2)}


SITE = sources.ROOT / "docs/companies"
COLS = ["t", "name", "industry", "level", "score", "distance", "cushion", "borrowed", "cover", "points", "equity", "vol", "bills",
        "ebit", "interest", "runway", "accounts", "price", "trend", "history", "court", "cik", "owes", "change", "currency", "rate", "report"]


def well_known() -> list[dict]:
    return list(csv.DictReader((sources.ROOT / "companies.csv").open()))


def runway_months(a) -> float | None:
    """For a business that burns cash: how many months its cash lasts at last year's pace."""
    if a.cash is None or a.cash_flow is None:
        return None
    if a.cash_flow >= 0:
        return -1  # brings in more than it spends
    return a.cash / -a.cash_flow * 12


def adds_up(c: dict, a, px: dict) -> bool:
    """Companies report the value of shares held by outsiders. If our sum is far below it (or wildly
    above), the share count and the price do not belong together, as with some foreign shares.
    Some type that value with three zeros too many or too few. We forgive that when the company's
    market value also looks sensible next to everything it owns."""
    if any(d > a.period_end and f > 1 and abs(f * 20 - round(f * 20)) > 0.01 for d, f in px["splits"]):
        return False  # an odd "split" such as 6.665 is really a spin-off: the accounts describe the old, larger firm
    if not c.get("float") or not c["float"][1]:
        return True
    d, value = date.fromisoformat(c["float"][0]), c["float"][1]
    near = [k for k in px["closes"] if k <= d]
    if not near or (d - max(near)).days > 10:
        return True
    shares = a.shares * math.prod(f for sd, f in px["splits"] if sd > a.shares_filed)
    ours = px["closes"][max(near)] * shares
    if a.shares < 1e6 and 0.35 < ours * 1000 / value < 12 and 0.02 < ours * 1000 / a.assets < 50:
        a.shares *= 1000  # the count was typed in thousands
        return True
    if 0.35 < ours / value < 12:
        return True
    return 0.02 < ours / a.assets < 50 and any(0.35 < ours / (value * k) < 12 for k in (1000, 0.001))


def rate_all(universe: list[dict], px: dict, splits: dict, gov: dict, today: date) -> tuple[list, list]:
    rows, unrated = [], []
    days = [today - timedelta(days=round(b * 30.44)) for b in range(12, 0, -1)]
    r = lambda x, n=2: None if x is None else round(x, n)
    for c in universe:
        label = {"t": c["t"], "name": c["name"]}
        why = c["why"]
        if not why and c["t"] not in px:
            why = "price"
        if why:
            unrated.append({**label, "why": why, "court": c["court"]})
            continue
        rates = gov[c.get("currency") or "USD"]
        p = {"closes": px[c["t"]], "splits": [(date.fromisoformat(d), f) for d, f in splits.get(c["t"], ["", []])[1]]}
        snaps = [(date.fromisoformat(d), unpack(s)) for d, s in c["snaps"]]
        try:
            latest = snaps[-1][1]
            if not adds_up(c, latest, p):
                raise ValueError("figures")
            for _, a in snaps[:-1]:
                adds_up(c, a, p)  # repairs the same typing mistake in older filings
            now = rate_company(latest, p, sources.rate_on(rates, today), today)
        except (ValueError, ZeroDivisionError) as e:
            why = "figures" if str(e) == "figures" else "price" if "price" in str(e) else "figures"
            unrated.append({**label, "why": why, "court": c["court"]})
            continue
        hist, levels = [], []
        for d in days:
            known = [a for k, a in snaps if k <= d]
            try:
                h = rate_company(known[-1], p, sources.rate_on(rates, d), d)
                hist.append(r(h["distance"], 1))
                levels.append(h["level"])
            except (ValueError, IndexError, ZeroDivisionError):
                hist.append(None)
                levels.append(None)
        trend = "steady"
        if levels[-3]:
            step = LEVELS.index(now["level"]) - LEVELS.index(levels[-3])
            drift = now["distance"] - hist[-3]
            trend = "worse" if step > 0 or drift < -1 else "better" if step < 0 or drift > 1 else "steady"
        pt = now["points"]
        rows.append([c["t"], c["name"], c["industry"], now["level"], r(now["score"], 3), r(now["distance"]), r(now["cushion"]),
                     r(now["borrowed"], 3), r(now["coverage"], 1), [pt[k] for k in pt],
                     r(now["equity"] / 1e6, 1), r(now["vol"], 3), r(now["bills"] / 1e6, 1),
                     r(now["ebit"] and now["ebit"] / 1e6, 1), r(now["interest"] and now["interest"] / 1e6, 1),
                     r(runway_months(latest), 0), now["accounts_date"].isoformat(), now["price_day"].isoformat(),
                     trend, hist + [r(now["distance"], 1)], c["court"], c["cik"], r(now["liabilities"] / 1e6, 1), r(now["change"], 3),
                     *([c["currency"], r(now["rate"], 4), c["report"]] if c.get("currency") else [None] * 3)])
    return rows, unrated


def note_changes(rows: list, today: date) -> None:
    """Keep a dated record of every rating change. Later, this is the honest test of the whole idea."""
    path, book = sources.ROOT / "data/rating_changes.csv", {}
    if path.exists():
        for line in path.read_text().splitlines()[1:]:
            _, t, _, new = line.split(",")
            book[t] = new
    else:
        path.write_text("date,ticker,from,to\n")
    with path.open("a") as f:
        for r in rows:
            if book.get(r[0]) != r[3]:
                f.write(f"{today},{r[0]},{book.get(r[0], '')},{r[3]}\n")


def rate_uk(splits: dict, gov: dict, today: date) -> tuple[list, list]:
    """Companies listed in London, with the same rating. Money stays in the currency of their own accounts."""
    found = uk.companies(today)
    wanted = [c["t"] for c in found if not c["why"]]
    closes = prices.closes(wanted)
    print(f"UK prices for {len(closes)} of {len(wanted)} companies", flush=True)
    if len(closes) < 0.7 * len(wanted):
        raise RuntimeError("too few prices")
    splits = splits | prices.refresh_splits(wanted, how_many=max(70, sum(t not in splits for t in wanted)))
    prices.spot_new_splits(closes, splits)
    pounds = sources.fred("IUDSOIA")  # Bank of England overnight rate (SONIA): no free daily one-year UK rate
    fx = uk.exchange_rates({c["currency"] for c in found if c["currency"]} | {"USD", "EUR"})
    px = uk.in_accounts_currency(found, closes, fx)
    for c in found:
        if not c["why"] and c["t"] in px and uk.doubtful(c, px[c["t"]], splits.get(c["t"], ["", []])[1]):
            c["why"] = "figures"
        elif not c["why"] and c["t"] in px and uk.plunged(px[c["t"]]):
            c["why"] = "plunge"
    return rate_all(found, px, splits, {cur: gov.get(cur, pounds) for cur in fx}, today)


def main() -> None:
    today = date.today()
    gov = {"USD": sources.fred("DGS1")}
    spreads = {g: sources.fred(s) for g, s in GROUPS.items()}
    junk = sources.fred("BAMLH0A0HYM2")
    universe = json.loads(UNIVERSE.read_text())
    wanted = [c["t"] for c in universe if not c["why"]]
    px = prices.closes(wanted)
    print(f"prices for {len(px)} of {len(wanted)} companies", flush=True)
    if len(px) < 0.7 * len(wanted):
        sys.exit("Too few prices today, keeping the last good page")
    splits = prices.refresh_splits(wanted, how_many=700)
    prices.spot_new_splits(px, splits)
    rows, unrated = rate_all(universe, px, splits, gov, today)
    try:  # a problem with the UK data must never take the US ratings down with it
        more = rate_uk(splits, gov, today)
        rows, unrated = rows + more[0], unrated + more[1]
    except Exception as e:
        print(f"UK companies skipped today: {type(e).__name__}: {e}")
    week = lambda s: [[d.isoformat(), s[d]] for d in sorted(s) if d.weekday() == 4 and d > today - timedelta(days=3 * 365)]
    short = {w["ticker"]: w["name"] for w in well_known() if w["name"]}
    brands = [[b["brand"], b["ticker"]] for b in csv.DictReader((sources.ROOT / "brands.csv").open())]
    quiz = json.loads((sources.ROOT / "data/quiz.json").read_text())
    for q in quiz:  # the rating in use plays the quiz too
        q["checker"] = checker_pick(q["options"])
    head = {"built": today.isoformat(), "checked": datetime.now(timezone.utc).strftime("%H:%M UTC"),
            "rate": sources.rate_on(gov["USD"], today), "extra": {g: s[max(s)] for g, s in spreads.items()},
            "known": [w["ticker"] for w in well_known()], "short": short, "brands": brands,
            "also": {x: c["t"] for c in universe for x in c.get("also", [])},
            "mood": {"junk": {**mood(junk), "line": week(junk)}, "safe": {**mood(spreads["BBB"]), "line": week(spreads["BBB"])}},
            "method": weights()["version"], "model": {**weights(), "limits": LIMITS, "cuts": CUTS}, "study": json.loads((sources.ROOT / "data/study.json").read_text()), "quiz": quiz, "learning": json.loads(learn.LOG.read_text()), "cols": COLS}
    j = lambda o: json.dumps(o, separators=(",", ":"), allow_nan=False)
    # One company per line, so each day's change stays small in the project history.
    SITE.mkdir(parents=True, exist_ok=True)
    (SITE / "data.json").write_text(j(head)[:-1] + ',"unrated":[\n' + ",\n".join(map(j, unrated)) + '\n],"rows":[\n' + ",\n".join(map(j, rows)) + "\n]}\n")
    # The shared menu is filled in by hub.build, the last step for the whole site.
    (SITE / "index.html").write_text((sources.ROOT / "monitor/page.html").read_text())
    note_changes(rows, today)
    print({l: sum(r[3] == l for r in rows) for l in LEVELS}, f"{len(rows)} rated, {len(unrated)} not rated")


if __name__ == "__main__":
    main()
