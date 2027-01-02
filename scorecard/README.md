# Scorecard

Saves every prediction the site makes on the day it's made, then scores it when the result is known.

| Prediction | Saved | Result | Judged on |
|---|---|---|---|
| Company ratings | Every 4 weeks | 1 year later | Did "Be careful" companies file for bankruptcy more often than the rest? From method 2, did about as many fail in each group as in the method's own test (`data/learning/log.json`)? |
| Share odds | Every 4 weeks | 1 year later | Did higher-ranked shares beat the market more often and lose money less often? Were the chances better than one chance for all? |
| Investment warnings | Every Friday, 5 example mixes | 4 weeks later | Was the result worse than the warning about 5 times in 100? |

These rules were written on 1 January 2027, before any result was in.

- **Method changes:** a new method gets a new saved set straight away, and sets are never mixed. Ratings take their version from `method` in
  `docs/companies/data.json`. Odds take theirs from `METHOD` in `outlook/__init__.py`.
- **No edits:** `data/scorecard/ledger.csv` holds a SHA-256 fingerprint of each set. The job stops if a saved set has changed.
- **Lost companies:** `values.csv` follows each company's share value with dividends. One that leaves the market keeps its last value,
  so failures aren't dropped. Shares that were bought out are treated as cash from that day.
- **Bankruptcies:** item 1.03 of form 8-K at the US regulator. Companies that don't file that form, such as many foreign ones, can be missed.
- **London companies** are left out, because this source can't see their failures and the rating was only tested on US ones.
- **Standings before the due date** appear after 28 days and are labelled as unfinished.

The set dated 31 December 2026 matches the odds first shown on the site. An earlier copy of that list used a ranking that was replaced before the page went live, so it was removed.

Run `python -m scorecard.build` on weekdays, and add `--prices` after `outlook.build`.
