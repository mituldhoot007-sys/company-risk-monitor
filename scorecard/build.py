"""Save every prediction on the day it's made, then score it once the result is known.

python -m scorecard.build            weekdays: save new company ratings, update the page
python -m scorecard.build --prices   Saturdays, after outlook.build: also save new odds, follow prices, look up lost companies

Saved sets are never edited. ledger.csv keeps a fingerprint of each one, and the job stops if a saved set has changed.
"""
import csv, datetime as dt, hashlib, io, json, pathlib, shutil, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
YEAR, GAP, EARLY = 365, 28, 28   # days until a yearly prediction is judged, between saved sets, and before "so far" is shown
LEDGER = ["kind", "made", "method", "due", "rows", "sha256", "file"]
SETS = {"ratings": ["ticker", "cik", "level", "score", "distance"],
        "odds": ["ticker", "cik", "rank", "beat", "lose", "lo", "hi", "start"]}

# Share of each level expected to file for bankruptcy within a year, by method: what happened to that level in the method's own test
# (fail_rate). monitor/learn.py writes it down once, on the day a version starts, and never changes it.
LEARNING = ROOT / "data/learning/log.json"
EXPECTED = {"2": {"High": .0722, "Watch": .006, "Lower": .0012}}
if LEARNING.exists():
    EXPECTED = {v["version"]: v["fail_rate"] for v in json.loads(LEARNING.read_text())["versions"]} | EXPECTED


def day(s):
    return dt.date.fromisoformat(s)


def read(path):
    return list(csv.DictReader(path.open())) if path.exists() else []


def text(cols, rows):
    out = io.StringIO()
    w = csv.DictWriter(out, cols, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


def write(path, cols, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text(cols, rows))


def finger(s):
    return hashlib.sha256(s.encode()).hexdigest()


def values(book):
    """The newest line for each company, since a clash between two updates can leave an older one behind."""
    return {r["cik"]: r for r in sorted(read(book.home / "values.csv"), key=lambda r: r["day"])}


class Book:
    def __init__(self, root=ROOT):
        self.root, self.home = root, root / "data/scorecard"
        # When two updates clash, git keeps the lines from both, so a set can be listed twice. Keep the line that matches its file.
        lines = {}
        for s in sorted(read(self.home / "ledger.csv"), key=lambda s: (s["made"], s["kind"], s["method"])):
            k = s["kind"], s["made"], s["method"]
            if k not in lines or self.fingerprint(lines[k]) != lines[k]["sha256"]:
                lines[k] = s
        self.ledger = list(lines.values())

    def sets(self, kind):
        return [s for s in self.ledger if s["kind"] == kind]

    def add(self, kind, made, method, due, rows, content, file):
        self.ledger.append(dict(kind=kind, made=made, method=method, due=due, rows=rows, sha256=finger(content), file=file))
        write(self.home / "ledger.csv", LEDGER, self.ledger)

    def due_for_saving(self, kind, made, method):
        """A new set every four weeks, or straight away when the method changes."""
        same = [s["made"] for s in self.sets(kind) if s["method"] == method]
        return not same or (day(made) - day(max(same))).days >= GAP

    def save(self, kind, made, method, rows):
        file = f"{kind}/{made}-m{method}.csv"
        content = text(SETS[kind], rows)
        path = self.home / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        self.add(kind, made, method, str(day(made) + dt.timedelta(days=YEAR)), len(rows), content, file)
        print(f"saved {len(rows)} {kind} made {made}, method {method}")

    def mixes(self):
        """The investment checker keeps its own log and fills in results there. Fingerprint only what was predicted."""
        log = {}
        for r in read(self.root / "data/investments/live_record.csv"):
            log.setdefault(r["date"], []).append(r)
        return log

    def fingerprint(self, s):
        if s["kind"] == "investments":
            return finger(text(["date", "mix", "bad_month"], self.mixes().get(s["made"], [])))
        path = self.home / s["file"]
        return finger(path.read_text()) if path.exists() else None

    def check(self):
        changed = [f'{s["kind"]} {s["made"]}' for s in self.ledger if self.fingerprint(s) != s["sha256"]]
        if changed:
            sys.exit(f"Saved predictions were changed after they were made: {', '.join(changed)}")


def companies(root):
    """Today's company ratings as a list of named columns, and the version of the method that made them."""
    d = json.loads((root / "docs/companies/data.json").read_text())
    return d, [dict(zip(d["cols"], r)) for r in d["rows"]]


def save_ratings(book):
    """US companies only: failures are found through the US regulator, so a London company's would never show up."""
    d, rows = companies(book.root)
    method = str(d.get("method", "1"))
    if book.due_for_saving("ratings", d["built"], method):
        book.save("ratings", d["built"], method, [dict(c, ticker=c["t"], cik=key(c)) for c in rows if c["cik"] and not c["court"]])


def save_mixes(book):
    known = {s["made"] for s in book.sets("investments")}
    for made, rows in book.mixes().items():
        if made not in known:
            book.add("investments", made, "1", str(day(made) + dt.timedelta(days=28)), len(rows),
                     text(["date", "mix", "bad_month"], rows), "../investments/live_record.csv")


def key(c):
    """The US regulator's company number, or the ticker if there is none."""
    return str(c.get("cik") or c["t"])


def universe(root):
    return [c for c in json.loads((root / "data/universe.json").read_text()) if c["t"]]


# Following prices

def follow(book, prices, market):
    """Keep one value per company: 1 on the first day we followed it, with dividends. A company that leaves the market keeps its last value.

    prices(ticker) gives dividend-adjusted closes. Values are worked out again from the full history each time, so a price that
    was wrong one week and corrected the next, or a later share split, leaves no trace.
    """
    path = book.home / "values.csv"
    old, new = values(book), {}
    last = market.index[-1]
    for k, ticker, series in [("market", "market", market), *((key(c), c["t"], prices(c["t"])) for c in universe(book.root))]:
        series = None if series is None else series.dropna()
        if series is None or not len(series) or (last - series.index[-1]).days > 10:      # missing, or stopped trading
            continue
        now, was = float(series.iloc[-1]), old.get(k)
        first, value = str(last.date()), 1.0
        if was:
            first, value = was["first"], float(was["value"])
            if len(then := series[:first]):
                value = now / float(then.iloc[-1])
            elif len(then := series[:was["day"]]):                     # the history no longer reaches back to the first day
                value *= now / float(then.iloc[-1])
        new[k] = dict(cik=k, ticker=ticker, first=first, day=str(last.date()), value=f"{value:.6g}")
    rows = {**old, **new}
    write(path, ["cik", "ticker", "first", "day", "value"], [rows[k] for k in sorted(rows, key=lambda k: (k != "market", rows[k]["ticker"]))])
    print(f"{len(new)} values updated to {last.date()}, {len(rows) - len(new)} kept from before")


def save_odds(book):
    from outlook import method
    version = method(book.root)
    folder = book.root / "docs/companies/outlook"
    made = json.loads((folder / "lessons.json").read_text())["asof"]
    if not book.due_for_saving("odds", made, version):
        return
    now, cik = values(book), {c["t"]: key(c) for c in universe(book.root)}
    if now["market"]["day"] != made:
        sys.exit("Prices and odds are from different days, so no odds were saved.")
    views = {t: d["view"] for p in folder.glob("*.json") if p.stem != "lessons" for t, d in json.loads(p.read_text()).items() if "view" in d}
    book.save("odds", made, version, [dict(v, ticker=t, cik=cik[t], start=now[cik[t]]["value"]) for t, v in sorted(views.items())
                                     if now.get(cik.get(t), {}).get("day") == made])


# Results

def failures(book, ask=None):
    """Every court bankruptcy among companies we've rated. Companies no longer listed are looked up one by one."""
    path = book.home / "failures.csv"
    known = {(r["cik"], r["date"]): r for r in read(path)}
    here = {key(c): c for c in universe(book.root)}
    rated = {r["cik"]: r["ticker"] for s in book.sets("ratings") for r in read(book.home / s["file"])}
    found = [(k, here[k].get("court")) for k in rated if k in here]
    if ask:
        found += [(k, ask(k)) for k in rated if k not in here and k.isdigit()]
    for k, date in found:
        seen = [d for c, d in known if c == k]
        if date and not any(abs((day(date) - day(d)).days) < 540 for d in seen):    # the same case can be reported twice
            known[k, date] = dict(cik=k, ticker=rated[k], date=date)
    write(path, ["cik", "ticker", "date"], sorted(known.values(), key=lambda r: (r["date"], r["ticker"])))


def ask_sec(cik):
    from monitor.universe import bankruptcy
    from outlook.download import sec
    j = sec.json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
    return bankruptcy(j["filings"]["recent"], dt.date.today(), int(cik)) if j else None


def score_ratings(book, s, today):
    rows = read(book.home / s["file"])
    when = {}
    for f in read(book.home / "failures.csv"):
        if s["made"] < f["date"] <= s["due"]:
            when.setdefault(f["cik"], f["date"])
    levels = {}
    for r in rows:
        n = levels.setdefault(r["level"], [0, 0, None])
        n[0] += 1
        n[1] += r["cik"] in when
    for k, rate in EXPECTED.get(s["method"], {}).items():
        if k in levels:
            levels[k][2] = round(levels[k][0] * rate, 1)
    order = {v: i for i, v in enumerate(("High", "Watch", "Lower"))}
    return dict(made=s["made"], due=s["due"], method=s["method"], done=str(today) > s["due"], levels=sorted(([k, *v] for k, v in levels.items()), key=lambda x: order.get(x[0], 9)),
                failed=[[r["ticker"], when[r["cik"]], r["level"]] for r in rows if r["cik"] in when])


def outcomes(book, s):
    """Each company's gain since the prediction. Frozen in a results file the first time prices reach the due date."""
    path = book.home / "results" / pathlib.Path(s["file"]).name
    if path.exists():
        return read(path), True
    now = values(book)
    if "market" not in now:
        return [], False
    at, starts = now["market"]["day"], read(book.home / "starts.csv")
    base = next(float(r["value"]) for r in starts if r["made"] == s["made"])
    market = float(now["market"]["value"]) / base - 1
    rows = [dict(ticker=r["ticker"], change=f'{float(now[r["cik"]]["value"]) / float(r["start"]) - 1:.4f}', market=f"{market:.4f}", day=now[r["cik"]]["day"])
            for r in read(book.home / s["file"])]
    if at >= s["due"]:
        write(path, ["ticker", "change", "market", "day"], rows)
        return rows, True
    return rows, False


def note_start(book):
    """Remember the market's value on each day odds were made."""
    path, have = book.home / "starts.csv", read(book.home / "starts.csv")
    now = values(book).get("market")
    for s in book.sets("odds"):
        if now and s["made"] == now["day"] and s["made"] not in {r["made"] for r in have}:
            have.append(dict(made=s["made"], value=now["value"]))
    write(path, ["made", "value"], have)


def score_odds(book, s):
    said, (got, done) = read(book.home / s["file"]), outcomes(book, s)
    out = dict(made=s["made"], due=s["due"], method=s["method"], done=done, n=len(said), at=s["due"] if done else max((r["day"] for r in got), default=s["made"]))
    out["days"] = (day(out["at"]) - day(s["made"])).days
    if not got or out["days"] < EARLY:
        return out
    change, market = [float(r["change"]) for r in got], float(got[0]["market"])
    beat, lost = [c > market for c in change], [c < 0 for c in change]
    mean = lambda x: round(sum(x) / len(x), 4)
    fifth = [min(int(float(r["rank"]) * 5), 4) for r in said]
    out["market"] = market
    out["fifths"] = [dict(n=len(i), gain=mean([change[k] for k in i]), beat=mean([beat[k] for k in i]), lost=mean([lost[k] for k in i]),
                          said_beat=mean([float(said[k]["beat"]) for k in i]), said_lost=mean([float(said[k]["lose"]) for k in i]))
                     for q in range(5) if (i := [k for k, f in enumerate(fifth) if f == q])]
    if done:
        for name, truth in (("beat", beat), ("lose", lost)):
            p, share = [float(r[name]) for r in said], mean(truth)
            out[f"miss_{name}"] = mean([(a - b) ** 2 for a, b in zip(p, truth)])
            out[f"miss_{name}_same_for_all"] = round(share * (1 - share), 4)
        out["inside"] = mean([float(r["lo"]) <= c <= float(r["hi"]) for r, c in zip(said, change)])
    return out


def page(book, today):
    _, rows = companies(book.root)
    names = {key(c): c["name"] for c in universe(book.root)}
    ratings, odds = [score_ratings(book, s, today) for s in book.sets("ratings")], [score_odds(book, s) for s in book.sets("odds")]
    mixes = [[r["date"], r["mix"], float(r["bad_month"]), float(r["actual"]) if r["actual"] else None] for rs in book.mixes().values() for r in rs]
    sealed = [[s["kind"], s["made"], s["due"], s["method"], int(s["rows"]), s["sha256"], s["file"]] for s in book.ledger]
    said = {}
    for s in book.sets("ratings"):
        for r in read(book.home / s["file"]):
            said.setdefault(r["cik"], dict(t=r["ticker"], name=names.get(r["cik"], r["ticker"]), r=[], o=[]))["r"].append([s["made"], r["level"], s["method"]])
    for s in book.sets("odds"):
        got, done = outcomes(book, s)
        after = {r["ticker"]: [float(r["change"]), float(r["market"]), r["day"]] for r in got}
        for r in read(book.home / s["file"]):
            said.setdefault(r["cik"], dict(t=r["ticker"], name=names.get(r["cik"], r["ticker"]), r=[], o=[]))["o"].append(
                [s["made"], *(float(r[k]) for k in ("beat", "lose", "lo", "hi")), *after.get(r["ticker"], [0, 0, s["made"]]), int(done)])
    failed = {f["cik"]: f["date"] for f in read(book.home / "failures.csv")}
    for k, c in said.items():
        if k in failed:
            c["failed"] = failed[k]
    out = book.root / "docs/scorecard"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(pathlib.Path(__file__).parent / "web/index.html", out / "index.html")
    j = lambda o: json.dumps(o, separators=(",", ":"), allow_nan=False)
    (out / "data.json").write_text(j(dict(updated=str(today), early=EARLY, ratings=ratings, odds=odds, mixes=mixes, sealed=sealed)))
    (out / "companies.json").write_text("[\n" + ",\n".join(j(c) for c in sorted(said.values(), key=lambda c: c["t"])) + "\n]\n")


def main(weekly=False, root=ROOT, today=None):
    book = Book(root)
    book.check()
    save_ratings(book)
    save_mixes(book)
    if weekly:
        from outlook import panel
        read_one = lambda t: panel.read(t)[0].adj if (panel.CACHE / f"px/{t}.npz").exists() else None
        follow(book, read_one, read_one("^SP500TR"))
        save_odds(book)
        note_start(book)
    failures(book, ask_sec if weekly else None)
    page(book, today or dt.date.today())


if __name__ == "__main__":
    main("--prices" in sys.argv)
