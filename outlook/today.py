"""Every weekday: each company's latest move, the day's biggest risers and fallers, and headlines that may explain them.

python -m outlook.today          movers and household names
python -m outlook.today --all    headlines for every rated company (Saturdays)
"""
import csv, datetime as dt, json, re, sys, urllib.parse
import pandas as pd
from .download import ROOT, everyone, in_parallel, sec, shelf, yahoo
from .news import NAME, label, why
from .panel import reaction_day

COMPANIES, PAGE = ROOT / "docs/companies", ROOT / "docs/news"
DULL = {"the", "inc", "corp", "corporation", "company", "co", "ltd", "plc", "group", "holdings", "holding", "international", "american",
        "first", "united", "new", "global", "general", "national", "energy", "technologies", "class", "common", "trust", "us", "and", "of"}


def copy_pages():
    """Put the page files where the website serves them."""
    web = ROOT / "outlook/web"
    PAGE.mkdir(parents=True, exist_ok=True)
    (COMPANIES / "outlook.js").write_text((web / "outlook.js").read_text())
    (PAGE / "index.html").write_text((web / "news.html").read_text())


def latest(tickers):
    """Last two closes for everyone, 20 companies per request."""
    names, out = {t.replace(".", "-"): t for t in tickers}, {}
    groups = [list(names)[i:i + 20] for i in range(0, len(names), 20)]

    def ask(group):
        got = yahoo.json("https://query1.finance.yahoo.com/v8/finance/spark?range=5d&interval=1d&symbols=" + urllib.parse.quote(",".join(group))) or {}
        for s, d in got.items():
            p = [(t, c) for t, c in zip(d.get("timestamp") or [], d.get("close") or []) if c]
            if s in names and len(p) > 1:
                day = dt.datetime.fromtimestamp(p[-1][0], dt.timezone.utc).date().isoformat()
                out[names[s]] = [day, round(p[-1][1] / p[-2][1] - 1, 4), float(f"{p[-1][1]:.5g}")]
    in_parallel(ask, groups, 3)
    return out


def keywords(name, brands):
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower()) if w not in DULL and len(w) > 2]
    return words[:1] + [b.lower() for b in brands]


def headlines(ticker, words):
    """Recent headlines that name the company. Yahoo also returns loosely related ones, which are dropped."""
    j = yahoo.json(f"https://query1.finance.yahoo.com/v1/finance/search?newsCount=20&quotesCount=0&q={urllib.parse.quote(ticker.replace('.', '-'))}") or {}
    out = []
    for n in j.get("news", []):
        title = n.get("title", "")
        named = any(re.search(rf"\b{re.escape(w)}", title.lower()) for w in words) or re.search(rf"\b{re.escape(ticker)}\b", title)
        if named and ticker.replace(".", "-") in n.get("relatedTickers", []) and str(n.get("link", "")).startswith("https://"):
            out.append([dt.datetime.fromtimestamp(n["providerPublishTime"], dt.timezone.utc).date().isoformat(), title, n.get("publisher", ""), n["link"]])
    return out


def save_headlines(found, keep=8):
    folder = COMPANIES / "headlines"
    folder.mkdir(parents=True, exist_ok=True)
    books = {}
    for t, rows in found.items():
        books.setdefault(shelf(t), {})[t] = rows
    for letter, new in books.items():
        p = folder / f"{letter}.json"
        book = json.loads(p.read_text()) if p.exists() else {}
        for t, rows in new.items():
            seen, merged = set(), []
            for r in sorted(rows + book.get(t, []), reverse=True):
                if r[1] not in seen:
                    seen.add(r[1])
                    merged.append(r)
            if merged:
                book[t] = merged[:keep]
        p.write_text("{\n" + ",\n".join(f"{json.dumps(t)}:{json.dumps(v, separators=(',', ':'))}" for t, v in sorted(book.items())) + "\n}\n")


def todays_filing(cik, day):
    """The most telling official announcement that this trading day could react to."""
    j = sec.json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    if not j:
        return None
    r, cal = j["filings"]["recent"], pd.bdate_range(pd.Timestamp(day) - pd.Timedelta(days=10), day)
    best = None
    for form, when, items, ref in list(zip(r["form"], r["acceptanceDateTime"], r["items"], r["accessionNumber"]))[:40]:
        if form == "8-K" and label(items) and reaction_day(when, cal) == len(cal) - 1:
            if best is None or list(NAME).index(label(items)) < list(NAME).index(best[0]):
                best = [label(items), ref]
    return best


def main():
    who = {c["t"]: c for c in everyone()}
    views = {}
    for p in (COMPANIES / "outlook").glob("*.json"):
        if p.stem == "lessons":
            continue
        views.update({t: d["view"] for t, d in json.loads(p.read_text()).items() if "view" in d})
    moves = latest(["^GSPC", *who])
    if "^GSPC" not in moves or len(moves) < .8 * len(who):
        sys.exit("Too many prices missing, so yesterday's page stays.")
    day, market, _ = moves.pop("^GSPC")
    moves = {t: v for t, v in moves.items() if v[0] == day}
    (COMPANIES / "today.json").write_text(json.dumps(dict(day=day, market=market, moves={t: v[1:] for t, v in sorted(moves.items())}), separators=(",", ":")))

    frame = pd.DataFrame([(t, moves[t][1], who[t]["industry"]) for t in views if t in moves], columns=["t", "move", "group"])
    frame = frame[~frame.group.str.startswith("commodity contracts brokers")]  # funds that hold gold, oil or futures, not companies
    frame["peer"] = frame.groupby("group").move.transform("median").where(frame.groupby("group").move.transform("count") >= 8)
    frame = frame.sort_values("move")
    house = [r["ticker"] for r in csv.DictReader((ROOT / "companies.csv").open()) if r["ticker"] in who]
    up, down = frame.iloc[::-1].head(12), frame.head(12)
    famous = frame[frame.t.isin(house)].reindex(frame[frame.t.isin(house)].move.abs().sort_values(ascending=False).index).head(8)
    shown = list(dict.fromkeys([*up.t, *down.t, *famous.t]))
    wanted = list(views) if "--all" in sys.argv else list(dict.fromkeys([*shown, *frame[frame.move.abs() > .07].t, *house]))
    brands = {}
    for r in csv.DictReader((ROOT / "brands.csv").open()):
        brands.setdefault(r["ticker"], []).append(r["brand"])
    found, files = {}, {}
    in_parallel(lambda t: found.__setitem__(t, headlines(t, keywords(who[t]["name"], brands.get(t, [])))), wanted, 4)
    in_parallel(lambda t: files.__setitem__(t, todays_filing(who[t]["cik"], day)), shown, 4)
    save_headlines(found)
    recent = (pd.Timestamp(day) - pd.Timedelta(days=3)).date().isoformat()

    def card(r):
        c, peer = who[r.t], None if pd.isna(r.peer) else float(r.peer)
        return dict(why=why(r.move, r.move, market, peer), t=r.t, name=c["name"], cik=c["cik"], industry=c["industry"], move=r.move, peer=peer and round(peer, 4),
                    filing=files.get(r.t), news=[h for h in found.get(r.t, []) if h[0] >= recent][:2])
    groups = frame.groupby("group").move.agg(["median", "count"]).query("count >= 8")["median"].sort_values()
    data = dict(day=day, market=market, rising=int((frame.move > 0).sum()), falling=int((frame.move < 0).sum()),
                up=[card(r) for r in up.itertuples()], down=[card(r) for r in down.itertuples()], famous=[card(r) for r in famous.itertuples()],
                industries=dict(best=[[k, round(float(v), 4)] for k, v in groups[::-1][:5].items()], worst=[[k, round(float(v), 4)] for k, v in groups[:5].items()]))
    copy_pages()
    (PAGE / "today.json").write_text(json.dumps(data, separators=(",", ":"), allow_nan=False))
    print(f"{day}: {len(moves)} moves, headlines for {sum(bool(v) for v in found.values())} of {len(wanted)}")


if __name__ == "__main__":
    main()
