// Script A. Run on https://fred.stlouisfed.org/series/WALCL (prefix with `await `).
// Pulls the current S&P 500/400/600 members from Wikipedia and the FRED liquidity series; keeps both in window.name.
(async () => {
  const FRED_SERIES = ['WALCL', 'WTREGEN', 'RRPONTSYD', 'BAMLH0A0HYM2', 'NFCI'];
  const MEMBER_PAGES = {
    L: 'List_of_S%26P_500_companies',
    M: 'List_of_S%26P_400_companies',
    S: 'List_of_S%26P_600_companies',
  };
  const fetchText = url => fetch(url).then(r => r.text());

  async function fredSeries(id) {
    const csv = await fetchText(`/graph/fredgraph.csv?id=${id}&cosd=2023-06-01`);
    return csv.trim().split('\n').slice(1)
      .map(line => line.split(','))
      .filter(([, value]) => value && value !== '.')
      .map(([date, value]) => [date, +value]);
  }

  async function indexMembers(page) {
    const html = await fetchText('https://en.wikipedia.org/api/rest_v1/page/html/' + page);
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const table = doc.querySelector('table#constituents')
      || doc.querySelector('table.wikitable.sortable')
      || doc.querySelector('table.wikitable');
    const headers = [...table.querySelectorAll('tr th')].map(th => th.textContent.trim().toLowerCase());
    const column = Math.max(0, headers.findIndex(h => /symbol|ticker/.test(h)));
    const symbols = [...table.querySelectorAll('tr')]
      .map(tr => tr.querySelectorAll('td'))
      .filter(cells => cells.length > column)
      .map(cells => cells[column].textContent.trim().replace(/\./g, '-'))   // Yahoo writes BRK.B as BRK-B
      .filter(symbol => /^[A-Z0-9-]{1,8}$/.test(symbol));
    return [...new Set(symbols)];
  }

  const fred = {};
  for (const id of FRED_SERIES) fred[id] = await fredSeries(id);
  const members = {};
  for (const [size, page] of Object.entries(MEMBER_PAGES)) members[size] = await indexMembers(page);

  // script B reads this: L = large caps, S = mid and small caps
  window.name = JSON.stringify({fred, L: members.L, S: members.M.concat(members.S)});
  const lastDate = series => (series.length ? series[series.length - 1][0] : 'EMPTY');
  return {
    L: members.L.length,
    M: members.M.length,
    S: members.S.length,
    fredLast: Object.fromEntries(Object.entries(fred).map(([id, series]) => [id, lastDate(series)])),
  };
})()
