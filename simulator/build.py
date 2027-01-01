"""Download today's data, fit the model, replay the past, and write docs/money/index.html."""
import datetime as dt, json, pathlib
from . import backtest, model, sources

ROOT = pathlib.Path(__file__).parent.parent
REPLAYS = {"crash": ("2007-11", 16), "surge": ("2021-06", 18)}


def payload(d, today):
    now = model.prev((today.year, today.month))
    p = model.fit(d, now, cpi_end=now)            # raises if any series has gone stale
    months = p.pop("months")
    for k in ("e_rate", "e_inflation", "e_shares"):
        p[k] = [round(float(x), 5) for x in p[k]]
    p["rate"] = d["sonia"]                        # start from the latest day, not last month's average
    cpi = max(d["yoy"])
    return dict(
        model={k: round(v, 6) if isinstance(v, float) else v for k, v in p.items()},
        replays={k: dict(months=n, **{"from": months.index(a)}) for k, (a, n) in REPLAYS.items()},
        live=dict(rate=d["sonia"], rate_date=d["sonia_date"], inflation=round(d["yoy"][cpi], 1),
                  inflation_month=f"{cpi[0]}-{cpi[1]:02d}-01", bond=p["rate_anchor"] + model.TERM_PREMIUM,
                  history=[months[0], months[-1]], updated=today.isoformat()),
        test=backtest.run(d))


def render(data):
    here = pathlib.Path(__file__).parent
    text = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    page = (here / "page.html").read_text()
    return page.replace("/*ENGINE*/", (here / "engine.js").read_text()).replace("/*DATA*/null", text)


def main():
    today = dt.date.today()
    data = payload(sources.load(today), today)
    (ROOT / "data/money").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs/money").mkdir(parents=True, exist_ok=True)
    (ROOT / "data/money/latest.json").write_text(json.dumps(
        {"live": data["live"], "test": data["test"],
         "model": {k: v for k, v in data["model"].items() if not k.startswith("e_")}}, indent=1))
    (ROOT / "docs/money/index.html").write_text(render(data))
    print(json.dumps(data["live"]))


if __name__ == "__main__":
    main()
