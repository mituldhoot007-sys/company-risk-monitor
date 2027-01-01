"""Daily job: download prices, work out ten years of weekly returns in pounds, write docs/investments/.

python -m checker.build
If some downloads fail, yesterday's figures for those holdings are kept. If many fail, nothing is published.
"""
import base64
import json
import pathlib
import zlib

import numpy as np
import pandas as pd

from . import model, prices

OUT = pathlib.Path("docs/investments")
WEB = pathlib.Path(__file__).parent / "web"
WEEKS = 522
SCALE = 8000            # weekly log returns are stored as whole numbers; 8000 keeps errors under 0.01%
SHOCKS = {"crash2008": ("2007-10-12", "2009-03-06"), "covid2020": ("2020-02-19", "2020-03-23"),
          "rates2022": ("2021-12-31", "2022-10-14")}
REFERENCES = {"shares": "SWDA.L", "bonds": "AGBP.L", "gold": "SGLN.L", "gilts": "IGLT.L"}


def fill_gaps(weekly, kinds):
    """Young holdings have no ten-year record. Before their first price, use the average for their kind,
    scaled by how strongly they have followed it, plus noise like their own. Returns weeks of real data."""
    filled, real = weekly.copy(), weekly.notna().sum()
    for kind, members in kinds.groupby(kinds).groups.items():
        block = weekly[[m for m in members if m in weekly]]
        if block.shape[1] == 0:
            continue
        average = block.mean(axis=1)
        typical = block.sub(average, axis=0).std().median()
        for symbol in block:
            own = block[symbol].notna()
            n = int(own.sum())
            if n == len(block):
                continue
            x, y = average[own], block[symbol][own]
            slope = np.polyfit(x, y, 1)[0] if n > 8 else 1.0
            slope = (n * np.clip(slope, 0, 3) + 52) / (n + 52)           # lean towards 1 when there is little data
            rest = (y - slope * x).std() if n > 8 else typical
            spread = (n * rest + 52 * typical) / (n + 52)
            noise = np.random.default_rng(zlib.crc32(symbol.encode())).standard_t(4, len(block)) / np.sqrt(2) * spread
            guess = (slope * average + noise).clip(lower=-0.9)
            filled.loc[~own, symbol] = guess[~own]
    return filled.fillna(0.0), real


def shock_table(daily):
    """Fall or rise over each past shock, for holdings that traded before it began."""
    table = {}
    for name, (start, end) in SHOCKS.items():
        start, end = pd.Timestamp(start), pd.Timestamp(end)
        for symbol in daily:
            line = daily[symbol].dropna()
            if len(line) and line.index[0] <= start:
                table[(symbol, name)] = line.asof(end) / line.asof(start) - 1
    return pd.Series(table).unstack().reindex(columns=list(SHOCKS))


# London funds have no 2008 prices in this source, so each kind borrows a long-lived equivalent, in pounds:
# US mutual funds and trackers, the FTSE 100 and FTSE 250 (without dividends), and hedged global bonds.
CRASH_2008 = {"world fund": -0.37, "US fund": -0.35, "UK fund": -0.47, "Europe fund": -0.45,
              "Asia and emerging fund": -0.46, "theme fund": -0.29, "property fund": -0.56, "bond fund": 0.08,
              "mixed fund": -0.19, "cash-like fund": 0.0, "gold and commodities": 0.79}


def fill_shocks(shocks, kinds):
    shocks = shocks.reindex(kinds.index)
    average = shocks.groupby(kinds).transform("mean")
    borrowed = kinds.map(CRASH_2008)
    average["crash2008"] = borrowed.fillna(average.crash2008)
    shares = shocks[kinds.str.contains("company")].mean()
    return shocks.fillna(average).fillna(shares), shocks.isna()


def middle_of_the_road(weekly, kinds, real):
    """For each kind, the long-lived holding whose ups and downs are the most average."""
    chosen = {}
    for kind, members in kinds.groupby(kinds).groups.items():
        size = weekly[[m for m in members if m in weekly and real[m] >= WEEKS - 2 and (weekly[m] == 0).mean() < 0.03]].std()
        if len(size):
            chosen[kind] = (size - size.median()).abs().idxmin()
    return chosen


def download_daily(universe, start):
    raw, failed = prices.download_all(list(universe.index), start)
    names = prices.rate_symbols(c for c, _ in raw.values())
    rates, lost = prices.download_all(list(names.values()), start)
    if lost:
        raise SystemExit(f"Exchange rates missing: {lost}")
    rates = {c: prices.clean(rates[s][1]) for c, s in names.items()}
    per_pound = 1 / rates["USD"]
    daily = {}
    for symbol, (currency, series) in raw.items():
        kind = universe.kind[symbol]
        series = prices.clean(series, kind != "crypto")
        if symbol.endswith(".L") and "fund" in kind:
            series = prices.fix_currency_line(series, per_pound)
        daily[symbol] = prices.in_pounds(currency, series, rates)
    return daily, failed


def unpack(data):
    flat = np.frombuffer(base64.b64decode(data["returns"]), "<i2").reshape(len(data["symbols"]), data["weeks"])
    return pd.DataFrame(np.expm1(flat.T / SCALE), columns=data["symbols"])


def main():
    universe = pd.read_csv("data/investments/universe.csv").set_index("symbol")
    today = pd.Timestamp.now(tz="Europe/London").tz_localize(None).normalize()
    last = today - pd.Timedelta(days=1)
    last -= pd.Timedelta(days=max(0, last.weekday() - 4))                # the latest finished weekday
    grid = pd.date_range(end=last, periods=WEEKS + 1, freq="7D")
    daily, failed = download_daily(universe, grid[0] - pd.Timedelta(days=15))
    weekly = pd.DataFrame({s: prices.weekly_returns(line[:last], grid) for s, line in daily.items() if len(line)})
    gone = [s for s in weekly if np.isnan(weekly[s].iloc[-1])]           # no longer trading, or stale
    weekly = weekly.drop(columns=gone)
    print(f"{weekly.shape[1]} of {len(universe)} holdings; failed {failed}; stale {gone}")
    if weekly.shape[1] < 0.9 * len(universe):
        raise SystemExit("Too many holdings missing, so the live page is left as it is.")
    for need in REFERENCES.values():
        assert need in weekly, f"{need} is needed by the page"

    kinds = universe.kind[weekly.columns]
    filled, real = fill_gaps(weekly, kinds)
    kept = []
    previous = OUT / "data.json"
    if failed and previous.exists():
        old = json.loads(previous.read_text())
        if old["weeks"] == WEEKS and (last - pd.Timestamp(old["asof"])).days <= 10:
            before, age = unpack(old), dict(zip(old["symbols"], old["real"]))
            for symbol in set(failed) & set(before):
                filled[symbol], real[symbol] = before[symbol].values, age[symbol]
                kept.append(symbol)
    kinds = universe.kind[filled.columns]
    shocks, guessed = fill_shocks(pd.read_csv("data/investments/past_shocks.csv").set_index("symbol"), kinds)
    packed = np.clip(np.round(np.log1p(filled.clip(lower=-0.98)) * SCALE), -32767, 32767).astype("<i2")
    test = json.load(open("data/investments/backtest.json"))
    data = dict(
        asof=str(last.date()), weeks=WEEKS, scale=SCALE,
        symbols=list(filled.columns), names=list(universe.name[filled.columns]), kinds=list(kinds),
        real=[int(real[s]) for s in filled], kept=kept,
        shocks=[[round(float(v), 4) for v in row] for row in shocks.values],
        shockGuessed=[[int(v) for v in row] for row in guessed.values],
        typical=middle_of_the_road(filled, kinds, real), references=REFERENCES, test=test,
        returns=base64.b64encode(packed.values.T.tobytes()).decode(),
    )
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "model.js"):  # the site's last build step fills in the <!--NAV--> mark
        (OUT / name).write_text((WEB / name).read_text())
    (OUT / "data.json").write_text(json.dumps(data, separators=(",", ":")))
    record(filled, last)


MIXES = {"World fund": {"VWRP.L": 1}, "Half shares, half gilts": {"VWRP.L": .5, "IGLT.L": .5},
         "US tech shares": {s: .2 for s in ("NVDA", "AAPL", "MSFT", "AMZN", "TSLA")},
         "UK shares": {s: .2 for s in ("LLOY.L", "BP.L", "RR.L", "TSCO.L", "VOD.L")},
         "Shares and Bitcoin": {"VWRP.L": .8, "BTC-GBP": .2}}


def record(weekly, last, path="data/investments/live_record.csv"):
    """Once a week, write down the prediction for five fixed mixes before the outcome is known."""
    if last.weekday() != 4:  # Fridays only, so every prediction lines up with a later run
        return
    path = pathlib.Path(path)
    log = pd.read_csv(path) if path.exists() else pd.DataFrame(columns=["date", "mix", "bad_month", "actual"])
    if len(log) and (last - pd.Timestamp(log.date.iloc[-1])).days < 7:
        return
    for i, row in log[log.actual.isna()].iterrows():
        passed = (last - pd.Timestamp(row.date)).days
        if passed >= 28 and passed % 7 == 0 and set(MIXES[row.mix]) <= set(weekly):
            line = sum(weekly[s] * w for s, w in MIXES[row.mix].items()).values
            end = len(line) - passed // 7 + 4
            log.loc[i, "actual"] = round(float(np.prod(1 + line[end - 4 : end]) - 1), 4)
    new = [dict(date=str(last.date()), mix=name, actual=None,
                bad_month=round(model.bad_month(model.scenarios(sum(weekly[s] * w for s, w in mix.items()).values))[0], 4))
           for name, mix in MIXES.items() if set(mix) <= set(weekly)]
    log = pd.DataFrame(new) if log.empty else pd.concat([log, pd.DataFrame(new)])
    log[["date", "mix", "bad_month", "actual"]].to_csv(path, index=False)


if __name__ == "__main__":
    main()
