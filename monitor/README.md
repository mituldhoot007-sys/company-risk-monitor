# Is this company safe to deal with?

Search a company or brand listed in the US or London and get a plain answer on whether it looks able to pay its bills,
with practical advice for working there, buying from it or supplying it. Free public data only.

**Live page:** https://mituldhoot007-sys.github.io/company-risk-monitor/companies/

## What it covers

Companies on the main US stock exchanges that file US-style accounts, a few thousand in all. Banks, insurers,
property companies and shell companies are listed but not rated, because the method does not suit them.
Private companies and most companies listed elsewhere are not covered.

**London.** About 280 companies on the London Stock Exchange are covered too, leaving out banks, insurers, funds and
property companies. Their figures come from the labelled yearly reports that UK listed companies must publish, collected
by XBRL International at [filings.xbrl.org](https://filings.xbrl.org), which puts no restrictions on using the data.
Things to know:

- The rating was learned and tested on US companies. It has not been tested on UK bankruptcies.
- Accounts change once a year, so they can be up to 16 months old.
- Few UK companies label their share count, so it is worked out as profit for shareholders divided by profit per share.
- A London company whose price lost over 60% in one day in the past year isn't rated: that is usually a cheap sale of new shares that the yearly accounts don't count yet.
  If rounding makes that unreliable, or the result doesn't fit the share price, the company is not rated.
- Money stays in the currency of the company's own accounts. The interest rate is the Bank of England's overnight rate
  (SONIA), because there is no free daily one-year rate.
- Smaller companies on AIM are mostly not covered, because they don't have to publish labelled accounts.
- To add a company, put a line in `data/uk_tickers.csv`. `python -m monitor.uk` reads new UK reports.

## Run it yourself

1. Install Python 3.11 or newer, then `pip install -r requirements.txt`
2. `python -m monitor.build` fetches today's prices and re-rates everything (about 20 minutes)
3. `python -m hub.build` adds the shared menu
4. `python -m http.server -d docs`, then open http://localhost:8000/companies/

Other commands: `python -m monitor.universe` re-reads every company's accounts (about 30 minutes) and
`python -m pytest` runs the checks.

## How the rating was built and tested

The rating is a logistic regression on four clues: distance to default (Merton), leverage at market value,
interest cover and the past year's share price change. It gives a chance of bankruptcy within 12 months.

- **Data:** every US-listed company that reported a bankruptcy (8-K item 1.03) since 2010, and a random 40% of those that
  did not, including companies later bought or closed. Banks, insurers and property companies are left out.
- **Tested walk-forward:** each January since 2019, a rating is taught only what was known that day, then judges the
  year ahead. 246 companies failed in those years, out of 1,774.
- **Result:** it ranks a company about to fail as riskier 93% of the time (92% to 94%), against 89% for the first rating
  and 80% for the Altman score. "Be careful" caught 84% and wrongly flagged 11%. The first rating caught 96% and wrongly
  flagged 30%. Current figures are in `data/study.json`.
- **High chances are overstated.** When version 2 gave companies more than 30%, it averaged 44%, but 23% failed. Lower
  chances matched well. So the page shows how often each of the three answers came true, not a company's own percentage.
- **Limits:** the clues and cut-offs were chosen on years before 2019 only, but the first rating's results on all years
  had been seen first. 830 bankruptcies were found, 599 of them by listed companies, and 443 had usable prices and
  accounts. Nine of those turned out to be healthy companies that had ticked the wrong box (`data/misticked.csv`), such
  as Granite Construction, and were taken out after the first test.

## How it keeps learning

`monitor/learn.py` runs every Saturday:

1. **Save.** Once a quarter it keeps the four clues for every US company rated, before anyone knows who will fail.
2. **Watch.** It adds new bankruptcies, and looks up companies that have left the stock exchange.
3. **Exam.** When another quarter's results are in, a new version is taught everything known two years ago. It and the
   version in use then judge the two years since, which neither has learned from.
4. **Switch.** The new one takes over only if its chances came closer to what happened (log loss) in at least 95% of 1,000
   redraws of the companies, and it ranks companies at least as well. The version number then changes, and the scorecard
   saves its predictions as a separate set.

Every exam, passed or failed, is in `data/learning/log.json`. Things to know:

- Version 3 replaced version 2 on 2 January 2027. The gain was small: its chances were nearer the truth, but it ranks
  companies about equally well, and caught 86% against 88% in return for fewer false alarms (12% against 13%).
  We had already seen version 2's results on some of those years when we set the rules.
- Exams overlap, because each covers two years and they come every quarter. So over many exams, a lucky win is likelier
  than the 5% a single one allows.
- It can only change how much each clue counts. It can't think of new clues, and each result takes a year to arrive.

`python -m monitor.study.fit` repeats the test from `data/study/panel.csv.gz` and the saved quarters in seconds.
Rebuilding that file from scratch takes about an hour: run `monitor.study.collect`, then `monitor.study.panel`.

## How it updates itself

GitHub runs `.github/workflows/refresh.yml` every weekday evening for share prices, and every Saturday for
accounts. To run it by hand: Actions > "Refresh the site" > Run workflow. If Yahoo refuses the request that
day, the page keeps its last good version.

Optional: save an email as a secret called `SEC_CONTACT` under Settings > Secrets and variables > Actions.
The SEC asks automated tools for a contact address. With it, new bankruptcy reports are also read to spot ticked-by-mistake ones.

## What is in here

| File | Job |
|---|---|
| `monitor/universe.py` | Finds every listed company and boils its filings down to a few figures |
| `monitor/uk.py` | Reads the yearly reports of London-listed companies |
| `monitor/accounts.py` | Picks out the figures, using only what was public on a given day |
| `monitor/prices.py` | Share prices and share splits, fetched politely |
| `monitor/models.py` | The maths: Merton model, Altman Z-score, interest cover |
| `monitor/score.py` | Turns four clues into a chance, and the chance into one rating |
| `monitor/study/` | Collects past bankruptcies and tests the rating on them |
| `monitor/learn.py` | Saves figures, finds new bankruptcies, tests new versions and switches when one wins |
| `monitor/quiz.py` | Makes the quiz by setting each bankruptcy beside three survivors that looked just as weak (run by hand) |
| `monitor/build.py` | Daily job, writes `docs/companies/data.json` |
| `monitor/page.html` | The page |
| `brands.csv` | Which company owns which brand. Add your own |
| `companies.csv` | The household names shown on the page |
| `data/rating_changes.csv` | Every rating change, dated. The jump on 1 January 2027 is the change of method |

Old share prices for the big test come from the SEC's "fails to deliver" files, which keep companies that no longer trade.
The quiz uses older copies: prices of the failed companies in `data/bankrupt_prices` are a saved copy from Alpha Vantage, because live sites
drop failed companies. Lending-cost data is © ICE BofA via FRED. Educational use only. Not financial advice.
