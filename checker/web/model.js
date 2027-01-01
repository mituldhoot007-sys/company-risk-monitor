// The risk model for the browser. Same steps as checker/model.py; tests/test_checker.py checks they agree.
const Model = (() => {
  const HORIZON = 4, DECAY = 0.90, BLEND = 0.5, WARMUP = 26;
  const mean = a => a.reduce((s, x) => s + x, 0) / a.length;

  // How jumpy the mix was going into each week, plus one value for right now.
  function jumpiness(weekly) {
    const sq = weekly.map(x => x * x), average = mean(sq), out = [mean(sq.slice(0, WARMUP))];
    for (const v of sq) out.push(DECAY * out[out.length - 1] + (1 - DECAY) * v);
    return out.map(v => Math.sqrt(BLEND * v + (1 - BLEND) * average));
  }
  function fourWeek(weekly) {
    const g = [1];
    for (const r of weekly) g.push(g[g.length - 1] * (1 + r));
    return g.slice(HORIZON).map((v, i) => v / g[i] - 1);
  }
  // Every month of the past ten years, resized to how jumpy things are now.
  function scenarios(weekly) {
    const level = jumpiness(weekly), now = level[level.length - 1];
    if (!now) return fourWeek(weekly);
    return fourWeek(weekly).map((m, i) => Math.max(m * now / level[i], -1));
  }
  function quantile(values, q) {
    const s = [...values].sort((a, b) => a - b), at = (s.length - 1) * q, lo = Math.floor(at);
    return s[lo] + (s[Math.min(lo + 1, s.length - 1)] - s[lo]) * (at - lo);
  }
  function badMonth(months, chance = 0.05) {
    const cut = quantile(months, chance), worst = months.filter(m => m <= cut);
    return { loss: -cut, average: -mean(worst), cut };
  }
  function mix(columns, weights) {
    return columns[0].map((_, t) => columns.reduce((s, c, i) => s + c[t] * weights[i], 0));
  }
  // Each holding's part of the loss in the mix's worst months. The parts add up to the average bad-month loss.
  function blame(columns, weights, months, cut) {
    const own = columns.map(fourWeek), total = fourWeek(mix(columns, weights));
    const worst = months.map((m, t) => m <= cut ? t : -1).filter(t => t >= 0);
    const part = own.map((c, i) => -mean(worst.map(t => c[t] * weights[i] * (total[t] ? months[t] / total[t] : 1))));
    const sum = part.reduce((a, b) => a + b, 0);
    return part.map(p => sum ? p / sum : 0);
  }
  function correlation(a, b) {
    const ma = mean(a), mb = mean(b);
    let ab = 0, aa = 0, bb = 0;
    a.forEach((x, i) => { ab += (x - ma) * (b[i] - mb); aa += (x - ma) ** 2; bb += (b[i] - mb) ** 2; });
    return aa && bb ? ab / Math.sqrt(aa * bb) : 0;
  }
  // Share of the ups and downs that broad markets do not explain: least squares on the reference columns.
  function ownBets(line, references) {
    const y = fourWeek(line), xs = references.map(fourWeek), my = mean(y), mx = xs.map(mean), n = xs.length;
    const a = xs.map((x, i) => [...xs.map((z, j) => x.reduce((s, v, t) => s + (v - mx[i]) * (z[t] - mx[j]), 0)),
      x.reduce((s, v, t) => s + (v - mx[i]) * (y[t] - my), 0)]);
    for (let i = 0; i < n; i++) for (let k = 0; k < n; k++) if (k !== i) {
      const f = a[k][i] / a[i][i];
      for (let j = i; j <= n; j++) a[k][j] -= f * a[i][j];
    }
    const b = a.map((row, i) => row[n] / row[i]);
    let left = 0, all = 0;
    y.forEach((v, t) => {
      const fit = b.reduce((s, c, i) => s + c * (xs[i][t] - mx[i]), 0);
      left += (v - my - fit) ** 2; all += (v - my) ** 2;
    });
    return { share: all ? left / all : 0, slopes: b };
  }
  return { jumpiness, fourWeek, scenarios, quantile, badMonth, mix, blame, correlation, ownBets };
})();
if (typeof module !== "undefined") module.exports = Model;
