// Script B. Run on https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=1d&interval=1d in the same tab as
// script A (prefix with `await `). Downloads ~1,500 stocks (2 years) and 15 indexes/ETFs (5 years), builds the daily
// breadth counts and returns them as JSON (~200 KB). Save that to a file and pass its path to refresh.sh.
// If it returns {pending: true}, run it again: it goes on waiting instead of restarting.
(async () => {
  const INDEXES = {
    spx: '^GSPC', ndx: '^NDX', sox: '^SOX', xlk: 'XLK', smh: 'SMH', rsp: 'RSP', spy: 'SPY', vix: '^VIX', v3: '^VIX3M',
    v9: '^VIX9D', mid: '^SP400', rut: '^RUT', efa: 'EFA', eem: 'EEM', acwi: 'ACWI',
  };
  const CTA_MARKETS = ['spx', 'mid', 'ndx', 'rut', 'efa', 'eem', 'acwi'];
  const SESSIONS = 400;          // sessions of breadth to return
  const YEAR = 252;              // sessions in the new-high/new-low window
  const WORKERS = 12;            // parallel downloads
  const MAX_WAIT_MS = 150000;    // per run, before returning {pending: true}
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

  // ---- download
  async function fetchBars(symbol, range) {
    const url = `/v8/finance/chart/${encodeURIComponent(symbol)}?range=${range}&interval=1d&includePrePost=false`;
    for (let attempt = 1; attempt <= 3; attempt++) {
      try {
        const response = await fetch(url);
        if (response.status === 404) return null;
        if (!response.ok) throw new Error(response.status);
        const chart = (await response.json()).chart;
        const result = chart && chart.result && chart.result[0];
        if (!result || !result.timestamp) return null;
        const quote = result.indicators.quote[0];
        const offset = result.meta.gmtoffset || 0;
        const dates = result.timestamp.map(t => new Date((t + offset) * 1000).toISOString().slice(0, 10));
        const closes = quote.close.slice();
        const last = closes.length - 1;
        if (last >= 0 && closes[last] == null && result.meta.regularMarketPrice) {
          closes[last] = result.meta.regularMarketPrice;
        }
        return {dates, closes, volumes: quote.volume.slice(), rowOf: new Map(dates.map((d, i) => [d, i]))};
      } catch {
        await sleep(600 * attempt);   // blocked or dropped: wait, then retry
      }
    }
    return null;   // the caller lists the symbol as failed
  }

  function startDownload(tickers) {
    const jobs = [
      ...tickers.L.map(symbol => ({symbol, large: true})),
      ...tickers.S.map(symbol => ({symbol, large: false})),
      ...Object.entries(INDEXES).map(([index, symbol]) => ({symbol, index})),
    ];
    const pull = {tickers, stocks: {}, indexes: {}, failed: [], done: 0, total: jobs.length, finished: false};
    let next = 0;
    async function worker() {
      while (next < jobs.length) {
        const {symbol, large, index} = jobs[next++];
        const bars = await fetchBars(symbol, index ? '5y' : '2y');
        if (!bars) pull.failed.push(symbol);
        else if (index) pull.indexes[index] = bars;
        else pull.stocks[symbol] = {...bars, large};
        pull.done++;
      }
    }
    pull.promise = Promise.all(Array.from({length: WORKERS}, worker)).then(() => { pull.finished = true; });
    return pull;
  }

  if (!window.__pull) {
    const tickers = JSON.parse(window.name || '{}');
    if (!tickers.L) return 'ERROR: no tickers in window.name. Run script A in this tab first.';
    if (!tickers.fred) return 'ERROR: no FRED data in window.name. Run script A in this tab first.';
    window.__pull = startDownload(tickers);
  }
  const pull = window.__pull;
  if (!pull.finished) await Promise.race([pull.promise, sleep(MAX_WAIT_MS)]);
  if (!pull.finished) return {pending: true, done: pull.done, total: pull.total};

  // ---- daily breadth counts
  /** Is the close above its `length`-day average? null if any close in the window is missing. */
  function aboveAverage(closes, i, length) {
    if (i < length - 1) return null;
    let sum = 0;
    for (let k = i - length + 1; k <= i; k++) {
      if (closes[k] == null) return null;
      sum += closes[k];
    }
    return closes[i] > sum / length;
  }

  /** Counts for one session. a/d = advances/declines, uv/dv = up/down dollar volume ($M), nh/nl = new 52-week
   *  highs/lows, a50/n50 = above the 50-day average / stocks that have one, L/S = large caps / mid and small caps. */
  function countSession(date, stocks) {
    const row = {dt: date, n: 0, a: 0, d: 0, uv: 0, dv: 0, nh: 0, nl: 0, a50: 0, n50: 0, a200: 0, n200: 0,
                 aL: 0, dL: 0, aS: 0, dS: 0};
    for (const {closes, volumes, rowOf, large} of stocks) {
      const i = rowOf.get(date);
      if (i == null || i < 1) continue;
      const close = closes[i], previous = closes[i - 1];
      if (close == null || previous == null) continue;
      row.n++;
      const dollarVolume = close * (volumes[i] || 0) / 1e6;
      if (close > previous) {
        row.a++;
        row.uv += dollarVolume;
        row[large ? 'aL' : 'aS']++;
      } else if (close < previous) {
        row.d++;
        row.dv += dollarVolume;
        row[large ? 'dL' : 'dS']++;
      }
      if (i >= YEAR) {
        const pastYear = closes.slice(i - YEAR, i).filter(c => c != null);
        if (close > Math.max(...pastYear)) row.nh++;
        if (close < Math.min(...pastYear)) row.nl++;
      }
      for (const length of [50, 200]) {
        const above = aboveAverage(closes, i, length);
        if (above === null) continue;
        row['n' + length]++;
        if (above) row['a' + length]++;
      }
    }
    row.uv = Math.round(row.uv);
    row.dv = Math.round(row.dv);
    return row;
  }

  /** An index's closes on the given dates, null where it has none. */
  function closesOn(dates, bars, digits) {
    return dates.map(date => {
      const close = bars.closes[bars.rowOf.get(date)];
      return close == null ? null : +close.toFixed(digits);
    });
  }

  const allDates = pull.indexes.spx.dates;   // the S&P 500's sessions are the calendar
  const recentDates = allDates.slice(-SESSIONS);
  const stocks = Object.values(pull.stocks);
  const cols = ['dt', 'n', 'a', 'd', 'uv', 'dv', 'nh', 'nl', 'a50', 'n50', 'a200', 'n200', 'aL', 'dL', 'aS', 'dS'];
  const rows = recentDates.map(date => {
    const counts = countSession(date, stocks);
    return cols.map(column => counts[column]);
  });
  const idx = {};
  for (const [name, bars] of Object.entries(pull.indexes)) idx[name] = closesOn(recentDates, bars, 4);
  const cta = {};
  for (const name of CTA_MARKETS) {
    if (pull.indexes[name]) cta[name] = closesOn(allDates, pull.indexes[name], 3);
  }
  // Also left on the page, for a refresh job that collects it in a second step.
  return window.__OUT = JSON.stringify({
    made: new Date().toISOString(), stocks: stocks.length, failed: pull.failed,
    cols, rows, idx, ctaDates: allDates, cta,
    fred: pull.tickers.fred, members: {L: pull.tickers.L.length, S: pull.tickers.S.length},
  });
})()
