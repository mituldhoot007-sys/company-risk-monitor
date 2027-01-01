import json, pathlib, subprocess
import numpy as np, pytest
from simulator import backtest, model, sources
from simulator.model import BASE, draw, fit, household, scenarios, span

ENGINE = pathlib.Path(model.__file__).parent / "engine.js"


def fake(end=(2020, 12)):
    """Made-up history with known shape, so tests need no internet."""
    rng, ms = np.random.default_rng(1), span((1980, 1), end)
    walk = lambda a, s: dict(zip(ms, a + np.cumsum(rng.normal(0, s, len(ms)))))
    return dict(yoy=walk(4, .1), short=walk(9, .05), gilt=walk(10, .05),
                price=dict(zip(ms, 100 * np.exp(np.cumsum(rng.normal(.005, .04, len(ms)))))))


@pytest.fixture(scope="module")
def setup():
    p = fit(fake(), (2020, 12))
    return p, draw(np.random.default_rng(0), len(p["months"]), 300, 120)


def flat(T=24, rate=0., level=1., share=0., paths=1):
    return np.full((paths, T), rate), np.full((paths, T), level), np.full((paths, T), share)


def test_never_uses_the_future():
    d = fake()
    before = fit(d, (2005, 6), cpi_end=(2005, 5))
    for s in d.values():
        for k in s:
            if k > (2005, 6):
                s[k] = 999.
    d["yoy"][2005, 6] = 999.                       # not published until July
    after = fit(d, (2005, 6), cpi_end=(2005, 5))
    for k in before:
        assert np.all(before[k] == after[k]), k


def test_stale_data_is_refused():
    with pytest.raises(ValueError):
        fit(fake((2020, 1)), (2020, 12))


def test_browser_matches_python(setup):
    p, (idx, z, bills) = setup
    h = dict(BASE, savings=3000, pay=1900, rent=800, spend=850, surprises=600, invested=.6, pay_extra=.01,
             rent_extra=.02, lisa=True, no_pay_from=12, no_pay_months=3)
    scen = scenarios(p, idx, z)
    out, short = household(h, scen, bills)
    m = {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in p.items()}
    job = json.dumps(dict(m=m, h=h, idx=idx.ravel().tolist(), z=z.tolist(), bills=bills.ravel().tolist()))
    js = f"""const E=require({json.dumps(str(ENGINE))}),j=JSON.parse(require('fs').readFileSync(0));
      const s=E.scenarios(j.m,j,300,120),r=E.household(j.h,s,j.bills);
      console.log(JSON.stringify([[...r.out],[...r.short],E.odds(r,s,20000,120)]))"""
    got = json.loads(subprocess.run(["node", "-e", js], input=job, capture_output=True, text=True, check=True).stdout)
    assert np.allclose(got[0], out.ravel(), rtol=1e-4, atol=.05)
    assert got[1] == short.astype(int).tolist() and 0 < short.sum() < 300
    assert got[2] == pytest.approx(np.mean(out[:, -1] >= 20000 * scen[1][:, -1]), abs=.004)


def test_browser_random_numbers():
    js = f"""const E=require({json.dumps(str(ENGINE))}),d=E.draw(400,2000,60,1);let a=0,n=0,z=0,zz=0;
      for(const x of d.bills)a+=x;for(let p=0;p<2000;p++){{z+=d.z[p];zz+=d.z[p]**2;
      for(let t=1;t<60;t++)if(d.idx[p*60+t]!==(d.idx[p*60+t-1]+1)%400)n++}}
      console.log(JSON.stringify([a/2000/5,n/2000/59,z/2000,zz/2000,Math.max(...d.idx),Math.min(...d.idx)]))"""
    a = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert a[0] == pytest.approx(1, abs=.06) and a[1] == pytest.approx(1 / 12, abs=.005)
    assert abs(a[2]) < .08 and a[3] == pytest.approx(1, abs=.12) and a[4:] == [399, 0]


def test_plain_saving_adds_up():
    out, short = household(dict(BASE, savings=100, pay=1000, rent=500, spend=400), flat(), np.zeros((1, 24)))
    assert out[0, -1] == pytest.approx(100 + 24 * 100) and not short[0]


def test_interest_compounds():
    out, _ = household(dict(BASE, savings=1000, margin=-1), flat(12, rate=7), np.zeros((1, 12)))
    assert out[0, -1] == pytest.approx(1000 * 1.005 ** 12)


def test_running_out_is_flagged():
    out, short = household(dict(BASE, savings=100, spend=60), flat(3), np.zeros((1, 3)))
    assert short[0] and out[0].tolist() == [40, 0, 0]


def test_lifetime_isa_bonus_and_limit():
    h = dict(BASE, savings=10000, lisa=True)
    out, _ = household(h, flat(24), np.zeros((1, 24)))
    assert out[0, 0] == 11000 and out[0, 11] == 11000 and out[0, 12] == 12000


def test_lifetime_isa_early_withdrawal_costs():
    out, short = household(dict(BASE, savings=4000, lisa=True, spend=75), flat(2), np.zeros((1, 2)))
    assert out[0, 1] == pytest.approx((4000 - 75) * 1.25 - 100) and not short[0]


def test_crps_of_certain_forecast_is_the_miss():
    assert backtest.crps(np.full(50, 10.), 13.) == pytest.approx(3)
    x = np.random.default_rng(0).normal(0, 1, 20000)
    assert backtest.crps(x, 0.) == pytest.approx(.2337, abs=.01)


def test_parsers():
    assert sources.parse_fred("d,v\n2026-01-02,3.9\n2026-01-05,.\n2026-01-06,4.0\n") == ({(2026, 1): 4.0}, "2026-01-06")
    assert sources.parse_ons('{"months":[{"year":"2026","month":"November","value":"3.6"}]}') == {(2026, 11): 3.6}
    assert sources.prev((2026, 1)) == (2025, 12) and sources.prev((2025, 12), -1) == (2026, 1)
