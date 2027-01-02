"""Keep learning. Runs every Saturday: python -m monitor.learn

1. Save   Once a quarter, keep the four clues for every US company we rate. Saved before anyone knows who will fail,
          and kept when a company disappears, so the record never forgets the losers.
2. Watch  Look for new bankruptcies among those companies, in the regulator's reports.
3. Exam   Each time another quarter's results are in, teach a challenger everything known two years ago. Then let it and the
          rating in use both judge the two years since, which neither has learned from.
4. Switch Only if the challenger's chances came closer to what happened, clearly enough that luck is unlikely
          (better in 95% of 1,000 redraws of the companies), and it ranks companies at least as well.

Every exam goes into data/learning/log.json, including the failed ones. Nothing in it is edited later.
"""
from __future__ import annotations
import csv, json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import numpy as np
import pandas as pd
from . import score, sources
from .study import fit
from .universe import OUT as UNIVERSE, bankruptcies, sec_json

LOG = sources.ROOT / "data/learning/log.json"
MODEL = sources.ROOT / "data/rating_model.json"
SURE, ENOUGH = 0.95, 30  # how clear a win must be, and the fewest bankruptcies an exam may rest on
KEEP = ["cik", "name", "day", "distance", "borrowed", "cover", "change", "equity"]


def save_snapshot(today: date) -> None:
    path = fit.LIVE / f"{today.year}-Q{(today.month + 2) // 3}.csv.gz"
    site = json.loads((sources.ROOT / "docs/companies/data.json").read_text())
    if path.exists() or (today - date.fromisoformat(site["built"])).days > 4:
        return
    d = pd.DataFrame(site["rows"], columns=site["cols"]).assign(day=site["built"])
    d = d[d.cik.notna() & d.court.isna()]  # US companies not already in court
    path.parent.mkdir(parents=True, exist_ok=True)
    d.assign(cik=d.cik.astype(int))[KEEP].to_csv(path, index=False)
    print(f"saved {len(d)} companies for {path.stem[:7]}")


def first_case(cik: int, since: str) -> str | None:
    """Date of a company's first bankruptcy report after `since`."""
    return min(bankruptcies(sec_json(f"submissions/CIK{cik:010d}.json")["filings"]["recent"], since, cik), default=None)


def watch(rows: pd.DataFrame, today: date, ask=first_case) -> list[dict]:
    """Companies still listed are covered by the weekly download. Ask about the ones that have gone, for a year after we last saw them."""
    have = list(csv.DictReader(fit.FAILURES.open())) if fit.FAILURES.exists() else []
    seen = rows[(rows.lead == "") & rows.failed.isna()].groupby("cik").agg(day=("day", "max"), name=("name", "last"))
    seen = seen[seen.day >= pd.Timestamp(today) - pd.Timedelta(days=400)]
    listed = {c["cik"]: c["court"] for c in json.loads(UNIVERSE.read_text())}
    since = {c: d.date().isoformat() for c, d in seen.day.items()}
    found = {c: listed[c] for c in since if listed.get(c) and listed[c] > since[c]}
    gone = [c for c in since if c not in listed]

    def one(c):
        try:
            return c, ask(c, since[c])
        except Exception as e:
            print("no answer about", c, type(e).__name__)
            return c, None
    with ThreadPoolExecutor(4) as ex:
        found |= {c: d for c, d in ex.map(one, gone) if d}
    new = [{"cik": c, "name": seen.name[c], "date": d, "found": today.isoformat()} for c, d in sorted(found.items())]
    fit.FAILURES.parent.mkdir(parents=True, exist_ok=True)
    with fit.FAILURES.open("w", newline="") as f:
        w = csv.DictWriter(f, ["cik", "name", "date", "found"], lineterminator="\n")
        w.writeheader()
        w.writerows(have + new)
    print(f"{len(gone)} companies no longer listed were looked up, {len(new)} new bankruptcies")
    return new


def miss(p: np.ndarray, d: pd.DataFrame) -> np.ndarray:
    """How far each chance was from what happened (log loss). Confident mistakes cost the most."""
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -(d.y * np.log(p) + (1 - d.y) * np.log(1 - p)).values * d.w.values


def exam(grid: pd.DataFrame, current: dict, today: pd.Timestamp) -> tuple[dict, dict] | None:
    """(what happened, the challenger). None if there are too few results to judge."""
    done = fit.known(grid, today)
    last = done.day.max()
    start = last - 2 * fit.YEAR + pd.Timedelta(days=1)
    test, past = done[done.day >= start], fit.known(grid, start)
    fails, start_ok = test[test.y == 1].cik.nunique(), pd.Timestamp(current["learned_to"]) <= start
    if fails < ENOUGH or not start_ok:
        return None
    new = fit.learn(past)
    p = {"new": fit.chances(test, new), "now": fit.chances(test, current)}
    gap = miss(p["new"], test) - miss(p["now"], test)
    each = np.array([gap[i].sum() for i in test.reset_index(drop=True).groupby("cik").indices.values()])
    rng = np.random.default_rng(1)
    sure = float(np.mean([each[rng.integers(len(each), size=len(each))].sum() < 0 for _ in range(1000)]))
    side = {k: {"miss": round(float(miss(v, test).sum() / test.w.sum()), 5), "rank": round(float(fit.auc(v, test.y.values)), 4),
                "chance": round(float(np.average(v, weights=test.w)), 4), **fit.caught(test, pd.Series(v >= score.CUTS[1], index=test.index))} for k, v in p.items()}
    passed = bool(sure >= SURE and round(side["new"]["rank"], 3) >= round(side["now"]["rank"], 3))
    learned = int(past[past.y == 1].cik.nunique())
    result = {"date": today.date().isoformat(), "results_to": last.date().isoformat(), "tested_from": start.date().isoformat(), "learned_from": learned,
              "tested_on": int(fails), "happened": round(float(np.average(test.y, weights=test.w)), 4), "against": current["version"],
              "new": side["new"], "now": side["now"], "sure": round(sure, 3), "passed": passed}
    return result, {"learned_to": start.date().isoformat(), "failures": learned, **new}


def main() -> None:
    today = date.today()
    save_snapshot(today)
    watch(fit.load(), today)
    rows = fit.load()
    grid, now = rows[rows.lead == ""], pd.Timestamp(today)
    log = json.loads(LOG.read_text()) if LOG.exists() else {"exams": [], "versions": []}
    current = json.loads(MODEL.read_text())
    last = fit.known(grid, now).day.max().date().isoformat()
    if not log["exams"] or log["exams"][-1]["results_to"] < last:
        got = exam(grid, current, now)
        if got:
            result, new = got
            result["version"] = str(int(current["version"]) + 1) if result["passed"] else current["version"]
            log["exams"].append(result)
            fit.main()
            if result["passed"]:
                MODEL.write_text(json.dumps({"version": result["version"], **new}, indent=1) + "\n")
                rates = json.loads((sources.ROOT / "data/study.json").read_text())["fail_rate"]
                log["versions"].append({"version": result["version"], "since": today.isoformat(), "learned_to": new["learned_to"], "learned_from": new["failures"], "fail_rate": rates})
            print(("switched to version " if result["passed"] else "kept version ") + result["version"], json.dumps(result))
    waiting = grid[grid.day > pd.Timestamp(last)].day.min()
    log["checked"], log["next_exam"] = today.isoformat(), (waiting + fit.YEAR + fit.LATE).date().isoformat() if waiting == waiting else None
    log["companies"], log["bankruptcies"] = int(grid.cik.nunique()), int(grid[grid.failed.notna()].cik.nunique())
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(json.dumps(log, indent=1) + "\n")


if __name__ == "__main__":
    main()
