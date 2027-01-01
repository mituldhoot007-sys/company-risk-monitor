"""Collect everything the outlook needs, politely, into .cache/outlook. Safe to stop and restart.

px/  every listed company's full daily price history, adjusted for splits and dividends (Yahoo)
ev/  every 8-K, the form US companies must file when something important happens (SEC)
fr/  yearly accounts for all companies at once (SEC "frames")
"""
import gzip, json, queue, sys, threading, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache/outlook"
FLOWS = ["NetIncomeLoss", "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
         "GrossProfit", "NetCashProvidedByUsedInOperatingActivities", "PaymentsToAcquirePropertyPlantAndEquipment",
         "ResearchAndDevelopmentExpense"]
LEVELS = ["Assets", "StockholdersEquity", "Liabilities"]
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{}?period1=0&period2={}&interval=1d&events=split"


class Site:
    """One website: never asked more often than every `gap` seconds, with a rest when it says no."""
    def __init__(self, gap, headers):
        self.gap, self.headers, self.lock, self.last = gap, headers, threading.Lock(), 0.0

    def json(self, url):
        for attempt in range(4):
            with self.lock:
                time.sleep(max(0, self.last + self.gap - time.time()))
                self.last = time.time()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=self.headers), timeout=40) as r:
                    body = r.read()
                return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)
            except urllib.error.HTTPError as e:
                if e.code in (400, 404, 422):
                    return None
                time.sleep(15 * 2 ** attempt)
            except (OSError, ValueError):
                time.sleep(3)
        return None


yahoo = Site(.25, {"User-Agent": "Mozilla/5.0"})
sec = Site(.15, {"User-Agent": "data-reader contact-not-set", "Accept-Encoding": "gzip"})


def shelf(ticker):
    """Companies are filed by their first two letters, so the page only loads a small file."""
    return "".join(c for c in ticker if c.isalnum())[:2]


def everyone():
    return [c for c in json.loads((ROOT / "data/universe.json").read_text()) if c["t"]]


def in_parallel(work, items, threads):
    q = queue.Queue()
    for i in items:
        q.put(i)

    def loop():
        while True:
            try:
                item = q.get_nowait()
            except queue.Empty:
                return
            try:
                work(item)
            except (KeyError, IndexError, TypeError, ValueError) as e:
                print("skip", item, type(e).__name__)
    pool = [threading.Thread(target=loop) for _ in range(threads)]
    [t.start() for t in pool]
    [t.join() for t in pool]


def price(ticker):
    j = yahoo.json(YAHOO.format(urllib.parse.quote(ticker.replace(".", "-")), int(time.time())))
    if not j:
        return
    r = j["chart"]["result"][0]
    quote, adjusted = r["indicators"]["quote"][0], r["indicators"]["adjclose"][0]["adjclose"]
    num = lambda x: np.array([np.nan if v is None else v for v in x], float)
    splits = (r.get("events") or {}).get("splits") or {}
    part = CACHE / f"px/{ticker}.part.npz"           # finished files only ever appear whole
    np.savez_compressed(part, t=np.array(r["timestamp"]), c=num(quote["close"]), a=num(adjusted),
                        v=num(quote["volume"]), s=np.array(sorted((s["date"], s["numerator"] / s["denominator"]) for s in splits.values()) or np.zeros((0, 2))))
    part.rename(CACHE / f"px/{ticker}.npz")


def frame(job):
    kind, tag, unit, period = job
    j = sec.json(f"https://data.sec.gov/api/xbrl/frames/{kind}/{tag}/{unit}/{period}.json")
    rows = [[d["cik"], d["end"], d["val"]] for d in j["data"]] if j else []
    (CACHE / f"fr/{tag}_{period}.json").write_text(json.dumps(rows))


def frames(last_year):
    out = []
    for y in range(2009, last_year + 1):
        out += [("us-gaap", t, "USD", f"CY{y}") for t in FLOWS]
        out += [(k, t, u, f"CY{y}Q{q}I") for q in (1, 2, 3, 4)
                for k, t, u in [("us-gaap", t, "USD") for t in LEVELS] + [("dei", "EntityCommonStockSharesOutstanding", "shares")]]
    return out


def filings(cik):
    j = sec.json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    if not j:
        return
    parts = [j["filings"]["recent"]] + [sec.json("https://data.sec.gov/submissions/" + f["name"]) or {} for f in j["filings"]["files"]]
    ev = [[d, a, i, n] for p in parts if p for f, d, a, i, n in
          zip(p["form"], p["filingDate"], p["acceptanceDateTime"], p["items"], p["accessionNumber"]) if f == "8-K" and i]
    (CACHE / f"ev/{cik}.json").write_text(json.dumps(dict(sic=j.get("sic"), ev=ev)))


def main():
    for d in ("px", "ev", "fr"):
        (CACHE / d).mkdir(parents=True, exist_ok=True)
    have = lambda p: (CACHE / p).exists()
    who = everyone()
    tickers = ["^GSPC", "^SP500TR"] + sorted({c["t"] for c in who})
    jobs = [j for j in frames(time.gmtime().tm_year) if not have(f"fr/{j[1]}_{j[3]}.json")]

    def from_sec():
        in_parallel(frame, jobs, 4)
        in_parallel(filings, [c["cik"] for c in who if not have(f"ev/{c['cik']}.json")], 6)
    side = threading.Thread(target=from_sec)
    side.start()
    in_parallel(price, [t for t in tickers if not have(f"px/{t}.npz")], 10)
    side.join()
    got = len(list((CACHE / "px").glob("*.npz"))), len(list((CACHE / "ev").glob("*.json")))
    print(f"{got[0]} price histories and {got[1]} filing lists for {len(who)} companies")
    if min(got) < .85 * len(who):
        sys.exit("Too much is missing, so the last good version stays.")


if __name__ == "__main__":
    main()
