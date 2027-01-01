"""Would it have worked? Score real bankruptcies using only what was public beforehand.

Claim under test (it can fail): at 12, 6 and 3 months before filing, our risk level ranks the
company that failed as riskier than companies that survived, and does so better than
  (a) the 1968 Altman Z-score, and (b) simply looking at whose share price fell most.
Score used: the chance that a randomly chosen failure ranks riskier than a randomly chosen
survivor on the same day. 50% = coin toss, 100% = perfect.
"""
from __future__ import annotations
import csv, random
from datetime import date, timedelta
from . import sources
from .score import assess

HORIZONS = {"12 months": 365, "6 months": 182, "3 months": 91}


def rate_on(series: dict, d: date) -> float:
    return series[max(k for k in series if k <= d)] / 100


def year_change(prices: dict, d: date) -> float:
    c = prices["closes"]
    near = lambda t: c[max(k for k in c if k <= t)]
    return near(d) / near(d - timedelta(days=365)) - 1


def rank_rate(failed: list[float], survivors: list[list[float]]) -> float:
    """Higher value = riskier. Ties count half. Each failure is compared with its own day's survivors."""
    per = [sum((f > s) + 0.5 * (f == s) for s in ss) / len(ss) for f, ss in zip(failed, survivors)]
    return sum(per) / len(per)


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
    return {"cushion": n(r["cushion"]), "vol": n(r["vol"]), "cover": n(r["coverage"], 1), "z": n(r["z"], 1),
            "change": n(r["change"]), "level": r["level"]}


def run(rated: list[str], ciks: dict, gov: dict, sample: int = 150) -> dict:
    """Survivors are a random draw from every company we rate today, big and small."""
    known = {w["ticker"]: w["name"] or w["ticker"] for w in csv.DictReader((sources.ROOT / "companies.csv").open())}
    survivors = load_survivors(random.Random(2027).sample(sorted(rated), min(sample, len(rated))), ciks)
    famous = load_survivors([t for t in known if t in ciks], ciks)
    quiz, pick = [], random.Random(11)
    measures = {"monitor": lambda r: r["score"], "distance": lambda r: -r["distance"],
                "altman": lambda r: -r["z"], "pricefall": lambda r: -r["change"]}
    fails = list(csv.DictReader((sources.ROOT / "data/failures.csv").open()))
    table, results, problems = {f["id"]: {"name": f["name"], "filed": f["filed"]} for f in fails}, {}, []
    for label, days in HORIZONS.items():
        cases = []
        for f in fails:
            asof = date.fromisoformat(f["filed"]) - timedelta(days=days)
            try:
                px = sources.saved_weekly_prices(sources.ROOT / f"data/bankrupt_prices/{f['id']}.csv")
                bad = assess(sources.company_facts(int(f["cik"]), 24 * 90), px, rate_on(gov, asof), asof)
                bad["change"] = year_change(px, asof)
            except Exception as e:
                problems.append(f"{f['name']} at {label}: {e}")
                continue
            table[f["id"]][label] = {"level": bad["level"], "distance": round(bad["distance"], 2),
                                     "z": bad["z"] and round(bad["z"], 2)}
            good = []
            for t, (facts, px2) in survivors.items():
                try:
                    g = assess(facts, px2, rate_on(gov, asof), asof)
                    g["change"] = year_change(px2, asof)
                    good.append(g)
                except Exception:
                    pass  # not listed yet, or figures missing on that day
            cases.append((bad, good))
            if label == "6 months":  # one quiz round: this failure against a famous survivor on the same day
                for t in pick.sample(sorted(famous), len(famous)):
                    try:
                        g = assess(famous[t][0], famous[t][1], rate_on(gov, asof), asof)
                        g["change"] = year_change(famous[t][1], asof)
                    except Exception:
                        continue
                    if t not in [q["safe"]["t"] for q in quiz] and g["coverage"] is not None:
                        quiz.append({"date": asof.isoformat(), "failed": {"name": f["name"], "filed": f["filed"], **clues(bad)},
                                     "safe": {"t": t, "name": known[t], **clues(g)}})
                        break
        fair = [(b, [g for g in gs if g["z"] is not None]) for b, gs in cases if b["z"] is not None]
        res = {"failures": len(fair), "survivors": round(sum(len(g) for _, g in fair) / max(1, len(fair))), "rates": {}}
        for name, fn in measures.items():
            fb, sv = [fn(b) for b, _ in fair], [[fn(g) for g in gs] for _, gs in fair]
            rng, boots = random.Random(7), []
            for _ in range(2000):
                i = [rng.randrange(len(fb)) for _ in fb]
                boots.append(rank_rate([fb[k] for k in i], [sv[k] for k in i]))
            boots.sort()
            res["rates"][name] = [round(rank_rate(fb, sv), 3), round(boots[50], 3), round(boots[1949], 3)]
        res["caught_high"] = sum(b["level"] == "High" for b, _ in cases)
        res["caught_any"] = sum(b["level"] != "Lower" for b, _ in cases)
        res["cases"] = len(cases)
        flat = [g for _, gs in cases for g in gs]
        res["false_high"] = round(sum(g["level"] == "High" for g in flat) / len(flat), 3)
        res["false_any"] = round(sum(g["level"] != "Lower" for g in flat) / len(flat), 3)
        results[label] = res
    return {"horizons": results, "table": list(table.values()), "problems": problems, "quiz": quiz}
