# Refresh steps

You need the current dataset files in `data/` (listed at the top of `scripts/update.py`). They are not in this repo.

From a machine that can reach the sources, `python3 scripts/pull.py pull.json` replaces steps 1 and 2.

1. In a browser tab on `https://fred.stlouisfed.org/series/WALCL`, run `scripts/A_fred_tickers.js`. It pulls the FRED liquidity series and the current S&P 500/400/600 member lists (from Wikipedia) and keeps them in `window.name`.
2. In the same tab, open `https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=1d&interval=1d` and run `scripts/B_yahoo.js`. It downloads about 1,500 stocks (2 years) and 15 indexes/ETFs (5 years), builds the daily breadth counts, and returns them as JSON. If it returns `{pending: true}`, run it again and it carries on where it left off.
3. Save that output to a file and run `bash scripts/refresh.sh <file>`. This extracts the pull, runs `update.py` against a copy of `data/`, writes the updated files to `out/data/` and a log line to `out/log.md`, and prints a summary. It refuses to continue if fewer than 1,400 stocks came back.
4. Publish the files in `out/data/` to the dashboard. Then copy them to `data/`, and `out/log.md` to `log.md`, as the starting point for the next refresh.
