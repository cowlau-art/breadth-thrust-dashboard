// A — run on https://fred.stlouisfed.org/series/WALCL (prefix with `await `).
// Pulls current S&P 500/400/600 members from Wikipedia and the FRED liquidity series; keeps both in window.name.
(async () => {
  const T = {fred: {}};
  for (const id of ['WALCL', 'WTREGEN', 'RRPONTSYD', 'BAMLH0A0HYM2', 'NFCI']) {
    const t = await fetch(`/graph/fredgraph.csv?id=${id}&cosd=2023-06-01`).then(r => r.text());
    T.fred[id] = t.trim().split('\n').slice(1).map(l => l.split(',')).filter(x => x[1] && x[1] !== '.').map(x => [x[0], +x[1]]);
  }
  const syms = {};
  for (const [k, p] of Object.entries({L: 'List_of_S%26P_500_companies', M: 'List_of_S%26P_400_companies', S: 'List_of_S%26P_600_companies'})) {
    const html = await fetch('https://en.wikipedia.org/api/rest_v1/page/html/' + p).then(r => r.text());
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const tb = doc.querySelector('table#constituents') || doc.querySelector('table.wikitable.sortable') || doc.querySelector('table.wikitable');
    const hdr = [...tb.querySelectorAll('tr th')].map(th => th.textContent.trim().toLowerCase());
    let col = hdr.findIndex(h => /symbol|ticker/.test(h)); if (col < 0) col = 0;
    const s = [];
    tb.querySelectorAll('tr').forEach(tr => { const td = tr.querySelectorAll('td'); if (td.length > col) { const x = td[col].textContent.trim().replace(/\./g, '-'); if (/^[A-Z0-9-]{1,8}$/.test(x)) s.push(x); } });
    syms[k] = [...new Set(s)];
  }
  T.L = syms.L; T.S = syms.M.concat(syms.S);
  window.name = JSON.stringify(T);
  return {L: syms.L.length, M: syms.M.length, S: syms.S.length, fredLast: Object.fromEntries(Object.entries(T.fred).map(([k, v]) => [k, v.length ? v[v.length - 1][0] : 'EMPTY']))};
})()
