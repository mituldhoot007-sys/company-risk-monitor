# Company default risk monitor

Which well-known US companies could struggle to pay their bills? This project answers that every
weekday, in plain English, using only free public data. Open `docs/index.html` in any browser.

## Run it (about 5 minutes the first time)

1. Install Python 3.11 or newer.
2. In this folder run `pip install -r requirements.txt`
3. Run `python -m monitor.build`
4. Open `docs/index.html`

Add `--backtest` to step 3 to re-run the test on past bankruptcies. Run the checks with `python -m pytest`.

## How it updates itself

GitHub runs `.github/workflows/refresh.yml` every weekday evening, after the US market closes, and saves the new
page and ratings here. To run it by hand: Actions > "Refresh the monitor" > Run workflow.

To give the page a public web address: Settings > Pages > "Deploy from a branch" > branch `main`, folder `/docs`.
This needs the repository to be public, or a paid plan. Anyone can then see the page.

Optional: to add companies by ticker alone, save your email as a secret called `SEC_CONTACT` under
Settings > Secrets and variables > Actions. The SEC asks automated tools for a contact address.

GitHub's free runners share addresses, so Yahoo may sometimes refuse them. If a run fails, the site keeps its last good page.

## Add or remove a company

Edit `companies.csv`. You need the ticker, a sector, and the company's SEC number (`cik`), which you can
find by searching the name on sec.gov. If you set `SEC_CONTACT`, you can leave `cik` empty. `name` is optional.
Banks and insurers are refused because the method does not suit them.

## What is in here

| File | Job |
|---|---|
| `monitor/sources.py` | Downloads accounts (SEC), prices (Yahoo) and lending costs (FRED) |
| `monitor/accounts.py` | Picks out the figures, using only what was public on a given day |
| `monitor/models.py` | The maths: Merton model, Altman Z-score, interest cover |
| `monitor/score.py` | Turns three tests into Lower, Watch or High |
| `monitor/backtest.py` | Replays real bankruptcies |
| `monitor/build.py`, `monitor/page.html` | Build the page |
| `data/daily_log.csv` | Every rating, dated, so you can check it later |

Prices of the failed companies in `data/bankrupt_prices` are a saved copy from Alpha Vantage, because live sites
drop failed companies. Lending-cost data is © ICE BofA via FRED. Educational use only. Not financial advice.
