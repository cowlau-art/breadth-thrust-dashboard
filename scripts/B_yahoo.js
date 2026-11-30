// B — run on https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=1d&interval=1d in the SAME tab as A (prefix with `await `).
// Downloads ~1,500 stocks (2y) + 15 indexes/ETFs (5y), waits for them (2-4 min), builds the breadth counts and stores the
// output. The result is too big to display, so the tool saves it to a file and names the path: pass that path to refresh.sh.
// If it returns {pending: true}, run it again: it resumes waiting instead of restarting.
(async () => {
  if (!(window.__J && window.__J.T)) {
    const T = JSON.parse(window.name || '{}'); if (!T.L) return 'ERROR: no tickers in window.name. Run script A in this tab first.';
    if (!T.fred) return 'ERROR: no FRED data in window.name. Run script A in this tab first.';
    const IDX = {spx: '^GSPC', ndx: '^NDX', sox: '^SOX', xlk: 'XLK', smh: 'SMH', rsp: 'RSP', spy: 'SPY', vix: '^VIX', v3: '^VIX3M', v9: '^VIX9D',
                 mid: '^SP400', rut: '^RUT', efa: 'EFA', eem: 'EEM', acwi: 'ACWI'};
    const J = window.__J = {T, IDX, bars: {}, idx: {}, fail: [], done: 0, total: T.L.length + T.S.length + Object.keys(IDX).length, started: Date.now()};
    const get = async (sym, range) => {
      for (let a = 0; a < 3; a++) {
        try { const r = await fetch(`/v8/finance/chart/${encodeURIComponent(sym)}?range=${range}&interval=1d&includePrePost=false`);
          if (r.status === 404) return null; if (!r.ok) throw new Error(r.status);
          const j = await r.json(); const res = j.chart && j.chart.result && j.chart.result[0]; if (!res || !res.timestamp) return null;
          const q = res.indicators.quote[0]; const off = res.meta.gmtoffset || 0;
          const dt = res.timestamp.map(t => new Date((t + off) * 1000).toISOString().slice(0, 10));
          const c = q.close.slice(), v = q.volume.slice();
          if (c.length && c[c.length - 1] == null && res.meta.regularMarketPrice) c[c.length - 1] = res.meta.regularMarketPrice;
          return {dt, c, v};
        } catch (e) { await new Promise(r => setTimeout(r, 600 * (a + 1))); }
      }
      return 'fail';
    };
    const jobs = [...T.L.map(s => ['L', s]), ...T.S.map(s => ['S', s]), ...Object.entries(IDX).map(([k, s]) => ['I', s, k])];
    let next = 0;
    const worker = async () => { while (next < jobs.length) { const [g, s, k] = jobs[next++];
        const d = await get(s, g === 'I' ? '5y' : '2y');
        if (d === 'fail' || d === null) J.fail.push(s); else if (g === 'I') J.idx[k] = d; else J.bars[s] = Object.assign(d, {g});
        J.done++; } };
    J.promise = Promise.all(Array.from({length: 12}, worker)).then(() => { J.finished = Date.now(); });
  }
  const J = window.__J;
  if (!J.finished) await Promise.race([J.promise, new Promise(r => setTimeout(r, 150000))]);
  if (!J.finished) return {pending: true, done: J.done, total: J.total};

  const K = 400; const M = J.idx.spx.dt; const n0 = Math.max(0, M.length - K);
  const cols = ['dt','n','a','d','uv','dv','nh','nl','a50','n50','a200','n200','aL','dL','aS','dS'];
  const rows = [];
  const tick = Object.values(J.bars).map(b => { const pos = new Map(); b.dt.forEach((d, i) => pos.set(d, i)); return Object.assign(b, {pos}); });
  for (let m = n0; m < M.length; m++) {
    const dt = M[m]; const o = {dt, n: 0, a: 0, d: 0, uv: 0, dv: 0, nh: 0, nl: 0, a50: 0, n50: 0, a200: 0, n200: 0, aL: 0, dL: 0, aS: 0, dS: 0};
    for (const b of tick) {
      const i = b.pos.get(dt); if (i == null || i < 1) continue; const c = b.c[i], p = b.c[i - 1]; if (c == null || p == null) continue;
      o.n++; const dv = c * (b.v[i] || 0) / 1e6;
      if (c > p) { o.a++; o.uv += dv; if (b.g === 'L') o.aL++; else o.aS++; } else if (c < p) { o.d++; o.dv += dv; if (b.g === 'L') o.dL++; else o.dS++; }
      if (i >= 252) { let hi = -Infinity, lo = Infinity; for (let k = i - 252; k < i; k++) { const x = b.c[k]; if (x == null) continue; if (x > hi) hi = x; if (x < lo) lo = x; } if (c > hi) o.nh++; if (c < lo) o.nl++; }
      if (i >= 49) { let s = 0, q = 0; for (let k = i - 49; k <= i; k++) if (b.c[k] != null) { s += b.c[k]; q++; } if (q === 50) { o.n50++; if (c > s / 50) o.a50++; } }
      if (i >= 199) { let s = 0, q = 0; for (let k = i - 199; k <= i; k++) if (b.c[k] != null) { s += b.c[k]; q++; } if (q === 200) { o.n200++; if (c > s / 200) o.a200++; } }
    }
    o.uv = Math.round(o.uv); o.dv = Math.round(o.dv); rows.push(cols.map(k => o[k]));
  }
  const idx = {}; for (const [k, d] of Object.entries(J.idx)) { const pos = new Map(); d.dt.forEach((x, i) => pos.set(x, i));
    idx[k] = M.slice(n0).map(x => { const i = pos.get(x); const v = i == null ? null : d.c[i]; return v == null ? null : +v.toFixed(4); }); }
  const cta = {}; ['spx','mid','ndx','rut','efa','eem','acwi'].forEach(k => { const d = J.idx[k]; if (!d) return; const pos = new Map(); d.dt.forEach((x, i) => pos.set(x, i));
    cta[k] = M.map(x => { const i = pos.get(x); const v = i == null ? null : d.c[i]; return v == null ? null : +v.toFixed(3); }); });
  window.__OUT = JSON.stringify({made: new Date().toISOString(), stocks: tick.length, failed: J.fail, cols, rows, idx, ctaDates: M, cta, fred: J.T.fred, members: {L: J.T.L.length, S: J.T.S.length}});
  return window.__OUT;   // ~200 KB of JSON: save it to a file and pass that path to refresh.sh
})()
