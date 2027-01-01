# Money checks

Free tools that answer everyday money questions with live data, in plain English.
See it at [mituldhoot007-sys.github.io/company-risk-monitor](https://mituldhoot007-sys.github.io/company-risk-monitor/).

| Tool | Question it answers | How it works |
|---|---|---|
| Savings goal | Will I hit my savings goal? | [simulator/](simulator/README.md) |
| Investments | How much could my investments lose? | [checker/](checker/README.md) |
| News | Why did that share price move? | [outlook/](outlook/README.md) |
| Companies | Is this company safe? | [monitor/](monitor/README.md) |
| Companies | Is it worth investing in? | [outlook/](outlook/README.md) |
| Scorecard | Were our predictions right? | [scorecard/](scorecard/README.md) |

## Run it

1. Install Python 3.11 or newer, plus Node.js for the tests.
2. `pip install -r requirements.txt`
3. `python -m simulator.build`, `python -m monitor.build`, `python -m checker.build`, then `python -m hub.build`
4. Run `python -m http.server -d docs` and open `localhost:8000`

`hub/` makes the home page and puts the same menu on every tool. Run the checks with `python -m pytest`.

UK company accounts are re-read every Saturday morning (`.github/workflows/uk.yml`).
GitHub refreshes the site every weekday evening (`.github/workflows/refresh.yml`) and investment prices every
Saturday (`.github/workflows/investments.yml`). If one tool's data is down, that page
keeps its last good version and the others still update.

For learning, not financial advice.
