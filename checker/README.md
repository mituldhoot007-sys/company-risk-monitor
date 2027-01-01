# Investment risk checker

Says in pounds how much a mix of shares, funds and crypto could lose in a bad month, whether it is really
spread out, which holding causes the risk, and what three past crashes would do to it.

    python -m checker.build                     # download prices, write docs/investments/
    python -m checker.backtest /tmp/long.pkl    # rerun the test on about 25 years of prices (keep the cache out of git)
    python -m pytest tests/test_checker.py      # no internet needed, but needs Node

**Method.** Scaled historical simulation (Hull and White, 1998): every four-week stretch of the past ten years,
resized to how jumpy the mix is now. The bad-month figure is the 5% point; the average beyond it is the expected shortfall.

**Test.** Settings chosen on 2005-2014, scored once on 2015-2026: 300 random mixes, 155 months.

| | Months worse than predicted (should be 5%) | Error score, lower is better |
|---|---|---|
| This model | 5.7% | 6.79 |
| Plain history | 6.1% | 6.75 |
| Bell curve | 4.6% | 6.76 |

The model is well calibrated but did not beat the simpler methods on the error score. Mixes in the same month are
not independent, so the 95% range for its 5.7% is 3.7% to 7.8%. Only companies still trading today could be included, which flatters every method.

**Data repairs.** Pounds/pence mix-ups, London funds switching between dollar and pound quotes, splits the source
missed, one-day spikes, stale prices. Short histories are filled from similar holdings and flagged on the page.

**Limits.** Any holding outside `data/investments/universe.csv` needs a stand-in; add a line to that file to cover it.
The live page refreshes every Saturday with Friday's closing prices. They come from Yahoo Finance's unofficial feed, which could change or stop.

`data/investments/live_record.csv` stores weekly predictions for five fixed mixes before the outcome is known.
