# Changelog

## 2026-12-30: finished sessions only
- `scripts/pull.py` leaves out today's session until 4:30 pm in New York. A run during market hours used to save the price of the moment as the close.

## 2026-12-29: no browser needed
- `scripts/pull.py` downloads the members, prices and FRED series and counts the breadth in plain Python. Its output has the same shape as the browser scripts' output.

## 2026-12-29: Lowry gauge
- The Lowry gauge now turns bullish once a 90% up day, or two 80% up days in a row, answers a 90% down day. The dashboard page already did this; the digest didn't.

## 2026-12-28: code cleanup
- Split the scripts into named functions and moved the CTA model, which was copied in two places, to `common.py`. Dataset output is unchanged.
- `refresh.sh` now accepts relative paths. Its log stamps times as PST (UTC−8); it used to say PT all year.

## 2026-11-29: CTA signal rule
- **New dot rule:** a fresh cross down to −4% or below, at least 20 sessions after the previous dot, and only once exposure has climbed back above +10%. The old rule fired on any close at or below −4%, 10 sessions apart. The new rule comes from measuring Carson's published chart (see carson-cta-replica).
- **History rebuilt from 2000 with `cta_rebuild.py`:** 81 → 76 signals.
  - Since 2023 it still matches 9 of Carson's 10 dots and no longer adds Oct 20, 2023. One of the 9, Jan 3, 2023, is the first day of his chart and is paired by hand, not by a model dot.
  - Three older signals moved 1–2 days because Yahoo revised its historical data.

## 2026-11-28: refresh kit
- Cut the refresh from six scripts down to two browser scripts, plus `update.py` and `refresh.sh`.
- Added a daily digest: each gauge's current call, what changed since the prior close, and how close each signal is to firing.
