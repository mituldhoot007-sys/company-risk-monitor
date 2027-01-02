import datetime as dt, json
import pandas as pd, pytest
from scorecard import build as sc

CO = [dict(t="AAA", cik=1, name="Alpha", court=None), dict(t="BBB", cik=2, name="Beta", court=None), dict(t="CCC.L", cik=None, name="Gamma plc", court=None)]


def site(root, built="2027-01-01", method=None, who=CO):
    for p in ("docs/companies/outlook", "data/investments"):
        (root / p).mkdir(parents=True, exist_ok=True)
    (root / "data/universe.json").write_text(json.dumps(who))
    d = dict(built=built, cols=["t", "level", "cik", "court", "score", "distance"],
             rows=[["AAA", "Lower", 1, None, 0, 9], ["BBB", "High", 2, None, 2, 1], ["CCC.L", "Watch", None, None, 1, 2]])
    (root / "docs/companies/data.json").write_text(json.dumps(d | ({"method": method} if method else {})))
    return sc.Book(root)


def line(*pairs):
    return pd.Series([v for _, v in pairs], index=pd.to_datetime([d for d, _ in pairs]), dtype=float)


def test_new_set_every_four_weeks_or_when_the_method_changes(tmp_path):
    for built, method in [("2027-01-01", None), ("2027-01-04", None), ("2027-01-05", "2"), ("2027-01-06", "2"), ("2027-01-29", "1")]:
        sc.save_ratings(site(tmp_path, built, method))
    assert [(s["made"], s["method"]) for s in sc.Book(tmp_path).ledger] == [("2027-01-01", "1"), ("2027-01-05", "2"), ("2027-01-29", "1")]
    assert "CCC.L" not in (tmp_path / "data/scorecard/ratings/2027-01-01-m1.csv").read_text()    # no US company number


def test_editing_a_saved_set_stops_the_job(tmp_path):
    book = site(tmp_path)
    sc.save_ratings(book)
    sc.Book(tmp_path).check()
    p = tmp_path / "data/scorecard/ratings/2027-01-01-m1.csv"
    p.write_text(p.read_text().replace("BBB,2,High", "BBB,2,Lower"))
    with pytest.raises(SystemExit, match="ratings 2027-01-01"):
        sc.Book(tmp_path).check()


def test_a_clash_between_two_updates_is_tidied(tmp_path):
    sc.save_ratings(site(tmp_path))
    p = tmp_path / "data/scorecard/ledger.csv"
    head, good = p.read_text().splitlines()
    p.write_text("\n".join([head, good.replace(good.split(",")[5], "0" * 64), good, good]) + "\n")
    book = sc.Book(tmp_path)
    book.check()
    assert len(book.ledger) == 1
    (tmp_path / "data/scorecard/values.csv").write_text("cik,ticker,first,day,value\n1,AAA,2027-01-01,2027-01-09,1.2\n1,AAA,2027-01-01,2027-01-02,1.1\n")
    assert sc.values(book)["1"]["value"] == "1.2"


def test_investment_results_can_be_filled_in_but_warnings_cannot_change(tmp_path):
    book, log = site(tmp_path), tmp_path / "data/investments/live_record.csv"
    log.write_text("date,mix,bad_month,actual\n2027-01-01,UK shares,-0.08,\n")
    sc.save_mixes(book)
    log.write_text("date,mix,bad_month,actual\n2027-01-01,UK shares,-0.08,-0.02\n2027-01-08,UK shares,-0.07,\n")
    sc.Book(tmp_path).check()
    log.write_text("date,mix,bad_month,actual\n2027-01-01,UK shares,-0.01,-0.02\n")
    with pytest.raises(SystemExit):
        sc.Book(tmp_path).check()


def test_bankruptcies_count_even_after_a_company_leaves_the_list(tmp_path):
    book = site(tmp_path)
    sc.save_ratings(book)
    site(tmp_path, who=[CO[0], CO[2]])                                   # Beta has been delisted
    sc.failures(book, {"2": "2027-03-10"}.get)
    sc.failures(book, {"2": "2027-04-02"}.get)                           # the same case, reported again
    s = sc.score_ratings(book, book.sets("ratings")[0], dt.date(2027, 5, 1))
    assert s["failed"] == [["BBB", "2027-03-10", "High"]] and not s["done"]
    assert s["levels"] == [["High", 1, 1, None], ["Lower", 1, 0, None]]
    assert sc.score_ratings(book, book.sets("ratings")[0], dt.date(2028, 1, 2))["done"]


def test_odds_are_followed_then_frozen_and_lost_companies_stay(tmp_path):
    book, folder = site(tmp_path), tmp_path / "docs/companies/outlook"
    (folder / "lessons.json").write_text(json.dumps(dict(asof="2027-01-01")))
    (tmp_path / "data/outlook").mkdir(parents=True)
    (tmp_path / "data/outlook/learning.json").write_text(json.dumps(dict(versions=[dict(method="1")])))
    v = dict(beat=.5, lose=.4, lo=-.3, hi=.5)
    (folder / "AA.json").write_text(json.dumps({"AAA": dict(view=v | dict(rank=.9)), "BBB": dict(view=v | dict(rank=.1)), "CCC.L": {}}))
    a, b, m = [("2027-01-01", 10)], [("2027-01-01", 50)], [("2027-01-01", 100)]

    def week(*extra):
        for s, x in zip((a, b, m), extra):
            s += [x] if x else []
        sc.follow(book, lambda t: {"AAA": line(*a), "BBB": line(*b)}.get(t), line(*m))
        sc.save_odds(book)
        sc.note_start(book)
    week()
    assert "fifths" not in sc.score_odds(book, book.sets("odds")[0])
    week(("2027-03-01", 12), ("2027-03-01", 5), ("2027-03-01", 110))
    a[:] = [(d, x / 2) for d, x in a]                                     # a share split rewrites Alpha's whole history
    week(("2027-06-01", 7), None, ("2027-06-01", 90))                    # Beta stops trading
    s = sc.score_odds(book, book.sets("odds")[0])
    assert not s["done"] and s["market"] == -.1
    assert [(f["gain"], f["beat"], f["lost"]) for f in s["fifths"]] == [(-.9, 0, 1), (.4, 1, 0)]
    week(("2028-01-03", 8), None, ("2028-01-03", 120))
    done = sc.score_odds(book, book.sets("odds")[0])
    assert done["done"] and done["fifths"][1]["gain"] == .6 and done["inside"] == 0 and done["miss_beat"] == .25
    week(("2028-02-01", 1), None, ("2028-02-01", 50))
    assert sc.score_odds(book, book.sets("odds")[0]) == done


def test_expected_failures_come_from_the_methods_own_test(tmp_path):
    book = site(tmp_path, method="2")
    sc.save_ratings(book)
    s = sc.score_ratings(book, book.sets("ratings")[0], dt.date(2027, 1, 2))
    assert s["levels"] == [["High", 1, 0, .1], ["Lower", 1, 0, 0.0]]


def test_page_data_is_written(tmp_path):
    book = site(tmp_path)
    sc.save_ratings(book)
    sc.page(book, dt.date(2027, 1, 2))
    assert [c["t"] for c in json.loads((tmp_path / "docs/scorecard/companies.json").read_text())] == ["AAA", "BBB"]
