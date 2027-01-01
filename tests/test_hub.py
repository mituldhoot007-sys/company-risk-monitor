import json, pytest
from hub import build as hub

LIVE = dict(inflation=3.6, inflation_month="2026-11-01", rate=3.99, rate_date="2026-12-29")


def site(tmp, *folders, mark="<!--NAV-->"):
    (tmp / "data/money").mkdir(parents=True)
    (tmp / "data/money/latest.json").write_text(json.dumps({"live": LIVE}))
    for f in folders:
        (tmp / "docs" / f).mkdir(parents=True)
        (tmp / "docs" / f / "index.html").write_text(f"<body>{mark}<h1>{f}</h1>")
    return tmp


def test_menu_lists_only_finished_tools(tmp_path):
    hub.build(site(tmp_path, "money", "companies"))
    home, money = ((tmp_path / "docs" / p).read_text() for p in ("index.html", "money/index.html"))
    assert "Two questions" in home and "3.6% (November 2026)" in home and "investments/" not in home
    assert 'href="../companies/"' in money and 'href="../money/" aria-current=page' in money


def test_running_twice_changes_nothing(tmp_path):
    hub.build(site(tmp_path, "money", "investments", "companies"))
    once = (tmp_path / "docs/money/index.html").read_text()
    hub.build(tmp_path)
    assert (tmp_path / "docs/money/index.html").read_text() == once and once.count("<nav") == 1


def test_missing_mark_is_reported(tmp_path):
    with pytest.raises(SystemExit, match="companies"):
        hub.build(site(tmp_path, "money", "companies", mark=""))
