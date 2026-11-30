# Changelog

## 2026-11-29: CTA signal rule
- **New dot rule:** a fresh cross down to −4% or below, at least 20 sessions after the previous dot, and only once exposure has climbed back above +10%. The old rule fired on any close at or below −4%, 10 sessions apart. The new rule comes from measuring Carson's published chart (see carson-cta-replica).
- **History rebuilt from 2000 with `cta_rebuild.py`:** 81 → 76 signals.
  - Since 2023 it still matches 9 of Carson's 10 dots and no longer adds Oct 20, 2023.
  - Three older signals moved 1–2 days because Yahoo revised its historical data.

## 2026-11-28: refresh kit
- Cut the refresh from six scripts down to two browser scripts, plus `update.py` and `refresh.sh`.
- Added a daily digest: each gauge's current call, what changed since the prior close, and how close each signal is to firing.
