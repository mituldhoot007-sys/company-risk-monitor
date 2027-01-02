"""Checks for the part that keeps learning."""
import json
from datetime import date
import numpy as np
import pandas as pd
from monitor import learn, universe
from monitor.study import fit


def made_up(n=3000, flip=1.0, seed=0):
    """Companies whose borrowing really does decide who fails, every quarter for six years."""
    rng, out = np.random.default_rng(seed), []
    for day in pd.date_range("2020-02-01", "2026-02-01", freq="QS-FEB"):
        b = rng.uniform(0, 1, n)
        fails = rng.random(n) < 1 / (1 + np.exp(-(-7 + flip * 6 * (b - .5))))
        out.append(pd.DataFrame({"cik": np.arange(n), "day": day, "c_distance": rng.normal(4, 2, n), "c_borrowed": b, "c_cover": rng.normal(2, 3, n),
                                 "c_change": rng.normal(0, .3, n), "y": fails.astype(int), "w": 1.0}))
    return pd.concat(out, ignore_index=True)


def current(grid, end):
    return {"version": "2", "learned_to": end, **fit.learn(fit.known(grid, pd.Timestamp(end)))}


def test_only_finished_years_count_as_known():
    grid = pd.DataFrame({"day": pd.to_datetime(["2025-01-01", "2025-06-01"])})
    assert len(fit.known(grid, pd.Timestamp("2026-01-10"))) == 0   # the year is over, but late reports may still come in
    assert len(fit.known(grid, pd.Timestamp("2026-01-15"))) == 1


def test_a_clearly_better_version_takes_over_and_learns_nothing_from_the_exam():
    grid, now = made_up(), pd.Timestamp("2027-03-01")
    bad = current(made_up(flip=-1), "2022-01-01")                  # the one in use believes the opposite of the truth
    result, new = learn.exam(grid, bad, now)
    assert result["passed"] and result["new"]["rank"] > result["now"]["rank"]
    changed = grid.copy()
    late = changed.day >= new["learned_to"]
    changed.loc[late, "y"] = 1 - changed.y[late]                   # different exam results must not change what was taught
    assert learn.exam(changed, bad, now)[1]["weight"] == new["weight"]


def test_an_equal_version_does_not_take_over():
    grid = made_up()
    same = {"version": "2", **learn.exam(grid, current(grid, "2022-01-01"), pd.Timestamp("2027-03-01"))[1]}
    result, _ = learn.exam(grid, same, pd.Timestamp("2027-03-01"))
    assert not result["passed"] and result["sure"] == 0


def test_no_exam_on_too_few_bankruptcies_or_on_results_already_learned():
    grid, now = made_up(200), pd.Timestamp("2027-03-01")
    assert learn.exam(grid, current(made_up(), "2022-01-01"), now) is None
    grid = made_up()
    assert learn.exam(grid, current(grid, "2026-06-01"), now) is None


def test_new_bankruptcies_are_kept_once(tmp_path, monkeypatch):
    monkeypatch.setattr(fit, "FAILURES", tmp_path / "failures.csv")
    monkeypatch.setattr(learn, "UNIVERSE", tmp_path / "universe.json")
    (tmp_path / "universe.json").write_text(json.dumps([{"cik": 1, "court": None}, {"cik": 2, "court": "2027-02-01"}]))
    rows = pd.DataFrame({"cik": [1, 2, 3], "name": list("abc"), "day": pd.Timestamp("2027-01-02"), "lead": "", "failed": pd.NaT})
    asked = []
    found = learn.watch(rows, date(2027, 3, 1), lambda c, since: asked.append((c, since)) or "2027-02-20")
    assert asked == [(3, "2027-01-02")] and [(f["cik"], f["date"]) for f in found] == [(2, "2027-02-01"), (3, "2027-02-20")]
    learn.watch(rows[rows.cik == 1], date(2027, 3, 8), None)       # a quiet week keeps the earlier ones
    assert len(pd.read_csv(tmp_path / "failures.csv")) == 2


def test_reports_ticked_by_mistake_are_skipped():
    assert universe.about_trouble("<b>Item 1.03 Bankruptcy or Receivership.</b> The Company filed a voluntary petition")
    assert not universe.about_trouble("<b>Item 1.03 Bankruptcy or Receivership.</b> We sold new notes")
    r = {"filingDate": ["2026-02-18"], "form": ["8-K"], "items": ["1.01,1.03"], "accessionNumber": ["0000861459-26-000006"], "primaryDocument": ["x.htm"]}
    assert universe.bankruptcies(r, "2026-01-01") == []


def test_the_version_in_use_is_the_last_one_in_the_log():
    log, model = json.loads(learn.LOG.read_text()), json.loads(learn.MODEL.read_text())
    assert log["versions"][-1]["version"] == model["version"] and log["versions"][-1]["learned_from"] == model["failures"]
    assert log["versions"][0]["fail_rate"] == {"Lower": .0012, "Watch": .006, "High": .0722}
