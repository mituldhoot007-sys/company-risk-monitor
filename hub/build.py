"""Join the tools into one site: write the home page and put the same menu on every page.

Run this last. Each tool writes docs/<folder>/index.html with a <!--NAV--> mark right after <body>.
A tool appears in the menu and on the home page as soon as its folder exists.
"""
import datetime as dt, json, pathlib, re

ROOT = pathlib.Path(__file__).parent.parent
TOOLS = [  # folder, menu name, question, explanation, button
    ("money", "Savings goal", "Will I hit my savings goal?",
     "Enter your pay, rent and goal. See how many of 4,000 possible futures get you there, and what would help most.", "Try your numbers"),
    ("investments", "Investments", "How much could my investments lose?",
     "Pick the shares and funds you own. See what a bad month could cost in pounds, and whether you're really spread out.", "Check your mix"),
    ("news", "News", "Why did that share price move?",
     "See the biggest moves of the day, whether it was the market or the company, and the news behind it. Then see what past wars, tariffs and scandals did.", "See today's moves"),
    ("companies", "Companies", "Is this company safe, and worth investing in?",
     "Search any company listed in the US, or many in London. See if it can pay its bills. US ones also show how their shares have done since listing, and their odds for the next year.", "Look one up"),
    ("scorecard", "Scorecard", "Were our predictions right?",
     "Company, share and investment predictions are saved the day they're made, then scored when the result is in. Look up what we said about any company.", "Check our record"),
]
MARK = re.compile(r"<!--NAV-->(?:.*?<!--/NAV-->)?", re.S)
STYLE = """<style>.hub{--hi:light-dark(#0b0b10,#eef6f1);background:light-dark(#fff,#07130d);color:var(--hi);border-bottom:1px solid light-dark(#cfdcd5,#2a4437);font:600 15px/1.2 Inter,system-ui,sans-serif;padding:0 max(5vw,16px)}
.hub div{max-width:1180px;margin:auto;display:flex;flex-wrap:wrap;align-items:center;column-gap:22px}.hub a{color:inherit;text-decoration:none;min-height:46px;display:inline-flex;align-items:center;border-block:3px solid transparent}
.hub a:first-child{font:600 18px "Space Grotesk",Inter,sans-serif;margin-right:auto}.hub a[aria-current]{border-bottom-color:#00a862}.hub a:hover{text-decoration:underline;text-underline-offset:4px}.hub a:focus-visible{outline:3px solid #00a862;outline-offset:-3px}
@media(max-width:560px){.hub div{column-gap:18px}.hub a:first-child{width:100%;min-height:38px}.hub a{min-height:44px}}</style>"""


def ready(docs):
    return [t for t in TOOLS if (docs / t[0] / "index.html").exists()]


def nav(docs, here=""):
    up = "../" if here else "./"
    links = "".join(f'<a href="{up}{f}/"{" aria-current=page" if f == here else ""}>{name}</a>'
                    for f, name, *_ in ready(docs))
    return f'<!--NAV-->{STYLE}<nav class="hub" aria-label="Site"><div><a href="{up}">Money checks</a>{links}</div></nav><!--/NAV-->'


def build(root=ROOT, today=None):
    docs, missing = root / "docs", []
    for folder, *_ in ready(docs):
        path = docs / folder / "index.html"
        text = path.read_text()
        if not MARK.search(text):
            missing.append(folder)
            continue
        path.write_text(MARK.sub(lambda _: nav(docs, folder), text, count=1))
    live = json.loads((root / "data/money/latest.json").read_text())["live"]
    day = lambda s: dt.date.fromisoformat(s)
    facts = (f"UK inflation is {live['inflation']:.1f}% ({day(live['inflation_month']):%B %Y}) and the UK interest rate is "
             f"{live['rate']:.2f}% ({day(live['rate_date']).day} {day(live['rate_date']):%B}).")
    cards = "".join(f'<section class="{f}"><div class="in"><div><h2>{q}</h2><p>{text}</p><a class="go" href="./{f}/">{go}</a></div>'
                    f'{PICTURES[f]}</div></section>' for f, _, q, text, go in ready(docs))
    page = (pathlib.Path(__file__).parent / "home.html").read_text()
    count = {1: "One question", 2: "Two questions", 3: "Three questions", 4: "Four questions", 5: "Five questions"}[len(ready(docs))]
    page = page.replace("__COUNT__", count).replace("__CARDS__", cards).replace("__FACTS__", facts)
    (docs / "index.html").write_text(MARK.sub(lambda _: nav(docs), page, count=1))
    if missing:
        raise SystemExit(f"no <!--NAV--> mark in: {', '.join(missing)}")


# Simple drawings of what each tool shows. They are not data.
PICTURES = {
    "money": '<svg viewBox="0 0 320 180" aria-hidden="true"><path d="M0 168C110 150 200 90 320 6V150C210 150 110 166 0 172Z" opacity=".22"/><path d="M0 169C110 154 210 112 320 50V116C210 136 110 162 0 171Z" opacity=".35"/><path d="M0 170C110 158 210 124 320 84" fill="none" stroke="currentColor" stroke-width="5"/><path d="M0 70H320" stroke="currentColor" stroke-width="3" stroke-dasharray="2 10" stroke-linecap="round"/></svg>',
    "investments": '<svg viewBox="0 0 320 180" aria-hidden="true">' + "".join(
        f'<rect x="{i * 29 + 2}" y="{90 - h if h > 0 else 90}" width="23" height="{abs(h)}" rx="3" opacity="{1 if h < -50 else .4}"/>'
        for i, h in enumerate([34, 52, -22, 40, 62, -84, 26, 48, -14, 56, 30])) + '<path d="M0 90H320" stroke="currentColor" stroke-width="3"/></svg>',
    "news": '<svg viewBox="0 0 320 180" aria-hidden="true"><path d="M4 60L50 44L92 66L134 40L170 52L196 150L232 128L268 138L316 96" fill="none" stroke="currentColor" stroke-width="6" stroke-linejoin="round" stroke-linecap="round"/><circle cx="196" cy="150" r="12"/></svg>',
    "companies": '<svg viewBox="0 0 320 180" aria-hidden="true">' + "".join(
        f'<rect x="{x}" y="{170 - h}" width="{w}" height="{h}" rx="4" opacity="{o}"/>'
        for x, w, h, o in [(6, 66, 96, .35), (84, 60, 150, .35), (156, 72, 62, 1), (240, 70, 122, .35)]) + '<path d="M0 171H320" stroke="currentColor" stroke-width="3"/></svg>',
    "scorecard": '<svg viewBox="0 0 320 180" aria-hidden="true">' + "".join(
        f'<rect x="76" y="{y + 6}" width="{w}" height="18" rx="4" opacity=".35"/><path d="{f"M22 {y + 16}l12 12 22-26" if ok else f"M26 {y + 3}l24 24m0-24l-24 24"}" fill="none" stroke="currentColor" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>'
        for y, w, ok in [(12, 220, 1), (54, 160, 1), (96, 196, 0), (138, 130, 1)]) + '</svg>',
}

if __name__ == "__main__":
    build()
