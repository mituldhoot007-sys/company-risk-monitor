"""One-off download of long history, kept outside the repository. Used for the back-test and past shocks."""
import pathlib
import sys

import pandas as pd

from . import prices

START = "1999-12-01"


def load(cache):
    cache = pathlib.Path(cache)
    if not cache.exists():
        universe = pd.read_csv("data/investments/universe.csv")
        raw, failed = prices.download_all(list(universe.symbol), START)
        print("no data:", failed)
        names = prices.rate_symbols(c for c, _ in raw.values())
        rates, _ = prices.download_all(list(names.values()), START)
        rates = {c: prices.clean(rates[s][1]) for c, s in names.items()}
        kind = universe.set_index("symbol").kind
        per_pound = 1 / rates["USD"]

        def tidy(symbol, currency, series):
            series = prices.clean(series, kind[symbol] != "crypto")
            if symbol.endswith(".L") and "fund" in kind[symbol]:
                series = prices.fix_currency_line(series, per_pound)
            return prices.in_pounds(currency, series, rates)

        frame = pd.DataFrame({
            s: tidy(s, c, p) for s, (c, p) in raw.items()
        }).sort_index()
        frame.to_pickle(cache)
    return pd.read_pickle(cache)


if __name__ == "__main__":
    print(load(sys.argv[1]).shape)
