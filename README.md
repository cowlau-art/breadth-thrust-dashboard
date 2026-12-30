# Breadth thrust dashboard

The data pipeline behind a daily market-internals dashboard for the S&P 1500. It computes the classic breadth-thrust and stress signals from daily bars, keeps their track record since 1974, and nets the gauges into one bullish/bearish reading. [Open the dashboard](https://jameskaholau.com/projects/breadth-dashboard/live/), refreshed every Friday after the close.

## What it computes

| Group | Signals |
|---|---|
| Breadth thrusts | Zweig breadth thrust; Whaley ADT/UDT/SPT thrusts and ADT/UDT capitulations; Deemer breakaway momentum; Lowry 90% days |
| McClellan | Ratio-adjusted oscillator and Summation Index (RASI), +500 confirmations and failures; large-cap vs mid/small RASI |
| Warnings | Hindenburg Omen clusters; index at a 52-week high on narrow leadership; small/mid breadth breaking under a new high |
| Volatility | VIX/VIX3M backwardation (daily); weekly spike-and-unwind bottom signal; a backtest of the "exit on backwardation" rule |
| Druckenmiller lens | Second-derivative momentum, equal- vs cap-weight (RSP/SPY), Fed net liquidity (WALCL − TGA − RRP) and HY spreads (FRED) |
| Positioning | A replica of Carson's Global CTA Trend Model, calibrated to his published signal dates. See [carson-cta-replica](../../../carson-cta-replica). |

## How it runs

```
browser (signed-out public endpoints)            Python                                 dashboard
A_fred_tickers.js  FRED series,                 ─┐
                   index members (Wikipedia)     │
B_yahoo.js         ~1,500 stocks + 15 indexes   ─┴─> extract.py -> update.py -> dataset files -> page
                   -> daily breadth counts           (incremental: recomputes the last
                                                      stored session, appends new ones)
```

`pull.py` does the browser half in plain Python, for a machine that can reach the sources directly. The public dashboard's weekly refresh uses it.

- **Incremental.** `update.py` never changes daily breadth or CTA rows before the last stored session. Forward returns, statistics, VIX episodes, the weekly VIX signal and the liquidity table are recalculated on each run.
- **Repeatable.** The same starting files and the same pull give byte-identical output. Running a pull again on files it has already updated can move the last row by one rounding step.
- **Drift check.** `update.py --check` recomputes the last 30 stored sessions and reports how far they drift. The last run: breadth within rounding, RASI ±5, CTA exposure within 0.05 points on average.
- **Minimum download.** `refresh.sh` stops before writing any dataset files if fewer than 1,400 of the ~1,500 stocks download.
- **One-off rebuilds go in their own script.** `cta_rebuild.py` rebuilt the CTA signal history after the 2026-11-29 rule change. It also reports how closely it reproduces the stored exposure series. The CTA model itself is in `common.py`, which both scripts use.

The Python scripts use only the standard library. See [docs/REFRESH.md](docs/REFRESH.md) for the refresh steps.

## Track record (S&P 500 price return after each signal, 1974–2026)

The base rate for any day is +2.4% over 3 months (up 68% of the time) and +10.3% over 12 months (up 78%).

| Signal | Count | 3M avg | 12M avg | 12M % up |
|---|---|---|---|---|
| Zweig thrust | 40 | +3.9% | +16.7% | 90% |
| Deemer breakaway momentum | 42 | +3.9% | +14.9% | 93% |
| Whaley ADT thrust | 47 | +2.5% | +14.8% | 87% |
| Lowry 90% up after 90% down | 166 | +3.3% | +12.6% | 79% |
| Hindenburg Omen cluster (bearish) | 32 | −0.7% | +6.1% | 76% |
| Index high, narrow leadership (bearish) | 11 | −0.1% | +4.8% | 60% |
| Lowry 90% down day (bearish) | 211 | +3.0% | +11.6% | 78% |

**How to read it:**
- The thrust signals beat the base rate.
- The best bearish ones (Hindenburg clusters, narrow leadership) mainly flag weak returns ahead, not crashes.
- A single 90% down day has had no bearish edge at all.
- Exiting the market on VIX backwardation (2006–2026) cut the maximum drawdown from −57% to −43%, but returned 7.6% a year against 9.1% for buy-and-hold.

## Limitations

- **Survivorship bias:** breadth is built from today's index members, so before 2000 it rests on about 140–850 surviving stocks. Treat early history as indicative only.
- **Thresholds:** the classic thresholds were set on NYSE issues. On a universe of operating companies, readings swing wider and signals fire more often.
- **Returns:** price returns only, with no dividends or costs.
- **Data:** none is included here. Prices come from Yahoo Finance and FRED at refresh time, and Yahoo's terms don't allow redistribution.
