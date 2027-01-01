"""Download free public data. Every series comes back as {(year, month): value}."""
import csv, datetime as dt, io, json, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
ONS = "https://www.ons.gov.uk/economy/inflationandpriceindices/timeseries/d7g7/mm23/data"
# Each site accepts a different kind of name: ONS refuses Python's default one, FRED refuses most
# others, and Yahoo only answers browsers.
NAMES = {"ons.gov.uk": "data-reader/1.0", "yahoo.com": "Mozilla/5.0"}
PYTHON = f"Python-urllib/{sys.version_info[0]}.{sys.version_info[1]}"
MONTHS = {m: i + 1 for i, m in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}


def get(url, tries=3):
    for n in range(tries):
        try:
            head = {"User-Agent": next((n for h, n in NAMES.items() if h in url), PYTHON)}
            req = urllib.request.Request(url, headers=head)
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode()
        except OSError:
            if n == tries - 1:
                raise
            time.sleep(3 * (n + 1))


def parse_fred(text):
    """Month -> last value published in that month, plus the last date seen."""
    out, last = {}, None
    for date, value in list(csv.reader(io.StringIO(text)))[1:]:
        if value in ("", "."):
            continue
        y, m, _ = map(int, date.split("-"))
        out[y, m], last = float(value), date
    return out, last


def fred(series):
    return parse_fred(get(FRED + series))


def parse_ons(text):
    """ONS 12-month CPI rate (series D7G7), in percent."""
    return {(int(r["year"]), MONTHS[r["month"][:3].upper()]): float(r["value"])
            for r in json.loads(text)["months"]}


def parse_yahoo(text):
    r = json.loads(text)["chart"]["result"][0]
    out = {}
    for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]):
        if c is not None:
            d = dt.datetime.fromtimestamp(t, dt.timezone.utc) + dt.timedelta(hours=12)
            out[d.year, d.month] = c
    return out


def world_index():
    now = int(time.time())
    return parse_yahoo(get(f"{YAHOO}%5E990100-USD-STRD?period1=0&period2={now}&interval=1mo"))


def prev(ym, k=1):
    n = ym[0] * 12 + ym[1] - 1 - k
    return n // 12, n % 12 + 1


def load(today=None):
    """Everything the model needs, lined up by month."""
    today = today or dt.date.today()
    names = ["GBRCPIALLMINMEI", "IUDSOIA", "IRSTCI01GBM156N", "IRLTLT01GBM156N", "DEXUSUK"]
    with ThreadPoolExecutor(7) as pool:
        ons, world = pool.submit(get, ONS), pool.submit(world_index)
        (old_cpi, _), (sonia, sonia_date), (short, _), (gilt, _), (fx, _) = pool.map(fred, names)
    world = world.result()
    # OECD's CPI index runs from 1955 but stops in 2025; the official ONS rate wins where both exist
    yoy = {k: 100 * (v / old_cpi[prev(k, 12)] - 1)
           for k, v in old_cpi.items() if prev(k, 12) in old_cpi}
    yoy.update(parse_ons(ons.result()))
    for k, v in sonia.items():                    # fill the latest month of the overnight rate
        short.setdefault(k, v)
    this = (today.year, today.month)              # a month still in progress is not a month
    price = {k: world[k] / fx[k] for k in world if k in fx and k < this}
    return dict(yoy=yoy, short=short, gilt=gilt, price=price,
                sonia=sonia[max(sonia)], sonia_date=sonia_date)
