"""Make the "which one went bust?" quiz. Run by hand: python -m monitor.quiz

Each round sets one real bankruptcy, six months before filing, beside three companies that also looked shaky on that same day and are still trading without a court filing since.
Comparing a failure with a giant like Apple is no challenge, so survivors must have been rated
Watch or High that day, and the ones with a similar cushion are preferred. Otherwise "smallest
cushion" would give the answer away nearly every time.
"""
from __future__ import annotations
import csv, json, random
from datetime import date, timedelta
from . import score, sources
from .accounts import accounts_asof, last_12_months
from .score import assess

OUT = sources.ROOT / "data/quiz.json"
SLOTS = [2, 0, 3, 1, 1, 3, 0, 2, 3, 0]  # where the failure sits each round, spread evenly
# Companies people may know that run with little room to spare, added so there are enough look-alikes.
LOOKALIKES = """CZR GT CYH AAP PENN ULCC IHRT CC RH SABR FUN PLAY JACK BGS CNDT UIS DBI GCO MNRO SSTK FLWS SPWH RRGB TCX
COOK PRPL BYND LOVE RGS CATO NDLS PLBY DXLG VNCE HAIN CAL JELD ACCO HYFM UP FUBO GOGO STKS CVGI TLRY RDI""".split()


def load_survivors(tickers: list[str], ciks: dict) -> dict:
    out = {}
    for t in tickers:
        try:
            out[t] = (sources.company_facts(ciks[t], 24 * 30), sources.yahoo_prices(t))
        except Exception as e:
            print("no history for", t, e)
    return out


def clues(r: dict) -> dict:
    n = lambda x, k=2: None if x is None else round(x, k)
    m = lambda x: None if x is None else round(x / 1e6, 1)
    return {"equity": m(r["equity"]), "owes": m(r["liabilities"]), "ebit": m(r["ebit"]), "interest": m(r["interest"]),
            "cushion": n(r["cushion"]), "vol": n(r["vol"]), "cover": n(r["coverage"], 1),
            "change": n(r["change"]), "score": n(r["score"], 3), "distance": n(r["distance"])}


def choose(failed: dict, pool: list[dict], used: set, pick: random.Random) -> list[dict]:
    """Two near-twins of the failure on that day and one shaky company a little less like it. Each is used once."""
    gap = lambda p: abs(p["cushion"] - failed["cushion"]) + 0.5 * abs(p["vol"] - failed["vol"])
    fit = sorted((p for p in pool if p["score"] >= 0.5 and p["interest"] and p["ebit"] is not None and p["t"] not in used), key=lambda p: (gap(p), p["t"]))
    got = pick.sample(fit[:4], 2) + pick.sample(fit[4:12], 1)
    used.update(g["t"] for g in got)
    return got


def checker_pick(options: list[dict]) -> int:
    """Which one the rating in use would have called the riskiest."""
    risk = lambda o: score.chance(score.clues(o["distance"], o["owes"] / (o["owes"] + o["equity"]), o["cover"], o["change"]))
    return max(range(len(options)), key=lambda i: risk(options[i]))


def main() -> None:
    universe = json.loads((sources.ROOT / "data/universe.json").read_text())
    ok = {c["t"]: c["cik"] for c in universe if not c["why"] and not c["court"]}
    official = {c["t"]: c["name"] for c in universe}
    names = {r["ticker"]: official.get(r["ticker"], "") for r in csv.DictReader((sources.ROOT / "brands.csv").open())}
    names |= {t: official[t] for t in LOOKALIKES if t in official}
    names |= {w["ticker"]: w["name"] or names.get(w["ticker"], w["ticker"]) for w in csv.DictReader((sources.ROOT / "companies.csv").open())}
    gov = sources.fred("DGS1")
    world = load_survivors(sorted(t for t in names if t in ok), ok)
    days, rounds, pick, used = 182, [], random.Random(5), set()
    for f in csv.DictReader((sources.ROOT / "data/failures.csv").open()):
        asof = date.fromisoformat(f["filed"]) - timedelta(days=days)
        px = sources.saved_weekly_prices(sources.ROOT / f"data/bankrupt_prices/{f['id']}.csv")
        rate = lambda facts, p: (lambda r: clues(r))(assess(facts, p, sources.rate_on(gov, asof), asof))
        bad = {"name": f["name"], "filed": f["filed"], **rate(sources.company_facts(int(f["cik"]), 24 * 90), px)}
        if bad["interest"] is None:  # Revlon labels its interest bill differently from everyone else
            facts = sources.company_facts(int(f["cik"]), 24 * 90)
            end = accounts_asof(facts, asof).period_end
            bad["interest"] = round(last_12_months(facts, ["InterestExpenseDebtExcludingAmortization"], asof, end) / 1e6, 1)
        pool = []
        for t, (facts, p) in world.items():
            try:
                pool.append({"t": t, "name": names[t], **rate(facts, p)})
            except Exception:
                pass  # not listed yet, or figures missing on that day
        options = choose(bad, pool, used, pick)
        options.insert(SLOTS[len(rounds) % len(SLOTS)], bad)
        rounds.append({"date": asof.isoformat(), "options": options, "checker": checker_pick(options)})
    OUT.write_text(json.dumps(rounds, indent=1))
    low = lambda key: sum("filed" in min(r["options"], key=lambda o: o[key]) for r in rounds)
    print("right out of", len(rounds), "| our rating", sum("filed" in r["options"][r["checker"]] for r in rounds),
          "| smallest cushion", low("cushion"), "| biggest price fall", low("change"), "| smallest distance", low("distance"))
    for r in rounds:
        print(r["date"], "checker", r["checker"])
        for i, o in enumerate(r["options"]):
            print("  ", i, "FAILED" if "filed" in o else "      ", o)


if __name__ == "__main__":
    main()
