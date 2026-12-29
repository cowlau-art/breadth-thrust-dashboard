"""Shared by update.py and cta_rebuild.py: the CTA trend model, its dot rule and forward returns."""
import math
import statistics as st

CTA_WEIGHTS = {'spx': 44, 'mid': 2.5, 'ndx': 25, 'rut': 2.5, 'efa': 19, 'eem': 7}
CTA_HORIZONS = [10, 20, 60, 120, 250]   # sessions
VOL_SESSIONS = 60
SATURATION = 3                          # volatility units that count as fully long or short

# Dot rule: exposure crosses down to DOT_LEVEL or below, after climbing above REARM_LEVEL since the last dot,
# and at least DOT_GAP sessions after it. Set 2026-11-29 from Carson's chart: his marked entries came 29+ sessions
# apart after recoveries to >= +21%; unmarked re-entries came within 15 sessions after recoveries of <= +6%.
DOT_LEVEL = -4
REARM_LEVEL = 10
DOT_GAP = 20


def trend_signal(closes, t):
    """One market's trend signal at index t, from -1 to +1. None if there is not enough history."""
    if t < 251 or closes[t] is None:
        return None
    returns = [closes[k] / closes[k - 1] - 1 for k in range(t - VOL_SESSIONS + 1, t + 1)
               if closes[k] is not None and closes[k - 1] is not None]
    if len(returns) < 40:
        return None
    vol = st.pstdev(returns)
    if not vol:
        return None
    scores = []
    for horizon in CTA_HORIZONS:
        if closes[t - horizon] is None:
            return None
        z = (closes[t] / closes[t - horizon] - 1) / (vol * math.sqrt(horizon))
        scores.append(max(-SATURATION, min(SATURATION, z)) / SATURATION)
    return sum(scores) / len(scores)


def cta_exposure(closes_by_market, t):
    """Weighted exposure in percent at index t, and each market's own signal. Markets without data are left out."""
    total = weight_sum = 0
    signals = {}
    for market, weight in CTA_WEIGHTS.items():
        if market not in closes_by_market:
            continue
        signal = trend_signal(closes_by_market[market], t)
        if signal is None:
            continue
        signals[market] = signal
        total += weight * signal
        weight_sum += weight
    return (100 * total / weight_sum if weight_sum else None), signals


def forward_return(prices, i, sessions):
    """Percent price change over the next `sessions` sessions, or None if they have not all happened yet."""
    if i + sessions < len(prices) and prices[i] and prices[i + sessions]:
        return round((prices[i + sessions] / prices[i] - 1) * 100, 1)
    return None


def regime(spx, i):
    """Is the S&P 500 above its 200-day average at index i?"""
    above = i is not None and i >= 200 and spx[i] > st.mean(spx[i - 199:i + 1])
    return 'Uptrend' if above else 'Downtrend'
