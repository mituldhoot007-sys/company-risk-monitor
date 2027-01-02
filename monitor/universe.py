"""Weekly job: read the accounts of every US-listed company.   Usage: python -m monitor.universe

1. Ask the SEC which companies published a balance sheet in the past year.
2. Keep those listed on a US exchange.
3. Boil each one's filings down to the few figures we need, and save them in data/universe.json.

The daily job then only has to fetch share prices. Takes about half an hour, because the SEC allows
at most 10 requests a second and we stay well below that.
"""
from __future__ import annotations
import csv, html, json, re, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import astuple
from datetime import date, timedelta
import requests
from . import sources
from .accounts import Accounts, accounts_asof

EXCHANGES = {"NYSE", "Nasdaq", "CBOE"}
OUT = sources.ROOT / "data/universe.json"
MISTICKED = sources.ROOT / "data/misticked.csv"  # "bankruptcy" reports by healthy companies that ticked the wrong box
TROUBLE = re.compile(r"bankrupt|chapter\s*(7|11|15)\b|voluntary petition|receiver\b|insolven|creditors|liquidat|wind(ing)?[- ]up|administrator", re.I)
_lock, _next = threading.Lock(), [0.0]
_local = threading.local()


def sec_json(path: str) -> dict:
    """One polite SEC request: everyone together stays at 7 a second."""
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
    for attempt in range(5):
        with _lock:
            wait = max(0.0, _next[0] - time.time())
            _next[0] = max(time.time(), _next[0]) + 1 / 7
        time.sleep(wait)
        try:
            r = _local.s.get("https://data.sec.gov/" + path, headers=sources.SEC_HEADERS, timeout=60)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                raise LookupError("not found")
        except (requests.RequestException, ValueError):
            pass
        time.sleep(3 * 2 ** attempt)
    raise RuntimeError("SEC did not answer")


def quarters(today: date, n: int = 5) -> list[str]:
    y, q = today.year, (today.month - 1) // 3  # last finished quarter
    out = []
    for _ in range(n):
        if q == 0:
            y, q = y - 1, 4
        out.append(f"CY{y}Q{q}I")
        q -= 1
    return out


def why_not(sic: int) -> str | None:
    if sic == 6770:
        return "shell"
    if 6000 <= sic < 6500 or sic in (6711, 6712, 6719):
        return "bank"
    if sic == 6798 or 6500 <= sic < 6800:
        return "property"
    return None


def pack(a: Accounts) -> list:
    return [v.isoformat() if isinstance(v, date) else v for v in astuple(a)]


def unpack(row: list) -> Accounts:
    d = date.fromisoformat
    return Accounts(d(row[0]), *row[1:10], d(row[10]), *row[11:])


def about_trouble(page: str) -> bool:
    """Does a report say anything about going bust, apart from the standard heading?"""
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
    return bool(TROUBLE.search(re.sub("bankruptcy or receivership", "", text, flags=re.I)))


def misticked(cik: int, report: str, page: str, filed: str) -> bool:
    """Some healthy companies tick "bankruptcy" by mistake, so read the report itself. New mistakes are added to the list.
    The SEC only hands out reports to tools that give an email. Without one, we trust the tick."""
    with _lock:
        known = {r["report"] for r in csv.DictReader(MISTICKED.open())}
    if report in known:
        return True
    if not page or sources.CONTACT.endswith("contact-not-set"):
        return False
    try:
        r = requests.get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{report.replace('-', '')}/{page}", headers=sources.SEC_HEADERS, timeout=40)
    except requests.RequestException:
        return False
    if r.status_code != 200 or about_trouble(r.text):
        return False
    with _lock, MISTICKED.open("a") as f:
        f.write(f"{cik},{filed},{report}\n")
    return True


def bankruptcies(recent: dict, since: str, cik: int = 0) -> list[str]:
    """Dates of court cases. Companies must report one under item 1.03 of form 8-K."""
    blank = [""] * len(recent["form"])
    rows = zip(recent["filingDate"], recent["form"], recent["items"], recent.get("accessionNumber", blank), recent.get("primaryDocument", blank))
    return [d for d, f, i, report, page in rows
            if f.startswith("8-K") and "1.03" in (i or "").split(",") and d >= since and not misticked(cik, report, page if cik else "", d)]


def bankruptcy(recent: dict, today: date, cik: int = 0) -> str | None:
    """The latest court case in the past year and a half."""
    return max(bankruptcies(recent, (today - timedelta(days=540)).isoformat(), cik), default=None)


def read_company(cik: int, today: date) -> dict | None:
    info = sec_json(f"submissions/CIK{cik:010d}.json")
    listed = [t for t, x in zip(info.get("tickers") or [], info.get("exchanges") or []) if x in EXCHANGES]
    if not listed:
        return None
    sic = int(info.get("sic") or 0)
    c = {"cik": cik, "t": listed[0], "also": listed[1:], "name": info["name"], "industry": info.get("sicDescription") or "",
         "why": why_not(sic), "court": bankruptcy(info["filings"]["recent"], today, cik), "snaps": []}
    if c["why"]:
        return c
    facts = sec_json(f"api/xbrl/companyfacts/CIK{cik:010d}.json")
    seen = None
    for back in range(13, -1, -1):  # what was public one year ago, eleven months ago ... today
        day = today - timedelta(days=round(back * 30.44))
        try:
            a = accounts_asof(facts, day)
        except ValueError as e:
            problem = str(e)
            continue
        if a != seen:
            c["snaps"].append([day.isoformat(), pack(a)])
            seen = a
    if not c["snaps"]:
        c["why"] = "layout" if "split out" in problem else "missing"
    elif (today - seen.period_end).days > 300:
        c["why"], c["snaps"] = "late", []
    floats = facts.get("facts", {}).get("dei", {}).get("EntityPublicFloat", {}).get("units", {}).get("USD", [])
    if floats:  # value of shares held by outsiders, used to sanity-check our own sums
        f = max(floats, key=lambda r: (r["end"], r["filed"]))
        c["float"] = [f["end"], f["val"]]
    return c


def main(limit: int | None = None) -> None:
    today = date.today()
    ciks: set[int] = set()
    for q in quarters(today):
        try:
            ciks |= {r["cik"] for r in sec_json(f"api/xbrl/frames/us-gaap/Assets/USD/{q}.json")["data"]}
        except LookupError:
            pass
    todo = sorted(ciks)[:: max(1, len(ciks) // limit) if limit else 1]
    print(f"{len(ciks)} companies filed accounts in the past year, reading {len(todo)}", flush=True)
    done, failed = [], []

    def work(cik: int) -> None:
        try:
            c = read_company(cik, today)
            if c:
                done.append(c)
        except Exception as e:
            failed.append((cik, f"{type(e).__name__}: {e}"))
        n = next(count)
        if n % 500 == 0:
            print(f"  {n} read, {len(done)} listed, {len(failed)} failed", flush=True)

    import itertools
    count = itertools.count(1)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(work, todo))
    print("failures:", failed[:10])
    if len(failed) > 0.03 * len(todo):
        sys.exit("Too many downloads failed, keeping last week's file")
    done.sort(key=lambda c: c["t"])
    OUT.write_text("[\n" + ",\n".join(json.dumps(c, separators=(",", ":")) for c in done) + "\n]\n")
    print(f"saved {len(done)} listed companies")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
