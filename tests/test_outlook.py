"""No internet needed."""
import datetime as dt, json, subprocess
import numpy as np, pandas as pd, pytest
from outlook import learn, news, panel, predict, today

CAL = pd.bdate_range("2000-01-03", periods=1600)


def world(seed=0, n=6):
    rng = np.random.default_rng(seed)
    market = pd.Series(rng.normal(0, .01, len(CAL)), index=CAL)
    ret = pd.DataFrame({f"T{i}": market * (i / 3) + rng.normal(0, .01, len(CAL)) for i in range(n)}, index=CAL).astype("float32")
    return ret, market


def test_abnormal_removes_the_market_only():
    ret, market = world()
    abn, beta = panel.abnormal(ret, market)
    assert abs(beta["T5"].iloc[-1] - (.3 + .7 * 5 / 3)) < .15
    assert abs(abn["T3"].iloc[300:].corr(market.iloc[300:])) < .1


def test_facts_do_not_use_the_future():
    ret, market = world()
    adj = (1 + ret).cumprod() * 20
    flat = lambda v: pd.DataFrame(v, index=CAL, columns=adj.columns, dtype="float32")
    filings = pd.DataFrame([(0, 500, "2.02,9.01", "a"), (1, 1200, "4.02", "b")], columns=["co", "day", "items", "ref"])
    keys = pd.MultiIndex.from_tuples([("T0", "2001-12-31"), ("T0", "2002-12-31"), ("T0", "2003-12-31"), ("T0", "2004-12-31")])
    flows = pd.DataFrame({k: [5e6, 6e6, 7e6, 8e6] for k in ("income", "gross", "cash", "spent", "research", "sales", "assets", "equity")}, index=keys)
    shares, months = pd.Series([1e6] * 4, index=keys), panel.month_ends(CAL)

    def build(a):
        abn, beta = panel.abnormal(a.pct_change(fill_method=None), market)
        return panel.facts(a, a, flat(1e6), flat(1.0), beta, abn, filings, flows, shares, months)[0]
    before, cut = build(adj), CAL[1000]
    changed = adj.copy()
    changed.loc[changed.index > cut] *= 3
    after, early = build(changed), months[months <= cut]
    for k in panel.FACTS:
        pd.testing.assert_frame_equal(before[k].loc[early], after[k].loc[early], obj=k)
    usable_from = pd.Timestamp("2001-12-31") + pd.Timedelta(days=panel.FILING_LAG)
    assert before["earnings_yield"]["T0"][months < usable_from].isna().all() and before["earnings_yield"]["T0"][months >= usable_from].iloc[1] > 0


def test_forecasts_learn_only_from_finished_years(monkeypatch):
    months = pd.date_range("2003-01-31", periods=72, freq="ME")
    m = np.repeat(np.arange(72), 500)
    X = np.random.default_rng(0).normal(size=(len(m), 2))
    seen = []
    monkeypatch.setattr(predict, "learn", lambda a, b, seed=0, parts=(): seen.append(len(a)))
    monkeypatch.setattr(predict, "score", lambda models, a: a[:, 0])
    predict.walk_forward(X, X[:, 0], m, months)
    # January 2005 is month 24, so only months 0 to 11 have a finished 12-month result before it
    assert seen[0] == 12 * 500 and seen[1] == 24 * 500


def test_filing_after_the_close_counts_for_the_next_day():
    cal = pd.bdate_range("2026-11-02", "2026-11-30")
    assert cal[panel.reaction_day("2026-11-17T21:20:51.000Z", cal)] == pd.Timestamp("2026-11-18")
    assert cal[panel.reaction_day("2026-11-12T13:52:41.000Z", cal)] == pd.Timestamp("2026-11-12")
    assert cal[panel.reaction_day("2026-11-20T22:00:00.000Z", cal)] == pd.Timestamp("2026-11-23")
    assert panel.reaction_day("2026-12-01T12:00:00.000Z", cal) is None


def test_price_errors_go_and_real_crashes_stay():
    s = pd.Series([10, 10.1, 101, 10.2, 10.3, 4.0, 4.1, 4.0])
    c = panel.clean(s)
    assert c.iloc[2] == 10.1 and c.iloc[5] == 4.0


def test_most_telling_label_wins():
    assert news.label("2.02,4.02,9.01") == "4.02" and news.label("9.01") is None and news.label("7.01,5.02") == "5.02"


def test_reason_for_a_move():
    assert news.why(-.05, -.01, -.04, -.045) == "market"
    assert news.why(-.06, -.06, .002, -.05) == "industry"
    assert news.why(-.043, -.04, -.0035, -.0227) == "own"
    assert news.why(-.05, -.07, .023, .01) == "own"


def test_margin_of_error_counts_each_month_once():
    x, m = np.repeat([.1, -.1, .1, -.1], 1000), np.repeat([0, 1, 2, 3], 1000)
    mean, error = news.average(x, m)
    assert abs(mean) < 1e-9 and error > .08


def test_events_file_is_complete():
    e = news.events()
    assert all(r["title"] and r["kind"] in {"war", "tariffs", "crisis", "rates", "ai", "ceo", "story"} and r["day"].dayofweek < 5 for r in e)
    assert all(r["ticker"] for r in e if r["kind"] in ("ceo", "story"))


def test_headlines_must_name_the_company(monkeypatch):
    row = lambda title, tickers: dict(title=title, relatedTickers=tickers, link="https://x.com/a", providerPublishTime=1798800000, publisher="P")
    monkeypatch.setattr(today.yahoo, "json", lambda url: {"news": [row("Nvidia slides", ["NVDA"]), row("Quantum stocks to buy", ["NVDA"]), row("Nvidia and friends", ["AMD"])]})
    assert [h[1] for h in today.headlines("NVDA", today.keywords("NVIDIA CORP", []))] == ["Nvidia slides"]


def test_page_script_links():
    js = ("const s=require('fs').readFileSync('outlook/web/outlook.js','utf8')+';console.log(JSON.stringify([Outlook.filing(\"1045810\",\"0001045810-26-000088\"),"
          "Outlook.search(\"A&B\",\"2026-11-09\"),Outlook.context(-.05,.023,null,\"own\"),Outlook.esc(\"<b>\")]))';eval(s)")
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out[0].endswith("/1045810/000104581026000088/0001045810-26-000088-index.htm")
    assert "A%26B" in out[1] and "11%2F8%2F2026" in out[1]
    assert out[2] == "Mostly about the company: the US market rose 2.3%." and out[3] == "&#60;b&#62;"


def said(months, off, seed=0):
    """Forecasts that miss by `off` more than a perfect forecaster of a 40% chance would."""
    rng, n = np.random.default_rng(seed), 400
    m = np.repeat(np.arange(len(months)), n)
    return pd.DataFrame(dict(m=m, p=.4 + off, q=.4 + off, hit=rng.random(len(m)) < .4, lost=rng.random(len(m)) < .4))


def test_a_challenger_needs_a_clear_win():
    months = pd.date_range("2012-01-31", periods=168, freq="ME")
    good, bad = said(months, 0), said(months, .15)
    assert learn.compare(bad, good, months, 5)["passed"] and not learn.compare(good, bad, months, 5)["passed"]
    assert not learn.compare(good, good, months, 5)["passed"]
    lately_worse = good.assign(p=np.where(good.m >= 144, .7, good.p))
    r = learn.compare(bad, lately_worse, months, 5)
    assert r["gain"] > 0 and r["newest"] < 0 and not r["passed"]


def test_every_try_is_logged_and_a_switch_changes_the_version(tmp_path, monkeypatch):
    months, log = pd.date_range("2012-01-31", periods=168, freq="ME"), tmp_path / "log.json"
    log.write_text(json.dumps(dict(versions=[dict(method="1", way="first", since="2027-01-01")], tries=[])))
    off = {"first": .15}
    monkeypatch.setattr(learn, "replay", lambda way, *a: (None, None, said(months, off.get(way, .2))))
    run = lambda day: learn.choose((0, 0, 0, 0, months, 0), day, log)
    way, _, got = run(dt.date(2027, 1, 2))
    assert way == "first" and got["tries"][0]["winner"] is None and len(got["tries"][0]["challengers"]) == 5
    learn.save(got, log)
    off["trees"] = 0
    assert run(dt.date(2027, 2, 1))[0] == "first"                        # too soon for another try
    way, _, got = run(dt.date(2027, 4, 3))
    assert way == "trees" and len(got["tries"]) == 2 and [v["method"] for v in got["versions"]] == ["1", "2"]


def test_only_finished_results_are_used():
    m = np.arange(200)
    assert m[predict.recent(m, 150, None)].max() == 137 and list(m[predict.recent(m, 150, 1)][[0, -1]]) == [126, 137]
