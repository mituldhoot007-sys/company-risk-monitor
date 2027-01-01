# Is this company safe to deal with?

Search a US-listed company or brand and get a plain answer on whether it looks able to pay its bills,
with practical advice for working there, buying from it or supplying it. Free public data only.

**Live page:** https://mituldhoot007-sys.github.io/company-risk-monitor/companies/

## What it covers

Companies on the main US stock exchanges that file US-style accounts, a few thousand in all. Banks, insurers,
property companies and shell companies are listed but not rated, because the method does not suit them.
Private companies and most non-US companies are not covered.

## Run it yourself

1. Install Python 3.11 or newer, then `pip install -r requirements.txt`
2. `python -m monitor.build` fetches today's prices and re-rates everything (about 20 minutes)
3. `python -m hub.build` adds the shared menu
4. `python -m http.server -d docs`, then open http://localhost:8000/companies/

Other commands: `python -m monitor.universe` re-reads every company's accounts (about 30 minutes),
`python -m monitor.build --backtest` also replays past bankruptcies, `python -m pytest` runs the checks.

## How it updates itself

GitHub runs `.github/workflows/refresh.yml` every weekday evening for share prices, and every Saturday for
accounts. To run it by hand: Actions > "Refresh the site" > Run workflow. If Yahoo refuses the request that
day, the page keeps its last good version.

Optional: save an email as a secret called `SEC_CONTACT` under Settings > Secrets and variables > Actions.
The SEC asks automated tools for a contact address.

## What is in here

| File | Job |
|---|---|
| `monitor/universe.py` | Finds every listed company and boils its filings down to a few figures |
| `monitor/accounts.py` | Picks out the figures, using only what was public on a given day |
| `monitor/prices.py` | Share prices and share splits, fetched politely |
| `monitor/models.py` | The maths: Merton model, Altman Z-score, interest cover |
| `monitor/score.py` | Turns three tests into one rating |
| `monitor/backtest.py` | Replays real bankruptcies |
| `monitor/quiz.py` | Makes the quiz by setting each bankruptcy beside three survivors that looked just as weak (run by hand) |
| `monitor/build.py` | Daily job, writes `docs/companies/data.json` |
| `monitor/page.html` | The page |
| `brands.csv` | Which company owns which brand. Add your own |
| `companies.csv` | The household names shown on the page |
| `data/rating_changes.csv` | Every rating change, dated, to check later |

Prices of the failed companies in `data/bankrupt_prices` are a saved copy from Alpha Vantage, because live sites
drop failed companies. Lending-cost data is © ICE BofA via FRED. Educational use only. Not financial advice.
