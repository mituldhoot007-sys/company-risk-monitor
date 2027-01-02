"""Keep learning, and prove it: four times a year other ways of learning are tested against the one in use.

Every week the way in use learns again from the newest finished results. That routine is itself what the test replays, year by year.
Changing the routine is different, so a challenger only takes over on a clear win:
  1. its chances were closer to what happened since 2012 and the gain is too big to be luck, even after trying several challengers
  2. they were also closer in the newest two years of finished results
Every try is added to data/outlook/learning.json, including the failures. A switch changes the method number, so the scorecard
judges each version separately.
"""
import datetime as dt, json
import numpy as np
from . import predict
from .download import ROOT

LOG = ROOT / "data/outlook/learning.json"
SINCE, EVERY, CHANCE = 2012, 85, .05    # first test year, days between tries, and how often pure luck may pass
WAYS = {  # written down on 2 January 2027 before any of them was tried, except "first"
    "first": dict(words="Learns from all past years, mixing a simple formula with decision trees"),
    "recent": dict(words="Learns only from the newest 10 years", learn=dict(years=10)),
    "recent odds": dict(words="Same ranking, but works out the chances from the newest 5 years", odds=dict(years=5)),
    "cautious": dict(words="Same ranking, but pulls every chance halfway to the average", odds=dict(caution=.5)),
    "formula": dict(words="Uses only the simple formula", learn=dict(parts=("line",))),
    "trees": dict(words="Uses only the decision trees", learn=dict(parts=("trees",))),
}


def read(path=LOG):
    return json.loads(path.read_text())


def in_use(log):
    return log["versions"][-1]


def replay(way, X, y, total, m, months, jumpy):
    """What this way of learning would have said each year, using only results known by then."""
    w = WAYS[way]
    s = predict.walk_forward(X, y, m, months, **w.get("learn", {}))
    place, said = predict.forecasts(s, jumpy, y, total, m, months, SINCE, **w.get("odds", {}))
    return s, place, said


def misses(said):
    """Average squared miss of the two stated chances, per month."""
    return ((said.p - said.hit) ** 2 + (said.q - said.lost) ** 2).groupby(said.m).mean() / 2


def compare(old, new, months, tries, seed=0):
    """Positive numbers mean the challenger was closer. One-year results overlap, so luck is judged on blocks of two years."""
    gain = misses(old) - misses(new)
    yearly = gain.groupby(months.year.values[gain.index]).mean().values
    n, rng = len(yearly), np.random.default_rng(seed)
    starts = rng.integers(0, n - 1, size=(20000, -(-n // 2)))
    redrawn = yearly[np.stack([starts, starts + 1], axis=2).reshape(20000, -1)[:, :n]].mean(axis=1)
    luck, newest = float((redrawn <= 0).mean()), float(gain.iloc[-24:].mean())
    return dict(miss=round(float(misses(new).mean()), 5), gain=round(float(gain.mean()), 5), luck=round(luck, 4), newest=round(newest, 5),
                better_years=int((yearly > 0).sum()), years=n, passed=bool(gain.mean() > 0 and luck < CHANCE / tries and newest > 0))


def due(log, today):
    return not log["tries"] or (today - dt.date.fromisoformat(log["tries"][-1]["date"])).days >= EVERY


def choose(data, today=None, path=LOG):
    """Returns the replay of the way in use, after a try if one is due."""
    log, today = read(path), today or dt.date.today()
    way, months = in_use(log)["way"], data[4]
    mine = replay(way, *data)
    if not due(log, today):
        return way, mine, log
    others, runs = [w for w in WAYS if w != way], {}
    result = dict(date=str(today), against=way, miss=round(float(misses(mine[2]).mean()), 5), until=str(months[mine[2].m.max()].date())[:7], challengers={})
    for w in others:
        run = replay(w, *data)
        result["challengers"][w] = compare(mine[2], run[2], months, len(others))
        print(w, result["challengers"][w], flush=True)
        runs[w] = run if result["challengers"][w]["passed"] else None
    won = [w for w in others if runs[w]]
    best = max(won, key=lambda w: result["challengers"][w]["gain"], default=None)
    result["winner"] = best
    log["tries"].append(result)
    if best:
        log["versions"].append(dict(method=str(int(in_use(log)["method"]) + 1), way=best, since=str(today)))
        way, mine = best, runs[best]
    return way, mine, log


def save(log, path=LOG):
    path.write_text(json.dumps(log, indent=1) + "\n")
