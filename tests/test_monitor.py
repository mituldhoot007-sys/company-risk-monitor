import math
from datetime import date, timedelta
import pytest
from scipy.stats import norm  # an independent check of our own bell curve
from monitor.accounts import Accounts, accounts_asof, last_12_months
from monitor.backtest import rank_rate
from monitor.build import grade
from monitor.models import altman_z, merton
from monitor.score import combine, points, weekly_vol


@pytest.mark.parametrize("v,s,debt", [(100, .2, 50), (100, .1, 90), (100, .5, 40), (100, .25, 110)])
def test_merton_recovers_known_company(v, s, debt):
    """Start from a made-up business, work out its share value, and check we can get back."""
    r = .04
    d1 = (math.log(v / debt) + r + s * s / 2) / s
    eq = v * norm.cdf(d1) - debt * math.exp(-r) * norm.cdf(d1 - s)
    m = merton(eq, norm.cdf(d1) * s * v / eq, debt, r)
    assert m["value"] == pytest.approx(v, rel=1e-4)
    assert m["value_vol"] == pytest.approx(s, rel=1e-3)


def test_more_debt_or_more_swing_is_riskier():
    base = merton(50, .4, 50, .04)["distance"]
    assert merton(50, .4, 80, .04)["distance"] < base
    assert merton(50, .6, 50, .04)["distance"] < base


def test_altman_by_hand():
    a = Accounts(date(2024, 1, 1), 100, 40, 20, 50, 30, 120, 10, 5, 1, date(2024, 2, 1))
    assert altman_z(a, 80) == pytest.approx(1.2 * .2 + 1.4 * .3 + 3.3 * .1 + .6 * 1.6 + 1.2)


def row(start, end, val, filed, form="10-Q"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form}


FLOW = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
    row("2023-01-01", "2023-12-31", 100, "2024-02-15", "10-K"),
    row("2023-01-01", "2023-06-30", 40, "2023-08-01"),
    row("2024-01-01", "2024-06-30", 55, "2024-08-01")]}}}}}


def test_last_12_months_and_no_peeking():
    assert last_12_months(FLOW, ["Revenues"], date(2024, 9, 1), date(2024, 6, 30)) == 115
    # The day before the half-year results were filed, only the old full year may be used.
    assert last_12_months(FLOW, ["Revenues"], date(2024, 7, 31), date(2024, 3, 31)) == 100


def test_restated_accounts_are_hidden_until_filed():
    b = lambda v, filed: {"end": "2024-03-31", "val": v, "filed": filed, "form": "10-Q"}
    facts = {"facts": {"us-gaap": {
        "Assets": {"units": {"USD": [b(100, "2024-05-01"), b(80, "2024-11-01")]}},
        "LiabilitiesCurrent": {"units": {"USD": [b(20, "2024-05-01")]}},
        "Liabilities": {"units": {"USD": [b(60, "2024-05-01")]}}},
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [b(10, "2024-05-01")]}}}}}
    assert accounts_asof(facts, date(2024, 6, 1)).assets == 100
    assert accounts_asof(facts, date(2024, 12, 1)).assets == 80
    with pytest.raises(ValueError):
        accounts_asof(facts, date(2024, 4, 15))


def test_levels():
    assert [points("market", x) for x in (1.0, 2.0, 4.0, None)] == [2, 1, 0, None]
    assert combine({"market": 2, "accounts": 2, "interest": 0})[1] == "High"
    assert combine({"market": 0, "accounts": 2, "interest": 2})[1] == "Watch"
    assert combine({"market": 0, "accounts": None, "interest": 1})[1] == "Lower"


def test_weekly_vol_of_alternating_moves():
    closes, d, p = {}, date(2024, 1, 5), 100.0
    for i in range(60):
        closes[d + timedelta(weeks=i)] = p
        p *= 1.02 if i % 2 else 1 / 1.02
    assert weekly_vol(closes, max(closes)) == pytest.approx(math.log(1.02) * math.sqrt(52), rel=.03)


def test_rank_rate_and_grade():
    assert rank_rate([3, 1], [[1, 2], [1, 2]]) == pytest.approx((1 + .25) / 2)
    assert [grade(x) for x in (20, 7, 4, 2.7, 2.1, 1.3, -5, None)] == ["AAA", "AA", "A", "BBB", "BB", "B", "CCC", None]


def test_share_count_typed_in_thousands():
    b = lambda v: {"end": "2024-03-31", "val": v, "filed": "2024-05-01", "form": "10-Q"}
    facts = {"facts": {"us-gaap": {
        "Assets": {"units": {"USD": [b(100)]}}, "LiabilitiesCurrent": {"units": {"USD": [b(20)]}},
        "Liabilities": {"units": {"USD": [b(60)]}}},
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [b(51664.478)]}}}}}
    assert accounts_asof(facts, date(2024, 6, 1)).shares == pytest.approx(51664478)


def test_saved_accounts_survive_a_round_trip():
    from monitor.universe import pack, unpack
    a = Accounts(date(2024, 1, 1), 100, None, 20, 50, 30, 120, 10, None, 1e7, date(2024, 2, 1), 5, -12)
    assert unpack(pack(a)) == a


def test_cash_runway():
    from monitor.build import runway_months
    a = Accounts(date(2024, 1, 1), 100, 40, 20, 50, 30, 120, 10, 5, 1e7, date(2024, 2, 1), 30, -60)
    assert runway_months(a) == 6
    a.cash_flow = 10
    assert runway_months(a) == -1


def test_mismatched_share_count_is_refused():
    from monitor.build import adds_up
    a = Accounts(date(2024, 1, 1), 100, 40, 20, 50, 30, 120, 10, 5, 1e7, date(2024, 2, 1))
    px = {"closes": {date(2023, 6, 30): 10.0}, "splits": []}
    assert adds_up({"float": ["2023-06-30", 9e7]}, a, px)
    assert not adds_up({"float": ["2023-06-30", 1e9]}, a, px)
    assert not adds_up({"float": ["2023-06-30", 5e6]}, a, px)
    big = Accounts(date(2024, 1, 1), 2e8, 40, 20, 50, 30, 120, 10, 5, 1e7, date(2024, 2, 1))
    assert adds_up({"float": ["2023-06-30", 9e10]}, big, px)  # value typed with three extra zeros
    px["splits"] = [(date(2024, 3, 1), 6.665)]
    assert not adds_up({"float": ["2023-06-30", 9e7]}, big, px)


def test_bankruptcy_report_is_found():
    from monitor.universe import bankruptcy
    r = {"filingDate": ["2026-12-01", "2026-11-01"], "form": ["8-K", "10-Q"], "items": ["1.03,9.01", ""]}
    assert bankruptcy(r, date(2027, 1, 1)) == "2026-12-01"
    r["items"] = ["5.02", ""]
    assert bankruptcy(r, date(2027, 1, 1)) is None


def test_average_share_count_typed_in_thousands_does_not_replace_the_cover_count():
    from monitor.accounts import _shares
    row = lambda v: [{"start": "2023-01-01", "end": "2023-03-31", "val": v, "filed": "2023-05-03", "form": "10-Q"}]
    facts = {"facts": {"dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": row(128586011)}}},
                       "us-gaap": {"WeightedAverageNumberOfSharesOutstandingBasic": {"units": {"shares": row(127925)}}}}}
    assert _shares(facts, date(2023, 6, 1))[0] == 128586011


def test_share_count_in_thousands_is_repaired_from_the_reported_value():
    from monitor.build import adds_up
    a = Accounts(date(2024, 1, 1), 2e9, 40, 20, 50, 30, 120, 10, 5, 180049, date(2024, 2, 1))
    assert adds_up({"float": ["2023-06-30", 1.5e9]}, a, {"closes": {date(2023, 6, 30): 10.0}, "splits": []})
    assert a.shares == 180049000
