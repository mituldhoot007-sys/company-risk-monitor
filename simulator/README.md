# Future money simulator

Will you hit your savings goal? Enter your pay, rent, savings and goal, and this plays your plan out in 4,000
possible futures, starting from today's UK inflation and interest rates. Open `docs/money/index.html` in any browser.
What you type stays on your device.

## How the model works

Each simulated month moves three things together.

| Part | How it moves |
|---|---|
| Interest rate | Starts at the latest SONIA rate and drifts towards the 10-year government bond yield minus 1 point |
| Inflation | Starts at the latest CPI rate and drifts towards its ten-year average |
| World shares | Earn the interest rate plus a reward for risk, which is uncertain and differs between futures |

- **Surprises are real months, not bell curves.** They come from history since 1985, in runs averaging a year
  (a stationary block bootstrap). All three surprises come from the same month, so crashes keep their shape.
- **The reward for shares is deliberately cautious.** The historical average is blended with a prior of 4% a year
  that counts as 30 years of data. Each future then draws its own value from the remaining uncertainty.
- **Comparisons use the same futures** (common random numbers), so a difference comes from the plan, not luck.

## Is it any good?

`simulator/backtest.py` goes back to every third month since 1995, fits the model using only what was known then,
and compares the forecast with what happened. Results are in `data/money/latest.json` and on the page. It measures:

- **Coverage:** does the 80% range catch the truth about 80% of the time?
- **CRPS:** the average miss in pounds, against a baseline calculator with fixed growth after inflation
  (1% for savings, 5% for shares).

Known limits: the test periods overlap, so there are only about five independent 5-year periods and two 10-year ones.
Savings over 10 years were forecast too hopefully, because rates stayed near zero after 2008. Settings were not
tuned afterwards to hide this. Old inflation figures are today's versions, not the ones first published. Share
dividends are assumed to be 2% a year, because the free index leaves them out. That matches a real world tracker
fund since 2012.

## Run it

1. Install Python 3.11 or newer, plus Node.js for the tests.
2. `pip install -r requirements.txt`
3. `python -m simulator.build`
4. Open `docs/money/index.html`

Run the checks with `python -m pytest`. One of them feeds the same random numbers to the Python and browser versions
and checks that they give the same answers.

## How it updates itself

GitHub runs `.github/workflows/refresh.yml` every weekday. If a source is down or its data has gone stale, the run
fails and the page keeps its last good version. To run it by hand: Actions > "Refresh the site" > Run workflow.

## Files

| File | Job |
|---|---|
| `simulator/sources.py` | Downloads the data (ONS, FRED, Yahoo Finance) |
| `simulator/model.py` | The maths, in Python |
| `simulator/engine.js` | The same maths for the browser |
| `simulator/backtest.py` | Tests forecasts against the past |
| `simulator/build.py`, `simulator/page.html` | Build the page |

For learning, not financial advice.
