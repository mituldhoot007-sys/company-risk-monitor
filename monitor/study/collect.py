"""Step 1 of the big test: find every US bankruptcy on record and download what was public beforehand.

Usage: SEC_CONTACT=you@example.com python -m monitor.study.collect     (about 1 hour, 2 GB)

- Every company that ever filed a tagged balance sheet (2009 on), from the SEC's "frames" lists.
- Bankruptcies: the first 8-K report with item 1.03, "Bankruptcy or receivership".
- Share prices, including for companies that no longer trade: the SEC's twice-monthly "fails to deliver"
  files. They exist to list failed trades, but they also carry each share's closing price, and they
  never drop dead companies. Live price sites do, which is why the first test had only ten failures.
The SEC refuses to hand out those price files without a contact email. Nothing else needs one.
"""
from __future__ import annotations
import gzip, io, itertools, json, os, random, re, sys, time, zipfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import pandas as pd
import requests
from .. import sources
from ..universe import sec_json

DIR = sources.ROOT / ".cache/study"
SAMPLE = 0.4  # share of the companies that never failed that we read in full
INDEX = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"


def read_all() -> dict[int, dict]:
    return {r["cik"]: r for r in map(json.loads, (DIR / "subs.jsonl").open())}


def is_bank(r: dict) -> bool:  # also insurers, property and shell companies, which the site does not rate
    return int(r["sic"] or 0) // 1000 == 6


def was_listed(r: dict) -> bool:
    """On a main exchange now, or removed from one at some point (form 25)."""
    return bool(r["off"]) or any(x in ("NYSE", "Nasdaq", "CBOE") for x in r["x"] or [])


def chosen() -> tuple[list[dict], list[dict]]:
    """(companies that went bankrupt, a random 40% of those that did not). Dead companies are in both."""
    rows = [r for r in read_all().values() if not is_bank(r) and was_listed(r)]
    failed = [r for r in rows if r["hits"] and max(r["hits"]) > "2010-06"]
    return failed, [r for r in rows if not r["hits"] and random.Random(r["cik"]).random() < SAMPLE]


def find_companies() -> None:
    quarters = [f"CY{y}Q{q}I" for y in range(2009, 2027) for q in (1, 2, 3, 4) if (y, q) <= (2026, 3)]
    ciks: set[int] = set()
    for q in quarters:
        try:
            ciks |= {r["cik"] for r in sec_json(f"api/xbrl/frames/us-gaap/Assets/USD/{q}.json")["data"]}
        except LookupError:
            pass
    path = DIR / "subs.jsonl"
    todo = sorted(ciks - (set(read_all()) if path.exists() else set()))
    with path.open("a") as out:
        def work(cik: int) -> None:
            i = sec_json(f"submissions/CIK{cik:010d}.json")
            r = i["filings"]["recent"]
            hits = [d for d, f, x in zip(r["filingDate"], r["form"], r["items"]) if f.startswith("8-K") and "1.03" in (x or "").split(",")]
            off = [d for d, f in zip(r["filingDate"], r["form"]) if f in ("25", "25-NSE")]
            out.write(json.dumps({"cik": cik, "name": i["name"], "sic": i.get("sic"), "t": i.get("tickers"), "x": i.get("exchanges"),
                                  "hits": hits, "off": off, "former": [f["name"] for f in i.get("formerNames", [])]}) + "\n")
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(work, todo))


def save_accounts(cik: int) -> None:
    path = DIR / f"facts/{cik}.json.gz"
    if path.exists():
        return
    try:
        facts = sec_json(f"api/xbrl/companyfacts/CIK{cik:010d}.json")
    except LookupError:
        facts = {"facts": {}}
    keep = {s: {t: {"units": {u: rows for u, rows in node["units"].items() if u in ("USD", "shares")}}
                for t, node in tags.items()} for s, tags in facts["facts"].items() if s in ("us-gaap", "dei")}
    with gzip.open(path, "wt", compresslevel=3) as f:
        json.dump({"facts": keep}, f)


def download_prices() -> None:
    if "SEC_CONTACT" not in os.environ:
        sys.exit("Set SEC_CONTACT to your email first. The SEC asks for it before it hands out these files.")
    s = requests.Session()
    s.headers["User-Agent"] = f"student-project {os.environ['SEC_CONTACT']}"
    for link in sorted(set(re.findall(r'href="([^"]*cns[^"]*?\d{6}[^"]*\.zip)"', s.get(INDEX, timeout=60).text))):
        path = DIR / "ftd" / link.rsplit("/", 1)[1]
        if not path.exists():
            r = s.get(link if link.startswith("http") else "https://www.sec.gov" + link, timeout=90)
            r.raise_for_status()
            path.write_bytes(r.content)
            time.sleep(0.5)


def read_prices(path) -> pd.DataFrame:
    z = zipfile.ZipFile(path)
    rows = [x.split("|") for x in z.read(z.namelist()[0]).decode("latin1").splitlines()[1:]]
    d = pd.DataFrame([(r[0], r[1], r[2], "|".join(r[4:-1]), r[-1]) for r in rows if len(r) >= 6], columns=["d", "cusip", "sym", "desc", "px"])
    d["px"] = pd.to_numeric(d.px, errors="coerce")
    d["d"] = pd.to_datetime(d.d, format="%Y%m%d", errors="coerce")
    d = d[d.px > 0].dropna(subset=["d"])
    d["wk"] = (d.d - pd.Timestamp("2000-01-03")).dt.days // 7
    return d.sort_values("d").drop_duplicates(["cusip", "wk"], keep="last")  # one price a week is enough


def main() -> None:
    for sub in ("facts", "ftd"):
        (DIR / sub).mkdir(parents=True, exist_ok=True)
    download_prices()
    with ProcessPoolExecutor(4) as ex:
        px = pd.concat(ex.map(read_prices, sorted((DIR / "ftd").glob("*.zip"))), ignore_index=True)
    px.sort_values("d").drop_duplicates(["cusip", "wk"], keep="last").to_pickle(DIR / "px.pkl")
    find_companies()
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda r: save_accounts(r["cik"]), itertools.chain(*chosen())))


if __name__ == "__main__":
    main()
