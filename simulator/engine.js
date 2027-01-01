// The same maths as model.py, for the browser. tests/test_simulator.py checks that the two agree.
// Arrays are flat: path * T + month.
const Engine = {
  LISA: { limit: 4000, bonus: .25, charge: .25 }, FEE: .003, BLOCK: 12,

  rng(seed) { // mulberry32: small, fast and repeatable, so a changed answer means a changed input
    return () => { seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  },

  draw(nHist, paths, T, seed) {
    const r = Engine.rng(seed), idx = new Int16Array(paths * T), bills = new Float32Array(paths * T), z = new Float64Array(paths);
    for (let p = 0, k = 0; p < paths; p++) {
      z[p] = Math.sqrt(-2 * Math.log(1 - r())) * Math.cos(2 * Math.PI * r());
      for (let t = 0, i = 0; t < T; t++, k++) {
        i = t === 0 || r() < 1 / Engine.BLOCK ? Math.floor(r() * nHist) : (i + 1) % nHist;
        idx[k] = i;
        if (r() < 1 / 6) bills[k] = -.5 * Math.log(1 - r());
      }
    }
    return { idx, z, bills };
  },

  // replay: {from, months} forces every future to begin with that real stretch of history.
  scenarios(m, d, paths, T, replay) {
    const n = paths * T, rates = new Float32Array(n), prices = new Float32Array(n), shares = new Float32Array(n);
    for (let p = 0, k = 0; p < paths; p++) {
      let rate = m.rate, infl = m.inflation, level = 1;
      const reward = m.reward + m.reward_se * d.z[p];
      for (let t = 0; t < T; t++, k++) {
        const i = replay && t < replay.months ? replay.from + t : d.idx[k];
        rates[k] = rate;
        shares[k] = Math.max(-.95, rate / 1200 + reward / 12 + m.e_shares[i] - Engine.FEE / 12);
        level *= (1 + infl / 100) ** (1 / 12);
        prices[k] = level;
        rate = Math.max(0, rate + m.rate_pull * (m.rate_anchor - rate) + m.e_rate[i]);
        infl = Math.max(-2, infl + m.inflation_pull * (m.inflation_anchor - infl) + m.e_inflation[i]);
      }
    }
    return { rates, prices, shares, paths, T };
  },

  household(h, s, bills) {
    const { paths, T } = s, out = new Float64Array(paths * T), short = new Uint8Array(paths), L = Engine.LISA;
    for (let p = 0, k = 0; p < paths; p++) {
      let free = h.savings, lisa = 0, room = 0, before = 1, step = 1;
      for (let t = 0; t < T; t++, k++) {
        if (t % 12 === 0) { step = before; room = L.limit; }
        const year = Math.floor(t / 12);
        const pay = t >= h.no_pay_from && t < h.no_pay_from + h.no_pay_months ? 0 : h.pay * step * (1 + h.pay_extra) ** year;
        free += pay - h.rent * step * (1 + h.rent_extra) ** year - (h.spend + bills[k] * h.surprises) * before;
        if (h.lisa) {
          const need = Math.min(Math.max(0, -free), lisa * (1 - L.charge));
          free += need; lisa -= need / (1 - L.charge);
          const move = Math.min(room, Math.max(0, free - h.surprises * before));
          free -= move; room -= move; lisa += move * (1 + L.bonus);
        }
        if (free < -1e-9) short[p] = 1;
        free = Math.max(0, free);
        const grow = 1 + h.invested * s.shares[k] + (1 - h.invested) * Math.max(0, s.rates[k] + h.margin) / 1200;
        free *= grow; lisa *= grow; before = s.prices[k];
        out[k] = free + lisa;
      }
    }
    return { out, short };
  },

  // Share of futures that have the goal (in today's money) at the end of month T.
  odds(run, s, goal, T) {
    let hit = 0;
    for (let p = 0; p < s.paths; p++) { const k = p * s.T + T - 1; if (run.out[k] >= goal * s.prices[k]) hit++; }
    return hit / s.paths;
  },
};
if (typeof module !== "undefined") module.exports = Engine;
