# Share outlook and news

Two questions about every US-listed company: **is it worth investing in**, and **why did its price move?**

| Command | What it does | When |
|---|---|---|
| `python -m outlook.download` | Full daily prices since listing (Yahoo), every 8-K announcement and yearly accounts (SEC) | Saturdays |
| `python -m outlook.build` | Learns from history, tests itself, writes the odds and each company's big moves | Saturdays |
| `python -m outlook.today` | Latest move for everyone, the day's biggest moves, headlines | Weekdays |

## The prediction

**In one line:** it separates shares more likely to lose money from those less likely to. It has not shown it can pick winners.

Each month, every share that costs at least $2 and trades about $500,000 a day is described by 22 facts, such as its
past-year rise, how much it swings, profits for the price, new shares issued and how investors took its last results.
Each fact is turned into a place in that month's queue. A ridge regression and small boosted trees, averaged, learn which places
came before a good year compared with other shares. Two logistic regressions turn that score, plus how much the price swings,
into the chances of beating the market and of losing money. The page ranks shares by the chance of beating the market.

**The test is walk-forward.** To forecast 2015, the model sees only 12-month outcomes that had finished by the end of 2014.
Accounts count as known 100 days after the year ends. The facts, blend and settings were fixed before any result was seen.
One change came after: shares were first ranked by the raw score, which could disagree with the chances shown beside it. Ranking by
the chance itself is consistent, and its test result is slightly worse (a gap of 0.6% a year instead of 2.1%, over slightly different years).
Results are in `docs/companies/outlook/lessons.json` and on the News page, next to a simple rival: past-year winners.

**What's wrong with it, in order of importance**

1. *Survivorship.* Only companies still listed are included. Failed and acquired ones are missing, which flatters risky shares.
2. Accounts come from the SEC's combined tables, which hold the latest version of each figure, not always the first.
3. Twelve-month outcomes overlap, so there are far fewer independent tests than forecasts.
4. Trading costs and tax are left out.

The [scorecard](../scorecard/README.md) saves the odds every four weeks before the outcome is known. That's the fully fair test, and it takes time.

## The news

- **Official announcements.** Companies must file an 8-K when something important happens. Each is matched to the first trading day
  that could react, allowing for filings after the 4pm close. Moves are measured beyond what the market explains.
- **Events.** `data/outlook/events.csv` is a hand-picked list of wars, tariffs, crises and boss scandals. Add a line to add one.
- **Market, industry or company?** Compares the move with the S&P 500 and the median of companies in the same industry.

Matching by date shows what happened at the same time. It doesn't prove the cause. Educational use only. Not financial advice.

## How it keeps learning

- **Every week** `build.py` learns again from the newest finished results. The test replays that same routine year by year.
- **Four times a year** `learn.py` tests five other ways of learning against the one in use. They are listed in `WAYS`, and were written down before any was tried.
- **A challenger takes over only on a clear win.** Its chances must be closer to what happened since 2012, by more than luck would explain
  after trying five. They must also be closer in the newest two years. One-year results overlap, so luck is judged on two-year blocks.
- **Every try is logged** in `data/outlook/learning.json`, including failures. A switch changes the method number, and the scorecard
  then judges the new version separately.

First round, 2 January 2027: no challenger won. The closest gains were under 0.1% of the average miss, which luck explains.
The same years are reused each round, so the real proof is the scorecard.
