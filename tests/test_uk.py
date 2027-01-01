from datetime import date
import pytest
from monitor import prices, uk

Y, END = "2025-01-01T00:00:00/2026-01-01T00:00:00", "2026-01-01T00:00:00"


def doc(**changes):
    rows = {"Assets": (END, 1000e6, "iso4217:GBP", -5), "CurrentAssets": (END, 400e6, "iso4217:GBP", -5),
            "CurrentLiabilities": (END, 300e6, "iso4217:GBP", -5), "Equity": (END, 450e6, "iso4217:GBP", -5),
            "Revenue": (Y, 2000e6, "iso4217:GBP", -5), "ProfitLossBeforeTax": (Y, 90e6, "iso4217:GBP", -5),
            "FinanceCosts": (Y, 10e6, "iso4217:GBP", -5), "ProfitLoss": (Y, 66e6, "iso4217:GBP", -5),
            "BasicEarningsLossPerShare": (Y, 0.132, "iso4217:GBP/xbrli:shares", 3)} | changes
    facts = {str(i): {"value": str(v), "decimals": d, "dimensions": {"concept": "ifrs-full:" + t, "entity": "x", "period": p, "unit": u}}
             for i, (t, (p, v, u, d)) in enumerate(r for r in rows.items() if r[1])}
    facts["r"] = {"value": "250000000", "decimals": -5, "dimensions": {"concept": "ifrs-full:Equity", "period": END, "unit": "iso4217:GBP",
                  "ifrs-full:ComponentsOfEquityAxis": "ifrs-full:RetainedEarningsMember"}}
    facts["old"] = {"value": "9", "decimals": 0, "dimensions": {"concept": "ifrs-full:Assets", "period": "2025-01-01T00:00:00", "unit": "iso4217:GBP"}}
    return {"facts": facts}


def test_reads_the_newest_year_as_published():
    f = uk.figures(doc())
    assert (f["end"], f["currency"], f["assets"], f["retained"]) == ("2025-12-31", "GBP", 1000e6, 250e6)
    a = uk.accounts(f, date(2026, 3, 1))
    assert a.liabilities == 550e6 and a.ebit == 100e6 and a.interest == 10e6
    assert a.shares == pytest.approx(500e6)  # 66m profit at 13.2p a share


def test_refuses_to_guess_the_share_count():
    for eps in ((Y, 0.01, "iso4217:GBP/xbrli:shares", 2), (Y, -0.132, "iso4217:GBP/xbrli:shares", 3), None):
        with pytest.raises(ValueError, match="shares"):
            uk.accounts(uk.figures(doc(BasicEarningsLossPerShare=eps)), date(2026, 3, 1))


def test_no_split_between_near_and_later_bills_means_no_rating():
    with pytest.raises(ValueError, match="layout"):
        uk.figures(doc(CurrentLiabilities=None))


def test_ignores_half_years_and_segment_figures():
    d = doc(Revenue=("2025-07-01T00:00:00/2026-01-01T00:00:00", 5.0, "iso4217:GBP", 0))
    assert "revenue" not in uk.figures(d)


def test_pence_and_dollars_are_restated_in_the_accounts_currency():
    day = date(2026, 12, 31)
    cs = [{"t": "A.L", "currency": "USD", "quote": "GBp"}, {"t": "B.L", "currency": "GBP", "quote": "GBp"},
          {"t": "C.L", "currency": "GBP", "quote": "USD"}, {"t": "D.L", "currency": "ZAR", "quote": "GBp"}]
    got = uk.in_accounts_currency(cs, {c["t"]: {day: 200.0} for c in cs}, {"GBP": 1.0, "USD": 0.8})
    assert {t: round(p[day], 6) for t, p in got.items()} == {"A.L": 2.5, "B.L": 2.0, "C.L": 160.0}


def test_london_tickers_keep_their_dot():
    assert [prices.yahoo_name(t) for t in ("TSCO.L", "BRK.B")] == ["TSCO.L", "BRK-B"]


def test_adds_up_assets_when_only_the_two_halves_are_labelled():
    halves = {"Assets": None, "NoncurrentAssets": (END, 600e6, "iso4217:GBP", -5)}
    assert uk.figures(doc(**halves))["assets"] == 1000e6
    with pytest.raises(ValueError, match="layout"):  # something the labels don't show is missing from the total
        uk.accounts(uk.figures(doc(**halves | {"NoncurrentAssets": (END, 200e6, "iso4217:GBP", -5)}) | {"liabilities": 550e6}), date(2026, 3, 1))


def test_an_unusable_new_report_is_not_replaced_by_last_years(tmp_path, monkeypatch):
    good = uk.figures(doc()) | {"id": "a", "added": "2025-04-01", "report": "/a"}
    bad = {"error": "layout", "id": "b", "added": "2026-04-01", "report": "/b"}
    monkeypatch.setattr(uk, "OUT", tmp_path / "f.json")
    monkeypatch.setattr(uk, "TICKERS", tmp_path / "t.csv")
    uk.TICKERS.write_text("lei,ticker,name,industry,why,quote\nL,A.L,A,,,GBp\n")
    for filed, why in (([good], None), ([good, bad], "layout")):
        uk.OUT.write_text(__import__("json").dumps({"L": filed}))
        assert uk.companies(date(2026, 6, 1))[0]["why"] == why


def test_undoes_slips_between_pence_and_pounds():
    days = [date(2026, 1, d) for d in range(1, 11)]
    raw = [136, 137, 1.36, 1.37, 138, 60, 61, 0.62, 63, 64]  # two slips and one real crash
    assert [round(x) for x in uk.same_units(dict(zip(days, raw))).values()] == [136, 137, 136, 137, 138, 60, 61, 62, 63, 64]


def test_doubts_share_counts_that_do_not_fit_the_price():
    a = uk.accounts(uk.figures(doc()), date(2026, 3, 1))  # 500m shares, 66m profit
    c = {"snaps": [["2026-03-01", uk.pack(a)]], "earned": [66e6, 3]}
    day = date(2026, 3, 2)
    assert not uk.doubtful(c, {day: 2.0}, [])
    assert uk.doubtful(c, {day: 0.02}, [])
    assert not uk.doubtful(c | {"earned": [-660e6, 3]}, {day: 0.5}, [])  # a real, heavy loss
    assert uk.doubtful(c, {day: 2.0}, [["2026-06-01", 0.01]])


def test_spots_a_cheap_share_sale():
    days = [date(2026, 11, d) for d in range(16, 22)]
    assert uk.plunged(dict(zip(days, [244, 240, 244, 62.5, 60, 58])))
    assert not uk.plunged(dict(zip(days, [57, 57, 29, 24, 19, 18])))  # bad news, not new shares


def test_ignores_pence_labelled_as_pounds():
    assert uk.share_count(uk.figures(doc(BasicEarningsLossPerShare=(Y, 13.2, "iso4217:GBP/xbrli:shares", 1)))) is None
