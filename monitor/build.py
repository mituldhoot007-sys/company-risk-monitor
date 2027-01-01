"""Refresh everything and write docs/companies/index.html.   Usage: python -m monitor.build [--backtest]"""
from __future__ import annotations
import csv, json, math, sys
from datetime import date, datetime, timedelta, timezone
from . import sources, backtest
from .score import assess, LEVELS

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


def month_ends(today: date, n: int) -> list[date]:
    out, d = [], today.replace(day=1)
    for _ in range(n):
        d -= timedelta(days=1)
        out.append(d)
        d = d.replace(day=1)
    return out[::-1]


def load(ticker: str, cik: str) -> tuple[dict, dict, dict]:
    number = int(cik) if cik else sources.find_cik(ticker)
    info = sources.company_info(number)
    if ticker not in info["tickers"]:
        raise ValueError(f"ticker not listed by the SEC for company number {number}")
    if 6000 <= info["sic"] < 6500:
        raise ValueError("banks and insurers need a different model")
    return info, sources.company_facts(number), sources.yahoo_prices(ticker)


def main() -> None:
    today = date.today()
    gov = sources.fred("DGS1")
    spreads = {g: sources.fred(s) for g, s in GROUPS.items()}
    junk = sources.fred("BAMLH0A0HYM2")
    companies, skipped, loaded = [], [], {}
    for row in csv.DictReader((sources.ROOT / "companies.csv").open()):
        t = row["ticker"].strip().upper()
        try:
            info, facts, px = load(t, (row.get("cik") or "").strip())
            now = assess(facts, px, backtest.rate_on(gov, today), today)
        except Exception as e:
            skipped.append({"ticker": t, "why": str(e)})
            print("skip", t, e)
            continue
        loaded[t] = (facts, px)
        hist = []
        for d in month_ends(today, 24):
            try:
                h = assess(facts, px, backtest.rate_on(gov, d), d)
                hist.append([d.isoformat(), round(h["distance"], 2), h["level"]])
            except Exception:
                pass
        hist.append([now["price_day"].isoformat(), round(now["distance"], 2), now["level"]])
        old = [h for h in hist if h[0] <= (today - timedelta(days=80)).isoformat()]
        trend = "steady"
        if old:
            step = LEVELS.index(now["level"]) - LEVELS.index(old[-1][2])
            drift = now["distance"] - old[-1][1]
            trend = "worse" if step > 0 or drift < -1 else "better" if step < 0 or drift > 1 else "steady"
        g = grade(now["coverage"])
        r = lambda x, n=3: None if x is None else round(x, n)
        companies.append({
            "t": t, "name": info["name"], "short": (row.get("name") or "").strip(), "sector": row["sector"], "level": now["level"], "score": r(now["score"]),
            "distance": r(now["distance"]), "prob": r(now["prob"], 5), "cushion": r(now["cushion"]), "z": r(now["z"], 2),
            "cover": r(now["coverage"], 2), "points": now["points"], "equity": r(now["equity"] / 1e9, 4), "vol": r(now["vol"], 4),
            "bills": r(now["bills"] / 1e9, 4), "rate": r(now["rate"], 5), "ebit": r(now["ebit"] and now["ebit"] / 1e9, 3),
            "interest": r(now["interest"] and now["interest"] / 1e9, 3), "accounts": now["accounts_date"].isoformat(),
            "price": now["price_day"].isoformat(), "old": (today - now["accounts_date"]).days > 200,
            "grade": g, "extra": spreads[g][max(spreads[g])] if g else None, "trend": trend, "history": hist})
        print(f"{t:5} {now['level']:6} dist {now['distance']:5.2f}  z {now['z'] and round(now['z'],2)}  cover {now['coverage'] and round(now['coverage'],1)}  {trend}")
    bt_path = sources.ROOT / "data/backtest.json"
    if "--backtest" in sys.argv or not bt_path.exists():
        bt_path.write_text(json.dumps(backtest.run(loaded, gov), indent=1))
    week = lambda s: [[d.isoformat(), s[d]] for d in sorted(s) if d.weekday() == 4 and d > today - timedelta(days=3 * 365)]
    data = {"built": today.isoformat(), "checked": datetime.now(timezone.utc).strftime("%H:%M UTC"), "companies": companies, "skipped": skipped, "backtest": json.loads(bt_path.read_text()),
            "mood": {"junk": {**mood(junk), "line": week(junk)}, "safe": {**mood(spreads["BBB"]), "line": week(spreads["BBB"])}}}
    write_page(data)
    # Keep a dated log. Months from now this is the honest test: calls made before the outcome was known.
    log = sources.ROOT / "data/daily_log.csv"
    rows = [l for l in log.read_text().splitlines() if not l.startswith(today.isoformat())] if log.exists() else ["date,ticker,level,distance"]
    rows += [f"{today},{c['t']},{c['level']},{c['distance']}" for c in companies]
    log.write_text("\n".join(rows) + "\n")
    print(f"{len(companies)} companies scored, {len(skipped)} skipped -> docs/companies/index.html")


def write_page(data: dict) -> None:
    page = (sources.ROOT / "monitor/page.html").read_text()
    blob = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    (sources.ROOT / "docs/companies").mkdir(parents=True, exist_ok=True)
    (sources.ROOT / "docs/companies/index.html").write_text(page.replace("__DATA__", blob))


if __name__ == "__main__":
    main()
