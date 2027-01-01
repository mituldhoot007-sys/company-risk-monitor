// "Is it worth investing in?" for the Companies page. Needs <section id="outlook"> and a call to Outlook.show(company).
globalThis.Outlook = (() => {
  const box = () => document.getElementById("outlook"), cache = {}, esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
  const get = url => cache[url] ??= fetch(url).then(r => r.ok ? r.json() : null).catch(() => null);
  const pct = (x, sign) => (x < 0 ? "−" : sign ? "+" : "") + (Math.abs(x) * 100).toFixed(Math.abs(x) < .1 ? 1 : 0) + "%";
  const date = (d, o = { day: "numeric", month: "long", year: "numeric" }) => new Date(d + "T12:00").toLocaleDateString("en-GB", o);
  const usd = x => "$" + Math.round(x).toLocaleString("en-GB"), n100 = x => Math.round(x * 100);
  const LABEL = { "1.03": "Filed for bankruptcy, or a part of it did", "4.02": "Said past accounts can’t be relied on", "3.01": "Was warned it could be delisted", "2.06": "Announced a big write-down", "2.05": "Announced job cuts or a restructuring", "5.01": "A new owner took control", "2.02": "Published financial results", "2.01": "Bought or sold a business", "5.02": "Changed a boss or director", "4.01": "Changed its auditor", "1.01": "Signed a major deal", "1.02": "Ended a major deal", "3.02": "Sold new shares privately", "2.03": "Took on new debt", "8.01": "Made an announcement", "7.01": "Made an announcement" };
  const filing = (cik, ref) => cik && ref ? `https://www.sec.gov/Archives/edgar/data/${+cik}/${ref.replace(/-/g, "")}/${ref}-index.htm` : null;
  const shift = (d, n) => { const x = new Date(d + "T12:00Z"); x.setUTCDate(x.getUTCDate() + n); return `${x.getUTCMonth() + 1}/${x.getUTCDate()}/${x.getUTCFullYear()}`; };
  const search = (name, d) => `https://www.google.com/search?tbm=nws&q=${encodeURIComponent(name + " stock")}&tbs=${encodeURIComponent(`cdr:1,cd_min:${shift(d, -1)},cd_max:${shift(d, 2)}`)}`;
  const link = (href, text) => `<a href="${esc(href)}" target="_blank" rel="noopener">${text}</a>`;
  // One sentence on whether a move was about the market, the industry or the company.
  function context(move, market, peer, kind) {
    const mk = `the US market ${Math.abs(market) < .001 ? "barely moved" : (market > 0 ? "rose " : "fell ") + pct(Math.abs(market))}`, ps = peer == null ? "" : ` and similar companies typically ${Math.abs(peer) < .001 ? "barely moved" : (peer > 0 ? "rose " : "fell ") + pct(Math.abs(peer))}`;
    return { market: `Mostly the whole market: ${mk}${ps}.`, industry: `Mostly its industry: ${mk}${ps}.`, own: `Mostly about the company: ${mk}${ps}.` }[kind];
  }
  const css = `.ol{display:grid;gap:clamp(28px,4vw,48px)}.ol h3{margin:0 0 10px}.ol .olbig{font:600 clamp(28px,4vw,42px)/1.1 "Space Grotesk",Inter,sans-serif;margin:10px 0 8px}.ol .f{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;margin:22px 0;padding:0}.ol .f div{border-top:3px solid var(--field,#00a862);padding-top:10px}.ol .f b{display:block;font:600 clamp(24px,3.4vw,36px)/1.1 "Space Grotesk",Inter,sans-serif}.ol .f span{font-size:14px;color:var(--soft)}
.ol .p{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:28px}.ol ul{margin:8px 0 0;padding-left:20px}.ol li{margin-bottom:5px}.ol .s{font-size:14px;color:var(--soft)}.ol svg{display:block;width:100%;height:260px;overflow:visible}.ol svg text{font:13px Inter,sans-serif;fill:var(--soft)}
.ol ol{list-style:none;padding:0;margin:0}.ol ol li{display:grid;grid-template-columns:92px minmax(0,1fr);gap:4px 18px;padding:14px 0;border-bottom:1px solid var(--line);margin:0}.ol .m{font:600 22px/1.2 "Space Grotesk",Inter,sans-serif}.ol .m small{display:block;font:14px Inter,sans-serif;color:var(--soft)}.ol .dn{color:var(--high,#dc3c3d)}.ol .up{color:var(--blue,#007a48)}.ol .lk{display:flex;flex-wrap:wrap;gap:4px 18px;margin-top:4px;font-size:15px}.ol .lk a{min-height:32px;display:inline-flex;align-items:center}
.ol .tabs{display:flex;gap:8px;margin:0 0 6px;flex-wrap:wrap}.ol .tabs button{min-height:44px;padding:0 16px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--ink);font:600 15px Inter,sans-serif;cursor:pointer}.ol .tabs button[aria-pressed=true]{background:var(--ink);color:var(--bg)}.ol .olw{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:clamp(28px,4vw,56px)}@media(max-width:860px){.ol .olw{grid-template-columns:minmax(0,1fr)}}@media(max-width:640px){.ol .p{grid-template-columns:minmax(0,1fr)}.ol .f{gap:12px}.ol ol li{grid-template-columns:78px minmax(0,1fr)}}`;

  function verdict(t, v, test, usual) {
    const r = v.rank, head = r >= .8 ? "Better odds than most shares" : r <= .2 ? "Worse odds than most shares" : "About average odds";
    return `<p class="olbig">${head}</p><p>It ranks ahead of ${n100(r)}% of the US shares we compare for the next 12 months. That's a lean in the odds, not a forecast you can bank on.</p>
    <div class="f"><div><b>${n100(v.beat)} in 100</b><span>chance of beating the US market over a year. A typical share has ${n100(usual.beat)}</span></div><div><b>${n100(v.lose)} in 100</b><span>chance of losing money over a year. A typical share has ${n100(usual.lose)}</span></div><div><b>${pct(v.lo)} to ${pct(v.hi, 1)}</b><span>range that catches about 8 in 10 outcomes</span></div></div>
    <div class="p"><div><h3>In its favour</h3><ul>${v.good.map(g => `<li>${esc(g)}</li>`).join("") || "<li>Nothing stands out</li>"}</ul></div><div><h3>Against it</h3><ul>${v.bad.map(g => `<li>${esc(g)}</li>`).join("") || "<li>Nothing stands out</li>"}</ul></div></div>
    <p class="s" style="margin-top:16px">These are the facts that moved its rank most, based on what came before good and bad years in the past. ${trust(test)} <a href="../news/#test">See the full test</a> or <a href="../scorecard/#${encodeURIComponent(t)}">how past predictions turned out</a>. This isn't financial advice, and it says nothing about whether the shares suit you.</p>`;
  }
  // How far the stated chances of beating the market were from what happened, across every test forecast.
  const hopeful = o => o.bins.reduce((a, b) => a + (b.said - b.happened) * b.n, 0) / o.bins.reduce((a, b) => a + b.n, 0);
  function trust(t) {
    const m = t.model, lo = m.fifths[0], hi = m.fifths[4];
    return `On years it hadn't seen, shares it ranked lowest lost money ${n100(lo.lost)} times in 100, against ${n100(hi.lost)} for those it ranked highest. ${Math.abs(m.gap) < .02 ? "But both groups earned about the same on average, so it's better at spotting risk than picking winners." : `The highest earned ${pct(m.gap)} a year ${m.gap > 0 ? "more" : "less"} on average.`} Its chances of beating the market ran about ${n100(hopeful(t.odds))} points too high.`;
  }
  function story(d) {
    return `<h3>Since it joined the stock market</h3><p>$1,000 put in on ${date(d.since)} would be worth <b>${usd(d.grew * 1000)}</b> by ${date(d.last)}, counting dividends. The same money in the US market would be <b>${usd(d.market * 1000)}</b>. At worst, holders sat through a fall of <b>${pct(Math.abs(d.worst))}</b>, from ${date(d.worstFrom, { month: "long", year: "numeric" })} to ${date(d.worstTo, { month: "long", year: "numeric" })}. It rose in ${d.up} of ${d.of} calendar years.</p>${d.since < "1990-01-10" ? '<p class="s">Our prices start in 1990, so it may have listed earlier.</p>' : ""}<svg id="olc" role="img" aria-label="Share price since listing" style="margin-top:18px"></svg><p class="s">Month-end share price, adjusted for share splits. Each step up the scale is the same percentage rise. Dots mark its biggest days.</p>`;
  }
  function chart(d) {
    const el = document.getElementById("olc"); if (!el || !el.clientWidth) return;
    const W = el.clientWidth, H = 260, l = 52, b = 24, y = d.line.map(v => Math.log10(v)), lo = Math.min(...y), hi = Math.max(...y, lo + .1), n = y.length, X = i => l + (W - l - 8) * i / Math.max(1, n - 1), Y = v => 10 + (H - b - 10) * (1 - (v - lo) / (hi - lo));
    const s = new Date(d.since + "T12:00"), at = k => (+k.slice(0, 4) - s.getFullYear()) * 12 + +k.slice(5, 7) - 1 - s.getMonth();
    let g = "", last = 99; const marks = []; for (let e = -4; e < 7; e++) for (const m of [1, 2, 5]) { const v = Math.log10(m) + e; if (v >= lo && v <= hi) marks.push([v, m * 10 ** e]); }
    const keep = marks.length > 6 ? marks.filter(m => Math.abs(m[0] - Math.round(m[0])) < 1e-6) : marks;
    for (const [v, x] of keep) g += `<line x1="${l}" x2="${W - 8}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--line)"/><text x="${l - 8}" y="${Y(v) + 4}" text-anchor="end">$${x < 1 ? +x.toPrecision(1) : x.toLocaleString("en-GB")}</text>`;
    const gap = Math.ceil(n / 12 / (W < 500 ? 4 : 8)) || 1; for (let i = 0; i < n; i++) { const t = new Date(s.getFullYear(), s.getMonth() + i, 1); if (t.getMonth() === 0 && t.getFullYear() % gap === 0 && X(i) < W - 30) g += `<text x="${X(i)}" y="${H - 4}" text-anchor="middle">${t.getFullYear()}</text>`; }
    g += `<path d="M${y.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("L")}" fill="none" stroke="var(--blue,#007a48)" stroke-width="2"/>`;
    for (const m of ever(d)) { const i = at(m[0]); if (y[i] != null) g += `<circle cx="${X(i)}" cy="${Y(y[i])}" r="5" fill="${m[1] < 0 ? "var(--high,#dc3c3d)" : "var(--blue,#007a48)"}" stroke="var(--bg)" stroke-width="2"><title>${date(m[0])}: ${pct(m[1], 1)}</title></circle>`; }
    el.innerHTML = g;
  }
  const ever = d => [...d.moves].sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 8);
  const year = d => { const x = new Date(d.last + "T12:00"); x.setFullYear(x.getFullYear() - 1); const k = x.toISOString().slice(0, 10); return d.moves.filter(m => m[0] > k); };
  function moves(rows, c, L, heads) {
    return `<ol>${rows.map(([d, mv, mk, peer, kind, item, ref]) => {
      const st = L.stories[c.t]?.[d], world = L.days[d], f = filing(c.cik, ref), near = (heads || []).filter(h => Math.abs(new Date(h[0]) - new Date(d)) < 2.5 * 864e5).slice(0, 2);
      return `<li><span class="m ${mv < 0 ? "dn" : "up"}">${pct(mv, 1)}<small>${date(d, { day: "numeric", month: "short", year: "numeric" })}</small></span><span>${st ? `<b>${esc(st[0])}.</b> ` : world ? `<b>${esc(world)}.</b> ` : item ? `<b>${LABEL[item]}.</b> ` : ""}${context(mv, mk, peer, kind)}${!st && !world && !item && d > "2004-08-23" ? " It filed no official announcement that day." : ""}
      <span class="lk">${near.map(h => link(h[3], esc(h[1]))).join("")}${st && st[1] ? link(st[1], "Read what happened") : ""}${f ? link(f, "Official announcement") : ""}${link(search(c.nm, d), "News from that day")}</span></span></li>`; }).join("")}</ol>`;
  }
  let now = 0;
  async function show(c) {
    const el = box(); if (!el || !c) return; const id = ++now, k = c.t.replace(/[^A-Z0-9]/g, "").slice(0, 2);
    const [book, L, heads, today] = await Promise.all([get(`outlook/${k}.json`), get("outlook/lessons.json"), get(`headlines/${k}.json`), get("today.json")]);
    if (id !== now) return; const d = book && book[c.t]; el.hidden = !d || !L; if (el.hidden) return;
    if (!document.getElementById("olcss")) { const s = document.createElement("style"); s.id = "olcss"; s.textContent = css; document.head.append(s); }
    const h = heads?.[c.t], t = today?.moves[c.t];
    const list = h ? `<h3 style="margin-top:28px">Latest headlines</h3><ul>${h.slice(0, 5).map(x => `<li>${link(x[3], esc(x[1]))} <span class="s">${esc(x[2])}, ${date(x[0], { day: "numeric", month: "short" })}</span></li>`).join("")}</ul>` : "";
    el.innerHTML = `<div class="ol"><div><h2>Is ${esc(c.nm)} worth investing in?</h2><p class="s" style="margin-top:8px">A separate question from the safety rating above. A solid company can still be a poor buy.${t ? ` On ${date(today.day)} the shares ${t[0] < 0 ? "fell" : "rose"} ${pct(Math.abs(t[0]))} to $${t[1].toLocaleString("en-GB")}, while the US market ${today.market < 0 ? "fell" : "rose"} ${pct(Math.abs(today.market))}.` : ""}</p>${d.view ? verdict(c.t, d.view, L.test, L.typical) : `<p class="olbig">We can't give odds</p><p>${d.noView === "new" ? "It hasn't been listed for a full year, so there's too little history." : "Its shares are too cheap or too rarely traded to compare fairly."}</p>`}</div>
    <div class="olw"><div>${story(d)}${list}</div><div><h3>Why the price moved</h3><div class="tabs"><button type="button" data-v="year">Past year</button><button type="button" data-v="ever">Biggest ever</button></div><div id="olm"></div></div></div></div>`;
    const pick = v => { document.getElementById("olm").innerHTML = (r => r.length ? moves(r, c, L, h) : "<p>No day moved it by 3% or more.</p>")(v === "ever" ? ever(d) : year(d)); el.querySelectorAll("[data-v]").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === v)); };
    el.querySelectorAll("[data-v]").forEach(b => b.onclick = () => pick(b.dataset.v)); pick("year"); chart(d); self.onresize = () => chart(d);
  }
  return { hopeful, show, context, pct, date, link, filing, search, LABEL, esc };
})();
