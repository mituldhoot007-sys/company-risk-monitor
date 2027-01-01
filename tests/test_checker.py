"""The browser model and the Python model must give the same answers."""
import json
import subprocess

import numpy as np
import pandas as pd

from checker import build, model, prices


def test_browser_matches_python():
    rng = np.random.default_rng(0)
    weekly = rng.standard_t(4, 522) * 0.02
    script = ("const M=require('./checker/web/model.js');const w=JSON.parse(require('fs').readFileSync(0));"
              "const s=M.scenarios(w),b=M.badMonth(s);console.log(JSON.stringify([s,b.loss,b.average]))")
    out = json.loads(subprocess.run(["node", "-e", script], input=json.dumps(list(weekly)), capture_output=True, text=True, check=True).stdout)
    months = model.scenarios(weekly)
    np.testing.assert_allclose(out[0], months, rtol=1e-9)
    np.testing.assert_allclose(out[1:], model.bad_month(months), rtol=1e-9)


def test_blame_adds_up_and_own_bets_are_sensible():
    rng = np.random.default_rng(1)
    market, own = rng.normal(0, .02, 522), rng.normal(0, .02, 522)
    script = ("const M=require('./checker/web/model.js');const [m,o]=JSON.parse(require('fs').readFileSync(0));"
              "const mix=M.mix([m,o],[.5,.5]),s=M.scenarios(mix),b=M.blame([m,o],[.5,.5],s,M.badMonth(s).cut);"
              "console.log(JSON.stringify([b[0]+b[1],M.ownBets(m,[m]).share,M.ownBets(mix,[m]).share]))")
    total, none, half = json.loads(subprocess.run(["node", "-e", script], input=json.dumps([list(market), list(own)]), capture_output=True, text=True, check=True).stdout)
    assert abs(total - 1) < 1e-9 and none < 1e-9 and 0.3 < half < 0.7


def days(values):
    return pd.Series(values, index=pd.bdate_range("2024-01-01", periods=len(values)), dtype=float)


def test_faults_are_repaired():
    assert np.allclose(prices.clean(days([100, 101, 1.02, 1.03])).pct_change().dropna(), [.01, .0099, .0098], atol=.001)  # pounds for pence
    assert prices.clean(days([100, 101, 150, 102, 103])).max() < 110                                                     # spike
    assert abs(prices.clean(days([100, 101, 1010, 1011])).iloc[-1] - 101.1) < .1                                         # forgotten split


def test_real_crash_survives():
    assert prices.clean(days([206, 51, 50, 53])).iloc[1] == 51


def test_old_price_is_missing_not_flat():
    grid = pd.date_range("2024-01-05", periods=6, freq="7D")
    line = prices.weekly_returns(days([10, 11, 12, 13, 14]), grid)
    assert line.iloc[0] == 0 and line.iloc[1:].isna().all()


def test_packing_round_trip():
    import base64
    weekly = pd.DataFrame({"A": [0.1, -0.5, 2.0], "B": [0.0, 0.01, -0.01]})
    packed = np.round(np.log1p(weekly) * build.SCALE).astype("<i2")
    data = dict(returns=base64.b64encode(packed.values.T.tobytes()).decode(), symbols=["A", "B"], weeks=3)
    np.testing.assert_allclose(build.unpack(data), weekly, atol=3e-4)


def test_predictions_are_scored_four_weeks_later(tmp_path):
    path, symbols = tmp_path / "log.csv", {s for mix in build.MIXES.values() for s in mix}
    weekly = pd.DataFrame(np.random.default_rng(2).normal(0, .02, (530, len(symbols))), columns=sorted(symbols))
    friday = pd.Timestamp("2027-01-01")
    build.record(weekly[:522], friday - pd.Timedelta(days=1), path)
    assert not path.exists()
    for week in range(6):
        build.record(weekly[week : 522 + week], friday + pd.Timedelta(days=7 * week), path)
    log = pd.read_csv(path)
    world = log[log.mix == "World fund"].actual
    expected = np.prod(1 + weekly["VWRP.L"].iloc[522:526]) - 1
    assert abs(world.iloc[0] - expected) < 1e-3 and world.notna().sum() == 2
