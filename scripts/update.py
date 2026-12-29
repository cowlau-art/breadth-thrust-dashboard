#!/usr/bin/env python3
"""Breadth dashboard refresh: merge a fresh Yahoo/FRED pull into the stored datasets.

usage: python3 update.py DATA_DIR PULL_JSON OUT_DIR [--check]

PULL_JSON is the output of B_yahoo.js (breadth counts, index closes and the FRED series) after extract.py.
DATA_DIR holds the current dataset files: daily_full.csv, signals_full.json, sigstats_full.json, cta_daily.json,
cta_dots.json, cta_stats.json, cta_now.json, liq.json, vixeps.json, vixrule.json.

Writes updated copies to OUT_DIR, plus digest.json and report.json. Daily breadth and CTA rows before the last stored
session are never changed. The last stored session is recomputed (it may have been stored mid-day) and new sessions
are appended. Forward returns, statistics, VIX episodes, the weekly VIX signal and the liquidity table are recalculated.
--check recomputes the last 30 stored sessions and reports how closely they match.
"""
import csv
import datetime as dt
import json
import os
import re
import statistics as st
import sys

from common import DOT_GAP, DOT_LEVEL, REARM_LEVEL, cta_exposure, forward_return, regime

MIN_STOCKS = 1400
CHECK_SESSIONS = 30

# signal thresholds
ZBT_LOW, ZBT_HIGH = 0.40, 0.615           # Zweig: 10-day EMA of advances / (advances + declines)
ADT_THRUST, ADT_CAPITULATION = 0.7366, 0.1905
UDT_THRUST, UDT_CAPITULATION = 0.7788, 0.1641
SPT_THRUST = 0.1005
DEEMER = 1.97
PPO_OVERSOLD = -2.5
VIX_SPIKE, VIX_UNWOUND = 1.13, 1.0        # weekly VIX/VIX3M

SIGNAL_START = 260                        # first row with a full year of history behind it
SIGNAL_GAP = 30                           # sessions before the same signal can fire again
OWN_PRICE = {'XLK-OS': 'xlk', 'SMH-OS': 'smh'}   # signals that also track their own ETF's returns
ALWAYS_DECIMAL = ('spx', 'ndx', 'sox', 'xlk', 'smh', 'vix', 'v3', 'v9')   # columns stored as 100.0, not 100


# ---------------------------------------------------------------- files
def load(folder, name):
    with open(os.path.join(folder, name)) as f:
        return json.load(f)


def save(folder, name, obj, **options):
    with open(os.path.join(folder, name), 'w') as f:
        json.dump(obj, f, ensure_ascii=False, **options)


def load_daily(folder):
    with open(os.path.join(folder, 'daily_full.csv')) as f:
        reader = csv.reader(f)
        columns = next(reader)
        rows = [{c: v if c == 'dt' else (None if v == '' else float(v)) for c, v in zip(columns, line)}
                for line in reader]
    return columns, rows


def csv_cell(column, value):
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer() and column not in ALWAYS_DECIMAL:
        return str(int(value))
    return str(value)


def save_daily(folder, columns, rows):
    with open(os.path.join(folder, 'daily_full.csv'), 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows([csv_cell(c, r.get(c)) for c in columns] for r in rows)


# ---------------------------------------------------------------- daily breadth
def rounded(value, digits):
    return None if value is None else round(value, digits)


def share(part, other, empty=None):
    """part / (part + other), or `empty` when both are zero."""
    return part / (part + other) if part + other else empty


def percent(part, whole):
    return 100.0 * part / whole if whole else None


def ema(values, alpha, seed=0.0):
    out, level = [], seed
    for x in values:
        if x is None:
            out.append(None)
            continue
        level = level + alpha * (x - level)
        out.append(level)
    return out


def mcclellan(pulled, advances, declines):
    """Ratio-adjusted McClellan oscillator: 10% EMA minus 5% EMA of net advances per 1,000 issues."""
    net = [1000.0 * (r[advances] - r[declines]) / (r[advances] + r[declines]) if r[advances] + r[declines] else 0.0
           for r in pulled]
    return [fast - slow for fast, slow in zip(ema(net, 0.10), ema(net, 0.05))]


def ppo(closes):
    """Percentage price oscillator (21, 34), with both EMAs seeded at the first close."""
    first = next((v for v in closes if v is not None), None)
    fast, slow = ema(closes, 2/22, first), ema(closes, 2/35, first)
    return [None if a is None or not b else (a - b) / b * 100 for a, b in zip(fast, slow)]


def pulled_sessions(pull):
    """The pull's sessions (last 400) as dicts, with index closes under _spx, _vix and so on, plus oscillators."""
    pulled = [dict(zip(pull['cols'], row)) for row in pull['rows']]
    for i, r in enumerate(pulled):
        for name, closes in pull['idx'].items():
            r['_' + name] = closes[i]
    derived = {'ramo': mcclellan(pulled, 'a', 'd'), 'oscL': mcclellan(pulled, 'aL', 'dL'),
               'oscS': mcclellan(pulled, 'aS', 'dS'),
               'pxlk': ppo([r['_xlk'] for r in pulled]), 'psmh': ppo([r['_smh'] for r in pulled])}
    for name, values in derived.items():
        for r, value in zip(pulled, values):
            r[name] = value
    return pulled


def as_int(value):
    return None if value is None else int(round(value, 0))


def daily_row(pulled, j, zbt, rasi, roc63, roc2):
    """The stored row for pulled session j. The arguments after j are running values that need earlier rows."""
    r = pulled[j]

    def total(key, sessions):
        return sum(p[key] for p in pulled[max(0, j - sessions + 1):j + 1])

    advances10, declines10 = total('a', 10), total('d', 10)
    high_shares = [100.0 * p['nh'] / (p['nh'] + p['nl']) if p['nh'] + p['nl'] else 50.0
                   for p in pulled[max(0, j - 9):j + 1]]
    up_volume = percent(r['uv'], r['uv'] + r['dv'])
    vix, vix3m = r['_vix'], r['_v3']
    return {
        'dt': r['dt'], 'spx': rounded(r['_spx'], 1), 'n': r['n'], 'zbt': rounded(zbt, 3),
        'w5': rounded(share(total('a', 5), total('d', 5)), 3),
        'wu5': rounded(share(total('uv', 5), total('dv', 5)), 3),
        'bam': rounded(advances10 / declines10 if declines10 else None, 2), 'ramo': round(r['ramo']),
        'rasi': round(rasi['ramo']), 'rasiL': round(rasi['oscL']), 'rasiS': round(rasi['oscS']),
        'p50': as_int(percent(r['a50'], r['n50'])), 'p200': as_int(percent(r['a200'], r['n200'])),
        'nh': r['nh'], 'nl': r['nl'], 'hli': as_int(sum(high_shares) / len(high_shares)), 'upv': rounded(up_volume, 1),
        'vix': rounded(vix, 2), 'v3': rounded(vix3m, 2), 'v9': rounded(r['_v9'], 2),
        'ewcw': rounded(r['_rsp'] / r['_spy'] if r['_rsp'] and r['_spy'] else None, 4),
        'roc63': rounded(roc63, 1), 'roc2': rounded(roc2, 1),
        'ndx': rounded(r['_ndx'], 1), 'sox': rounded(r['_sox'], 1),
        'vts': rounded(vix / vix3m if vix and vix3m else None, 4), 'nhnl': r['nh'] - r['nl'],
        'xlk': rounded(r['_xlk'], 2), 'smh': rounded(r['_smh'], 2),
        'pxlk': rounded(r['pxlk'], 3), 'psmh': rounded(r['psmh'], 3)}


def rebuild_from(cut, rows, pulled):
    """Rebuild rows[cut:] and any newer sessions from the pull, starting from the stored row before `cut`."""
    base, anchor = rows[:cut], rows[cut - 1]
    first = next(j for j, r in enumerate(pulled) if r['dt'] == rows[cut]['dt'])
    zbt = anchor['zbt']
    rasi = {'ramo': anchor['rasi'], 'oscL': anchor['rasiL'], 'oscS': anchor['rasiS']}
    spx = [r['spx'] for r in base if r['spx'] is not None]
    roc_history = [r['roc63'] for r in base]
    rebuilt = []
    for j in range(first, len(pulled)):
        r = pulled[j]
        advance_share = share(r['a'], r['d'], empty=0.5)
        zbt = advance_share if zbt is None else zbt + 2/11 * (advance_share - zbt)
        rasi = {key: level + r[key] for key, level in rasi.items()}
        spx.append(r['_spx'])
        roc63 = 100.0 * (spx[-1] / spx[-64] - 1) if len(spx) > 63 else None
        month_ago = roc_history[-21] if len(roc_history) >= 21 else None
        roc2 = roc63 - month_ago if roc63 is not None and month_ago is not None else None
        rebuilt.append(daily_row(pulled, j, zbt, rasi, roc63, roc2))
        roc_history.append(roc63)
    return rebuilt


def check_daily(columns, rows, pulled):
    """Recompute the last stored sessions and measure the drift per column."""
    cut = len(rows) - CHECK_SESSIONS
    rebuilt = rebuild_from(cut, rows, pulled)
    diffs = {}
    for stored, fresh in zip(rows[cut:], rebuilt):
        for c in columns[1:]:
            if stored.get(c) is not None and fresh.get(c) is not None:
                diffs.setdefault(c, []).append(abs(stored[c] - fresh[c]))
    drift = {c: {'mean_abs_diff': round(st.mean(v), 4), 'max_abs_diff': round(max(v), 4)} for c, v in diffs.items()}
    return drift, {'stored': {c: rows[-1][c] for c in columns}, 'rebuilt': rebuilt[-1]}


# ---------------------------------------------------------------- signals
def worst_drop(prices, i, need=5):
    """Lowest close in the next 63 sessions vs. today, in percent. None until more than `need` sessions have passed."""
    if i + need >= len(prices):
        return None
    window = [x for x in prices[i + 1:i + 64] if x is not None]
    return round((min(window) / prices[i] - 1) * 100, 1) if window else None


class SignalRules:
    """One method per signal rule: is it on at row i?"""

    def __init__(self, rows):
        self.rows = rows
        self.spx = [r['spx'] for r in rows]
        # code: (rule, detail text)
        self.table = {
            'ZBT': (self.zweig, lambda i: f"EMA {self.get(i, 'zbt'):.3f}"),
            'WBT-ADT': (lambda i: self.crosses_above(i, 'w5', ADT_THRUST), self.adt_text),
            'WBT-UDT': (lambda i: self.crosses_above(i, 'wu5', UDT_THRUST), self.udt_text),
            'WBT-SPT': (self.spt_thrust, lambda i: f'5d S&P {self.return5(i) * 100:+.1f}%'),
            'BAM': (self.deemer, lambda i: f"10d A/D {self.get(i, 'bam'):.2f}"),
            'LOWRY-UP': (self.lowry_up, self.up_volume_text),
            'RASI+500': (self.rasi_confirmation, self.rasi_text),
            'WBT-ADT-': (lambda i: self.crosses_below(i, 'w5', ADT_CAPITULATION), self.adt_text),
            'WBT-UDT-': (lambda i: self.crosses_below(i, 'wu5', UDT_CAPITULATION), self.udt_text),
            'RASI-FAIL': (self.rasi_failure, self.rasi_text),
            'LOWRY-DN': (lambda i: self.get(i, 'upv') is not None and self.get(i, 'upv') <= 10, self.up_volume_text),
            'HINDENBURG': (self.hindenburg_cluster,
                           lambda i: f"NH {self.per_issue(i, 'nh'):.1f}% / NL {self.per_issue(i, 'nl'):.1f}%"),
            'NARROW': (self.narrow_high, lambda i: f"{self.get(i, 'p50'):.0f}% above 50-day"),
            'TROOPS': (self.small_mid_lag, lambda i: f"mid/small RASI {self.get(i, 'rasiS'):.0f}"),
            'VIX-BACK': (self.backwardation, lambda i: f'VIX/VIX3M {self.vix_ratio(i):.2f}'),
            'XLK-OS': (lambda i: self.oversold(i, 'pxlk'),
                       lambda i: f"XLK {self.get(i, 'xlk'):.2f}, PPO {self.get(i, 'pxlk'):.2f}"),
            'SMH-OS': (lambda i: self.oversold(i, 'psmh'),
                       lambda i: f"SMH {self.get(i, 'smh'):.2f}, PPO {self.get(i, 'psmh'):.2f}"),
        }

    # readings
    def get(self, i, key):
        return self.rows[i].get(key)

    def return5(self, i):
        return self.spx[i] / self.spx[i - 5] - 1 if i >= 5 else None

    def per_issue(self, i, key):
        """New highs or lows as a percent of issues traded."""
        count, issues = self.get(i, key), self.get(i, 'n')
        return count / issues * 100 if count is not None and issues else None

    def vix_ratio(self, i):
        vix, vix3m = self.get(i, 'vix'), self.get(i, 'v3')
        return vix / vix3m if vix and vix3m else None

    def crosses_above(self, i, key, level):
        now, before = self.get(i, key), self.get(i - 1, key)
        return now is not None and now > level and not (before is not None and before > level)

    def crosses_below(self, i, key, level):
        now, before = self.get(i, key), self.get(i - 1, key)
        return now is not None and now < level and not (before is not None and before < level)

    def at_52_week_high(self, i):
        return i >= 252 and self.spx[i] >= max(self.spx[i - 252:i])

    # rules
    def zweig(self, i):
        return self.crosses_above(i, 'zbt', ZBT_HIGH) and any(
            (self.get(k, 'zbt') or 1) < ZBT_LOW for k in range(max(0, i - 10), i + 1))

    def spt_thrust(self, i):
        now, before = self.return5(i), self.return5(i - 1)
        return now is not None and now > SPT_THRUST and not (before and before > SPT_THRUST)

    def deemer(self, i):
        now, before = self.get(i, 'bam'), self.get(i - 1, 'bam')
        return now is not None and now >= DEEMER and not (before and before >= DEEMER)

    def lowry_up(self, i):
        """A 90% up day, or two 80% up days in a row, within 20 sessions of a 90% down day."""
        now, before = self.get(i, 'upv'), self.get(i - 1, 'upv')
        if now is None or not (now >= 90 or (now >= 80 and before and before >= 80)):
            return False
        return any(self.get(k, 'upv') is not None and self.get(k, 'upv') <= 10 for k in range(max(0, i - 20), i))

    def rasi_confirmation(self, i):
        return self.crosses_above(i, 'rasi', 500) and any(
            self.get(k, 'rasi') < -500 for k in range(max(0, i - 250), i))

    def rasi_failure(self, i):
        """After a washout below -500, a rally that peaks between 0 and +500 and then gives back 150 points."""
        washout = next((k for k in range(i, max(-1, i - 251), -1) if self.get(k, 'rasi') < -500), None)
        if washout is None:
            return False
        peak = max(self.get(k, 'rasi') for k in range(washout, i + 1))
        return 0 <= peak < 500 and self.get(i, 'rasi') <= peak - 150 and self.get(i - 1, 'rasi') > peak - 150

    def hindenburg(self, i):
        highs, lows = self.per_issue(i, 'nh'), self.per_issue(i, 'nl')
        return (highs is not None and lows is not None and highs >= 2.2 and lows >= 2.2
                and i >= 50 and self.spx[i] > self.spx[i - 50] and self.get(i, 'ramo') < 0
                and self.get(i, 'nh') <= 2 * self.get(i, 'nl'))

    def hindenburg_cluster(self, i):
        return self.hindenburg(i) and any(self.hindenburg(k) for k in range(max(0, i - 36), i))

    def narrow_high(self, i):
        return self.at_52_week_high(i) and self.get(i, 'p50') is not None and self.get(i, 'p50') < 50

    def small_mid_lag(self, i):
        return self.at_52_week_high(i) and self.get(i, 'rasiS') is not None and self.get(i, 'rasiS') < -300

    def backwardation(self, i):
        now, before = self.vix_ratio(i), self.vix_ratio(i - 1)
        return now is not None and now >= 1 and not (before is not None and before >= 1)

    def oversold(self, i, key):
        """First oversold reading since the PPO was last above zero."""
        now = self.get(i, key)
        if now is None or now > PPO_OVERSOLD:
            return False
        for k in range(i - 1, -1, -1):
            earlier = self.get(k, key)
            if earlier is None or earlier > 0:
                return True
            if earlier <= PPO_OVERSOLD:
                return False
        return True

    # detail text used by more than one signal
    def adt_text(self, i):
        return f"5d A/(A+D) {self.get(i, 'w5'):.3f}"

    def udt_text(self, i):
        return f"5d up-vol {self.get(i, 'wu5'):.3f}"

    def up_volume_text(self, i):
        return f"up-volume {self.get(i, 'upv'):.1f}%"

    def rasi_text(self, i):
        return f"RASI {self.get(i, 'rasi'):.0f}"


def last_of_each_week(rows, ratio):
    """The last session of each ISO week that has a VIX/VIX3M reading."""
    weeks = []
    for i, r in enumerate(rows):
        value = ratio(r)
        if value is None:
            continue
        week = dt.date.fromisoformat(r['dt']).isocalendar()[:2]
        entry = {'week': week, 'dt': r['dt'], 'i': i, 'v': value}
        if weeks and weeks[-1]['week'] == week:
            weeks[-1] = entry
        else:
            weeks.append(entry)
    return weeks


def long_date(iso):
    return dt.date.fromisoformat(iso).strftime('%b %-d, %Y')


def weekly_vix_signals(rows, name, direction):
    """Weekly VIX/VIX3M rises above 1.13, then falls back to 1.00 or below."""
    weeks = last_of_each_week(rows, lambda r: None if r['vix'] is None or r['v3'] is None else r['vix'] / r['v3'])
    peak = None
    found = []
    for week in weeks:
        if week['v'] > VIX_SPIKE:
            if not peak or week['v'] >= peak['v']:
                peak = week
        elif peak and week['v'] <= VIX_UNWOUND:
            found.append({'code': 'VIX-TERM', 'name': name, 'dir': direction, 'dt': week['dt'],
                          'spx': rows[week['i']]['spx'],
                          'detail': f"weekly peak {peak['v']:.2f} ({long_date(peak['dt'])}) → {week['v']:.2f}",
                          'era': '2000+'})
            peak = None
    return found


def fill_forward_results(signals, rows, index_of):
    """Forward returns for every signal whose windows were still open."""
    spx = [r['spx'] for r in rows]
    fields = ('f1', 'f3', 'f6', 'f12', 'dd63')
    for s in signals:
        i = index_of.get(s['dt'])
        if i is None:
            continue
        if i + 252 >= len(rows) - 1 or any(s.get(k) is None for k in fields):
            for key, sessions in (('f1', 21), ('f3', 63), ('f6', 126), ('f12', 252)):
                s[key] = forward_return(spx, i, sessions)
            s['dd63'] = worst_drop(spx, i)
            if s['code'] in OWN_PRICE:
                own = [r[OWN_PRICE[s['code']]] for r in rows]
                for key, sessions in (('own1', 21), ('own3', 63), ('own12', 252)):
                    s[key] = forward_return(own, i, sessions)
                s['ownDD'] = worst_drop(own, i, 6)


def update_signals(stored, rows, index_of, first_new):
    """Re-evaluate every signal from row first_new on. Returns the full list and the labels of the new ones."""
    known = {(s['code'], s['dt']) for s in stored}
    meta = {s['code']: (s['name'], s['dir']) for s in stored}
    signals = [s for s in stored if s['code'] != 'VIX-TERM' and index_of.get(s['dt'], -1) < first_new]
    last_fired = {}
    for s in signals:
        if s['dt'] in index_of:
            last_fired[s['code']] = max(last_fired.get(s['code'], -1), index_of[s['dt']])

    fired = []
    for code, (rule, detail) in SignalRules(rows).table.items():
        if code not in meta:   # names and directions come from the stored file
            continue
        for i in range(max(first_new, SIGNAL_START), len(rows)):
            try:
                on = rule(i)
            except (TypeError, ZeroDivisionError):   # a reading the rule needs is missing that day
                on = False
            if on and (code in OWN_PRICE or i - last_fired.get(code, -10**9) >= SIGNAL_GAP):
                last_fired[code] = i
                fired.append({'code': code, 'name': meta[code][0], 'dir': meta[code][1], 'dt': rows[i]['dt'],
                              'spx': rows[i]['spx'], 'detail': detail(i), 'era': '2000+'})
    # the weekly signal is rebuilt in full each run
    weekly = weekly_vix_signals(rows, *meta.get('VIX-TERM', ('VIX/VIX3M spike unwinds (weekly)', '▲ Bullish')))
    signals += fired + weekly
    fired += [s for s in weekly if index_of[s['dt']] >= first_new]

    fill_forward_results(signals, rows, index_of)
    order = ['code', 'name', 'dir', 'dt', 'spx', 'f1', 'f3', 'f6', 'f12', 'dd63', 'own1', 'own3', 'own12', 'ownDD',
             'detail', 'era']
    signals = [{k: s[k] for k in order if k in s} for s in signals]
    signals.sort(key=lambda s: (s['dt'], s['code']))
    new_labels = [f"{s['dir']} {s['name']} · {s['dt']}" for s in fired if (s['code'], s['dt']) not in known]
    return signals, new_labels


def present(items, key):
    return [x[key] for x in items if x.get(key) is not None]


def return_stats(items, keys):
    """Average and percent positive for each forward-return field."""
    out = {}
    for key in keys:
        values = present(items, key)
        out[key] = round(st.mean(values), 1) if values else None
        out[key + 'w'] = round(100 * sum(v > 0 for v in values) / len(values)) if values else None
    return out


def signal_stats(items):
    drops = present(items, 'dd63')
    return {'n': len(items), **return_stats(items, ('f1', 'f3', 'f6', 'f12')),
            'dd': round(st.mean(drops), 1) if drops else None,
            'dd10': round(100 * sum(v <= -10 for v in drops) / len(drops)) if drops else None}


def update_signal_stats(stats_rows, signals, spx):
    out = []
    for r in stats_rows:
        if r['code'] == 'BASE':
            base = [{'f1': forward_return(spx, i, 21), 'f3': forward_return(spx, i, 63),
                     'f6': forward_return(spx, i, 126), 'f12': forward_return(spx, i, 252),
                     'dd63': worst_drop(spx, i)} for i in range(SIGNAL_START, len(spx))]
            out.append({**r, **signal_stats(base), 'n': None, 'n2000': None})
        else:
            items = [s for s in signals if s['code'] == r['code']]
            out.append({**r, **signal_stats(items), 'n2000': sum(s['dt'] >= '2000' for s in items)})
    return out


# ---------------------------------------------------------------- VIX backwardation
def backwardated(row):
    return row['vix'] and row['v3'] and row['vix'] / row['v3'] >= 1


def backtest_vix_rule(rows, start):
    """Hold the S&P except on the day after a backwardated close, against buy-and-hold."""
    equity = hold = equity_peak = hold_peak = 1.0
    drawdown = hold_drawdown = 0.0
    days_out = exits = 0
    invested = True
    for i in range(start + 1, len(rows)):
        day_return = rows[i]['spx'] / rows[i - 1]['spx'] - 1
        exit_today = backwardated(rows[i - 1])
        if invested and exit_today:
            exits += 1
        invested = not exit_today
        if invested:
            equity *= 1 + day_return
        else:
            days_out += 1
        hold *= 1 + day_return
        equity_peak, hold_peak = max(equity_peak, equity), max(hold_peak, hold)
        drawdown = min(drawdown, equity / equity_peak - 1)
        hold_drawdown = min(hold_drawdown, hold / hold_peak - 1)
    years = (dt.date.fromisoformat(rows[-1]['dt']) - dt.date.fromisoformat(rows[start]['dt'])).days / 365.25
    return {'from': rows[start]['dt'], 'cagr': round(equity ** (1 / years) - 1, 4),
            'bhCagr': round(hold ** (1 / years) - 1, 4), 'mdd': round(drawdown, 4), 'bhMdd': round(hold_drawdown, 4),
            'pctOut': round(days_out / (len(rows) - start - 1), 2), 'episodes': exits}


def vix_episodes(rows, vix_days):
    """Backwardation spells of three sessions or more. A spell still running has no end date."""
    def episode(start, low, end, length, last):
        first = rows[start]['spx']
        return {'start': rows[start]['dt'], 'end': end, 'len': length,
                'spxChg': round(last / first - 1, 4), 'maxDD': round(low / first - 1, 4)}

    episodes = []
    start = low = None
    for i in vix_days:
        if backwardated(rows[i]):
            if start is None:
                start, low = i, rows[i]['spx']
            low = min(low, rows[i]['spx'])
        elif start is not None:
            if i - start >= 3:
                episodes.append(episode(start, low, rows[i]['dt'], i - start, rows[i]['spx']))
            start = None
    if start is not None and len(rows) - start >= 3:
        episodes.append(episode(start, low, None, len(rows) - start, rows[-1]['spx']))
    return episodes


# ---------------------------------------------------------------- Carson CTA replica
def check_cta(stored, dates, closes):
    position = {date: t for t, date in enumerate(dates)}
    diffs = []
    for r in stored[-250:]:
        if r['dt'] in position:
            exposure, _ = cta_exposure(closes, position[r['dt']])
            if exposure is not None:
                diffs.append(abs(exposure - r['expo']))
    return {'n': len(diffs), 'mean_abs_diff': round(st.mean(diffs), 2) if diffs else None,
            'max_abs_diff': round(max(diffs), 2) if diffs else None}


def update_cta_daily(stored, dates, closes):
    """Recompute the last stored day and append newer ones. Also returns the row for cta_now.json."""
    last_stored = stored[-1]['dt']
    daily = [r for r in stored if r['dt'] < last_stored]
    for t, date in enumerate(dates):
        if date < last_stored:
            continue
        exposure, signals = cta_exposure(closes, t)
        if exposure is None:
            continue
        acwi = closes['acwi'][t] if 'acwi' in closes else None
        daily.append({'dt': date, 'expo': round(exposure, 1), 'spx': round(closes['spx'][t], 1),
                      'acwi': None if acwi is None else round(acwi, 2)})
        latest_signals = signals
    latest = daily[-1]
    since_2023 = [r['expo'] for r in daily if r['dt'] >= '2023-01-01']
    now = {'dt': latest['dt'], 'expo': latest['expo'],
           'pct23': round(100 * sum(v <= latest['expo'] for v in since_2023) / len(since_2023), 1)}
    for field, market in (('spx500', 'spx'), ('sp400', 'mid'), ('ndx', 'ndx'), ('rut', 'rut'), ('efa', 'efa'),
                          ('eem', 'eem')):
        now[field] = round(latest_signals.get(market, 0) * 100)
    return daily, now


def update_cta_dots(dots, daily, rows, index_of):
    """Carry the dot rule (see common.py) forward from the last stored dot. Edits `dots`; returns the new dot dates."""
    spx = [r['spx'] for r in rows]
    day_of = {r['dt']: i for i, r in enumerate(daily)}
    new_dates = []
    last = dots[-1]
    armed = last.get('rearmDt') is not None
    for day, r in enumerate(daily):
        if r['dt'] <= last['dt']:
            continue
        if not armed:
            if r['expo'] > REARM_LEVEL:
                armed = True
                last['rearmDt'] = r['dt']
            continue
        crossed = day > 0 and r['expo'] <= DOT_LEVEL < daily[day - 1]['expo']
        if crossed and day - day_of.get(last['dt'], -999) >= DOT_GAP:
            last = {'dt': r['dt'], 'expo': r['expo'], 'acwi': r['acwi'], 'spx': round(r['spx']), 'troughDt': r['dt'],
                    'troughExpo': round(r['expo']), 'rearmDt': None, 'f1': None, 'f3': None, 'f6': None, 'f12': None,
                    'ddNext63': None, 'daysToLow': None, 'lowDt': None, 'inCarson': '',
                    'regime': regime(spx, index_of.get(r['dt'])), 'window': '2023+'}
            dots.append(last)
            armed = False
            new_dates.append(r['dt'])

    for dot in dots:
        i = index_of.get(dot['dt'])
        if i is None or (i + 252 < len(rows) - 1 and dot.get('f12') is not None):
            continue
        for key, sessions in (('f1', 21), ('f3', 63), ('f6', 126), ('f12', 252)):
            dot[key] = forward_return(spx, i, sessions)
        window = spx[i:i + 64]
        low = min(range(len(window)), key=lambda k: window[k])
        dot['ddNext63'] = round((window[low] / spx[i] - 1) * 100, 1)
        dot['daysToLow'] = low
        dot['lowDt'] = rows[i + low]['dt']
        if dot['dt'] in day_of:
            end = dot.get('rearmDt') or daily[-1]['dt']
            trough = min((r for r in daily if dot['dt'] <= r['dt'] <= end), key=lambda r: r['expo'])
            dot['troughDt'] = trough['dt']
            dot['troughExpo'] = round(trough['expo'])
    return new_dates


def update_cta_stats(stats_rows, dots, rows):
    spx = [r['spx'] for r in rows]
    model_dots = [d for d in dots if d['window'] != '2023+ start only']
    groups = {'All dots since 2000': model_dots,
              'S&P above 200-day at dot': [d for d in model_dots if d['regime'] == 'Uptrend'],
              'S&P below 200-day at dot': [d for d in model_dots if d['regime'] == 'Downtrend'],
              'Since 2023 (Carson window)': [d for d in dots if d['window'] == '2023+']}
    keys = ('f1', 'f3', 'f12')
    out = []
    for r in stats_rows:
        if r['group'] in groups:
            items = groups[r['group']]
            drops, days_to_low = present(items, 'ddNext63'), present(items, 'daysToLow')
            out.append({**r, 'n': len(items), **return_stats(items, keys),
                        'dd': round(st.mean(drops), 1) if drops else None,
                        'dtl': round(st.median(days_to_low)) if days_to_low else None})
        else:   # base rate: every day since 2000
            first = next(i for i, row in enumerate(rows) if row['dt'] >= '2000-01-01')
            every_day = [{'f1': forward_return(spx, i, 21), 'f3': forward_return(spx, i, 63),
                          'f12': forward_return(spx, i, 252)} for i in range(first, len(rows))]
            out.append({**r, **return_stats(every_day, keys)})
    return out


# ---------------------------------------------------------------- FRED liquidity
def latest_value(series, date):
    """The last value in [(date, value), ...] on or before `date`."""
    value = None
    for d, v in series:
        if d > date:
            break
        value = v
    return value


def liquidity_rows(fred):
    """Weekly Fed net liquidity since 2024, in $ billions: WALCL - TGA - RRP."""
    tga_by_date = dict(fred['WTREGEN'])
    out = []
    for date, walcl in fred['WALCL']:
        tga = tga_by_date.get(date)
        if date < '2024-01-01' or tga is None:
            continue
        rrp = latest_value(fred['RRPONTSYD'], date) or 0.0   # already in $ billions; the others are in millions
        out.append({'dt': date, 'netliq': float(round(walcl / 1e3 - tga / 1e3 - rrp)),
                    'walcl': float(round(walcl / 1e3)), 'tga': float(round(tga / 1e3)), 'rrp': float(round(rrp)),
                    'hy': latest_value(fred['BAMLH0A0HYM2'], date), 'nfci': latest_value(fred['NFCI'], date),
                    'chg13': None})
    for i in range(13, len(out)):
        out[i]['chg13'] = out[i]['netliq'] - out[i - 13]['netliq']
    return out


# ---------------------------------------------------------------- digest: gauge calls, flips, next triggers
# These rules mirror the chip() function in the dashboard page's app.js (not in this repo), so the page and the digest
# give the same verdict. Change both together.
WORDS = {'ok': '▲ Bullish', 'warn': '◆ Setup', '': '· Neutral', 'bad': '▼ Bearish'}
TALLY = (('b', 'ok'), ('w', 'warn'), ('z', ''), ('r', 'bad'))


def readings(rows, n):
    """The page's current readings, using only the first n sessions."""
    today, now = n - 1, rows[n - 1]
    low = next((k for k in range(today, max(0, n - 11) - 1, -1)
                if rows[k]['zbt'] is not None and rows[k]['zbt'] < ZBT_LOW), None)
    zbt_fired = None
    for k in range(max(1, n - 10), n):
        if rows[k]['zbt'] > ZBT_HIGH >= rows[k - 1]['zbt'] and any(
                rows[j]['zbt'] < ZBT_LOW for j in range(max(0, k - 10), k + 1)):
            zbt_fired = rows[k]['dt']
    zbt_left = 0 if low is None else low + 10 - today
    zbt_need = None
    if zbt_left > 0:   # the average advance share that lifts the EMA to 0.615 in the sessions left
        decay = (9 / 11) ** zbt_left
        zbt_need = (ZBT_HIGH - now['zbt'] * decay) / (1 - decay)
    down90 = next((rows[k]['dt'] for k in range(today, max(0, n - 20) - 1, -1)
                   if rows[k]['upv'] is not None and rows[k]['upv'] <= 10), None)
    up90 = None
    if down90:   # answered by one 90% up day, or two 80% up days in a row
        for k in range(next(j for j in range(n) if rows[j]['dt'] == down90) + 1, n):
            if rows[k]['upv'] >= 90 or (rows[k]['upv'] >= 80 and rows[k - 1]['upv'] >= 80):
                up90 = rows[k]
                break
    rasi10 = now['rasi'] - rows[n - 11]['rasi']
    ew63 = None
    if now['ewcw'] and rows[n - 64]['ewcw']:
        ew63 = (now['ewcw'] / rows[n - 64]['ewcw'] - 1) * 100
    washout = next((k for k in range(today, max(0, n - 251) - 1, -1) if rows[k]['rasi'] < -500), None)
    rasi_peak = None if washout is None else max(r['rasi'] for r in rows[washout:n])
    return dict(now, zbtFired=zbt_fired, zbtLeft=zbt_left, zbtNeed=zbt_need,
                zbtLowDate=None if low is None else rows[low]['dt'], dn90=down90, up90=up90, rasi10=rasi10,
                rasiAcc=rasi10 - (rows[n - 11]['rasi'] - rows[n - 21]['rasi']), ew63=ew63,
                ramoMin10=min(r['ramo'] for r in rows[n - 10:n]),
                rasiLo=None if washout is None else rows[washout]['dt'], rasiPk=rasi_peak,
                rasiFail=rasi_peak is not None and 0 <= rasi_peak < 500 and now['rasi'] <= rasi_peak - 150)


def weekly_vix_state(rows):
    """This week's reading, the spike waiting to unwind (if any), and the last (spike, unwind) pair."""
    weeks = last_of_each_week(rows, lambda r: r['vts'])
    armed = fired = None
    for week in weeks:
        if week['v'] > VIX_SPIKE:
            if not armed or week['v'] > armed['v']:
                armed = week
        elif armed and week['v'] <= VIX_UNWOUND:
            fired = (armed, week)
            armed = None
    return weeks[-1], armed, fired


def as_of(dated_rows, date):
    found = None
    for r in dated_rows:
        if r['dt'] > date:
            break
        found = r
    return found


# Each gauge returns (class, text). Classes: ok = bullish, warn = setup, '' = neutral, bad = bearish.
def zweig_gauge(r):
    if r['zbtFired']:
        return 'ok', 'Thrust fired ' + r['zbtFired']
    if r['zbtLeft'] > 0:
        return 'warn', f"Armed · {r['zbtLeft']} sessions left"
    return '', 'No thrust'


def whaley_gauge(value, thrust, capitulation):
    if value > thrust:
        return 'ok', 'Thrust'
    if value < capitulation:
        return 'ok', 'Capitulation (contrarian, 6–12M)'
    return '', f'Needs +{thrust - value:.3f} to thrust'


def lowry_gauge(r):
    if r['up90']:
        return 'ok', f"90% up day {r['up90']['dt']} answered the {r['dn90']} 90% down day"
    if r['dn90']:
        return 'bad', f"90% down day {r['dn90']}; no 90% up day yet"
    if r['upv'] >= 90:
        return 'ok', '90% up day'
    return '', 'No 90% day'


def oscillator_gauge(r):
    if r['ramo'] > 50:
        return 'ok', 'Thrust (−50 → +50)' if r['ramoMin10'] < -50 else 'Strong'
    if r['ramo'] < -50:
        return 'warn', 'Oversold (weak, bounce-prone)'
    return '', 'Positive' if r['ramo'] > 0 else 'Negative'


def summation_gauge(r):
    if r['rasiFail']:
        return 'bad', f"+500 failure: rally topped at {r['rasiPk']:+.0f} and rolled over"
    if r['rasi'] > 500:
        return 'ok', 'Above +500'
    if r['rasi'] < -500:
        return 'warn', 'Below −500 (washed out)'
    return '', 'Rising, below +500' if r['rasi10'] > 0 else 'Falling'


def vix_gauge(r):
    if r['vts'] >= 1:
        return 'bad', 'Backwardation'
    return ('warn', 'Near flat') if r['vts'] > 0.95 else ('ok', 'Contango')


def participation_gauge(r):
    if (r['ew63'] or 0) <= 0:
        return 'bad', 'Megacaps carrying'
    if r['rasiS'] > r['rasiL']:
        return 'ok', 'Broadening'
    return 'warn', 'Equal-weight leading, small/mid lagging'


def weekly_vix_gauge(week, armed, fired):
    if fired and fired[1] == week:
        return 'ok', 'Spike unwound this week'
    if armed:
        return 'warn', f"Spiked to {armed['v']:.2f}; fires at ≤ 1.00"
    return '', 'No spike above 1.13'


def cta_gauge(exposure):
    if exposure <= DOT_LEVEL:
        return 'ok', 'Extreme short (contrarian bullish)'
    return '', 'Net short' if exposure < 0 else 'Net long'


def gauge_calls(rows, n, liquidity, cta_daily):
    """Every gauge's call as of session n (1-based)."""
    r = readings(rows, n)
    calls = [
        ('Zweig thrust', '#t-zbt', zweig_gauge(r)),
        ('Whaley ADT', '#t-wadt', whaley_gauge(r['w5'], ADT_THRUST, ADT_CAPITULATION)),
        ('Whaley UDT', '#t-wudt', whaley_gauge(r['wu5'], UDT_THRUST, UDT_CAPITULATION)),
        ('Deemer', '#t-bam', ('ok', 'Breakaway') if r['bam'] >= DEEMER else ('', 'Below 1.97')),
        ('Lowry 90%', '#t-upv', lowry_gauge(r)),
        ('McClellan osc.', '#t-ramo', oscillator_gauge(r)),
        ('Summation', '#t-rasi', summation_gauge(r)),
        ('VIX term', '#t-vix', vix_gauge(r)),
        ('Momentum', '#d-roc',
         ('ok', 'Momentum improving') if (r['roc2'] or 0) > 0 else ('bad', 'Momentum decelerating')),
        ('Breadth accel.', '#d-bracc',
         ('ok', 'Breadth accelerating') if r['rasiAcc'] > 0 else ('bad', 'Breadth decelerating')),
        ('Participation', '#d-ew', participation_gauge(r)),
        ('VIX weekly', '#t-vtw', weekly_vix_gauge(*weekly_vix_state(rows[:n]))),
    ]
    liq = as_of(liquidity, r['dt'])
    if liq and liq.get('chg13') is not None:
        calls.append(('Liquidity', '#d-liq', ('ok', 'Fed liquidity expanding') if liq['chg13'] > 0
                      else ('bad', 'Fed liquidity draining')))
    cta = as_of(cta_daily, r['dt'])
    if cta:
        calls.append(('CTA positioning', '#t-cta', cta_gauge(cta['expo'])))
    return [{'label': label, 'href': href, 'cls': cls, 'txt': text} for label, href, (cls, text) in calls]


def tally(calls):
    counts = {key: sum(c['cls'] == cls for c in calls) for key, cls in TALLY}
    counts['net'] = counts['b'] - counts['r']
    return counts


def verdict(net):
    if net >= 3:
        return 'Internals lean bullish', 'ok'
    if net <= -3:
        return 'Internals lean bearish', 'bad'
    if net > 0:
        return 'Internals are mixed, tilting bullish', 'warn'
    if net < 0:
        return 'Internals are mixed, tilting bearish', 'warn'
    return 'Internals are split', 'warn'


# Each trigger function returns (status, text, closeness from 0 to 1).
def zweig_trigger(r):
    if r['zbtFired']:
        return 'fired', f"Fired {r['zbtFired']}", 1
    if r['zbtLeft'] > 0:
        return ('armed', f"Armed since the {r['zbtLowDate']} washout: needs A/(A+D) to average {r['zbtNeed']:.3f} for "
                f"the next {r['zbtLeft']} sessions (EMA {r['zbt']:.3f}, fires above 0.615)", (r['zbt'] - 0.40) / 0.215)
    return ('watch' if r['zbt'] < 0.47 else 'far',
            f"EMA {r['zbt']:.3f}: a drop below 0.40 arms it for 10 sessions", 1 - (r['zbt'] - 0.40) / 0.2)


def lowry_trigger(r, signals, index_of, today):
    if not r['dn90']:
        return 'far', 'No 90% down day in the last 20 sessions, so not in play', 0
    fired = next((s for s in signals if s['code'] == 'LOWRY-UP' and s['dt'] >= r['dn90']), None)
    if fired:
        return 'fired', f"Fired {fired['dt']} after the {r['dn90']} 90% down day", 1
    if r['up90']:   # answered, but too soon after the last Lowry signal to count as a new one
        return ('far', f"The {r['dn90']} 90% down day was answered on {r['up90']['dt']} "
                f"({r['up90']['upv']:.1f}% up-volume); not counted as a new signal because Lowry already "
                "fired within 30 sessions", 0)
    left = index_of[r['dn90']] + 20 - today
    return ('armed', f"90% down day on {r['dn90']}: needs a 90% up day within {left} more sessions "
            f"(today {r['upv']:.1f}% up-volume)", r['upv'] / 90)


def rasi_washed_out(r):
    return r['rasiLo'] and r['rasi'] < 500


def rasi_confirmation_trigger(r):
    if rasi_washed_out(r):
        return ('armed', f"Washed out below −500 on {r['rasiLo']}: {500 - r['rasi']:.0f} points below +500 "
                f"(RASI {r['rasi']:+.0f}, {r['rasi10']:+.0f} in 10 days)", (r['rasi'] + 500) / 1000)
    return ('far' if r['rasi'] < 300 else 'watch',
            f"RASI {r['rasi']:+.0f}; needs a dip below −500 first, then a cross above +500", 0.1)


def rasi_failure_trigger(r):
    if r['rasiFail']:
        return 'fired', f"Failed: the rally topped at {r['rasiPk']:+.0f} and RASI is {r['rasi']:+.0f}", 1
    level = r['rasiPk'] - 150
    return ('watch', f"Rally peaked at {r['rasiPk']:+.0f}; fails if RASI drops below {level:+.0f} "
            f"(now {r['rasi']:+.0f})", 1 - (r['rasi'] - level) / 300)


def mcclellan_trigger(r):
    if r['ramoMin10'] < -50:
        return ('armed', f"Oscillator {r['ramo']:+.0f}; was below −50 in the last 10 sessions, "
                'thrust on a close above +50', (r['ramo'] + 50) / 100)
    return 'far', f"Oscillator {r['ramo']:+.0f}; needs a dip below −50, then +50 within 10 sessions", 0.05


def vix_trigger(r):
    status = 'fired' if r['vts'] >= 1 else 'watch' if r['vts'] > 0.95 else 'far'
    return status, f"VIX/VIX3M {r['vts']:.4f}; risk-off at 1.0000 or above", (r['vts'] - 0.85) / 0.15


def weekly_vix_trigger(week, armed, fired):
    if fired and fired[1] == week:
        spike, unwind = fired
        return ('fired', f"Fired this week: peak {spike['v']:.2f} ({spike['dt']}) back to {unwind['v']:.4f}. "
                "Confirmed once the week's last session closes at or below 1.00", 1)
    if armed:
        return ('armed', f"Spiked to {armed['v']:.2f} ({armed['dt']}); fires on a weekly close at or below 1.00 "
                f"(now {week['v']:.4f})", 1 - (week['v'] - 1) / 0.2)
    return 'far', f"No weekly close above 1.13 to unwind (now {week['v']:.2f})", 0


def cta_trigger(last_dot, exposure, index_of, sessions):
    if last_dot.get('rearmDt') is None:
        recent = index_of.get(last_dot['dt'], 0) >= sessions - 21
        return ('fired' if recent else 'far', f"Last dot {last_dot['dt']}; re-arms once exposure is back above +10% "
                f'(now {exposure:+.1f}%)', 1 if recent else 0)
    return ('watch' if exposure < 5 else 'far', f'Exposure {exposure:+.1f}%; a dot prints when it crosses down to '
            '−4% or below, 20+ sessions after the last dot', 1 - (exposure + 4) / 30)


def oversold_trigger(rows, key, code, signals, index_of):
    now = rows[-1][key]
    last = next((s for s in reversed(signals) if s['code'] == code), None)
    last_positive = next((k for k in range(len(rows) - 1, -1, -1)
                          if rows[k][key] is not None and rows[k][key] > 0), None)
    if last and last_positive is not None and index_of.get(last['dt'], -1) > last_positive:
        recent = index_of[last['dt']] >= len(rows) - 10
        return ('fired', f"Fired {last['dt']}; PPO now {now:.2f}, re-arms once back above 0",
                1 if recent else 0.6)
    return 'watch' if now < -1 else 'far', f'PPO {now:.2f}; oversold at −2.50 or below', (2 - now) / 4.5


def next_triggers(rows, signals, index_of, last_dot, exposure):
    """How close each signal is to firing: fired first, then armed, watch and far."""
    r = readings(rows, len(rows))
    triggers = [
        ('Zweig breadth thrust', '#t-zbt', '▲', zweig_trigger(r)),
        ('Lowry 90% up day', '#t-upv', '▲', lowry_trigger(r, signals, index_of, len(rows) - 1)),
        ('RASI +500 confirmation', '#t-rasi', '▲', rasi_confirmation_trigger(r))]
    if rasi_washed_out(r) and r['rasiPk'] >= 0:
        triggers.append(('RASI +500 failure', '#t-rasi', '▼', rasi_failure_trigger(r)))
    triggers += [
        ('McClellan thrust', '#t-ramo', '▲', mcclellan_trigger(r)),
        ('Whaley ADT thrust', '#t-wadt', '▲',
         ('watch' if r['w5'] > 0.62 else 'far', f"5-day advance share {r['w5']:.3f}; thrust above 0.7366",
          (r['w5'] - 0.5) / 0.2366)),
        ('Deemer breakaway', '#t-bam', '▲',
         ('watch' if r['bam'] > 1.5 else 'far', f"10-day advances ÷ declines {r['bam']:.2f}; fires at 1.97",
          (r['bam'] - 1) / 0.97)),
        ('VIX backwardation (exit rule)', '#t-vix', '▼', vix_trigger(r)),
        ('VIX/VIX3M spike unwinds', '#t-vtw', '▲', weekly_vix_trigger(*weekly_vix_state(rows))),
        ('Carson CTA dot', '#t-cta', '▲', cta_trigger(last_dot, exposure, index_of, len(rows))),
        ('XLK oversold (PPO 21,34)', '#lab', '▲', oversold_trigger(rows, 'pxlk', 'XLK-OS', signals, index_of)),
        ('SMH oversold (PPO 21,34)', '#lab', '▲', oversold_trigger(rows, 'psmh', 'SMH-OS', signals, index_of))]
    year = r['dt'][:4]
    out = [{'label': label, 'href': href, 'dir': direction, 'status': status, 'text': short_dates(text, year),
            'prox': round(max(0.0, min(1.0, closeness)), 3)}
           for label, href, direction, (status, text, closeness) in triggers]
    status_order = ['fired', 'armed', 'watch', 'far']
    return sorted(out, key=lambda t: (status_order.index(t['status']), -t['prox']))


def short_dates(text, current_year):
    """Turn 2026-11-29 into 'Nov 29', adding the year when it is not the current one."""
    def shorten(match):
        d = dt.date.fromisoformat(match.group(0))
        return d.strftime('%b %-d') + ('' if str(d.year) == current_year else d.strftime(', %Y'))
    return re.sub(r'\d{4}-\d{2}-\d{2}', shorten, text)


def build_digest(rows, signals, index_of, dots, cta_daily, liquidity):
    n = len(rows)
    votes = gauge_calls(rows, n, liquidity, cta_daily)
    before = {c['label']: c['cls'] for c in gauge_calls(rows, n - 1, liquidity, cta_daily)}
    flips = [{'label': c['label'], 'href': c['href'], 'from': before[c['label']], 'to': c['cls']}
             for c in votes if c['label'] in before and before[c['label']] != c['cls']]
    for c in votes:
        c['was'] = before.get(c['label'], c['cls'])
        c['txt'] = short_dates(c['txt'], rows[-1]['dt'][:4])
    history = [{'dt': rows[m - 1]['dt'], **tally(gauge_calls(rows, m, liquidity, cta_daily))}
               for m in range(max(300, n - 119), n + 1)]
    counts = tally(votes)
    headline, tone = verdict(counts['net'])
    return {'dt': rows[-1]['dt'], 'verdict': headline, 'tone': tone, **counts, 'votes': votes, 'flips': flips,
            'history': history, 'triggers': next_triggers(rows, signals, index_of, dots[-1], cta_daily[-1]['expo'])}


# ---------------------------------------------------------------- main
def main():
    data_dir, pull_path, out_dir = sys.argv[1:4]
    check = '--check' in sys.argv
    os.makedirs(out_dir, exist_ok=True)
    report = {'notes': []}

    def update_rows(name, rebuild):
        """Replace the rows of one dataset file with rebuild(stored rows), keeping its other fields."""
        dataset = load(data_dir, name)
        dataset['rows'] = rebuild(dataset['rows'])
        save(out_dir, name, dataset)
        return dataset['rows']

    columns, rows = load_daily(data_dir)
    with open(pull_path) as f:
        pull = json.load(f)
    pulled = pulled_sessions(pull)
    last_stored = rows[-1]['dt']
    if last_stored not in {r['dt'] for r in pulled}:
        sys.exit(f"ERROR: last stored session {last_stored} is not in the Yahoo pull "
                 f"({pulled[0]['dt']}..{pulled[-1]['dt']}).")

    if check:
        report['check'], report['check_last'] = check_daily(columns, rows, pulled)
    first_new = len(rows) - 1   # recompute the last stored session, append everything after it
    new_rows = rebuild_from(first_new, rows, pulled)
    rows = rows[:first_new] + new_rows
    index_of = {r['dt']: i for i, r in enumerate(rows)}
    spx = [r['spx'] for r in rows]
    save_daily(out_dir, columns, rows)
    report['sessions_added'] = [r['dt'] for r in new_rows[1:]]
    report['last_session'] = rows[-1]['dt']
    report['stocks'] = pull['stocks']
    report['failed_tickers'] = len(pull['failed'])
    if pull['stocks'] < MIN_STOCKS:
        report['notes'].append(f"Only {pull['stocks']} stocks downloaded; breadth for new sessions is thin.")

    stored_signals = load(data_dir, 'signals_full.json')
    signals, report['new_signals'] = update_signals(stored_signals['rows'], rows, index_of, first_new)
    stored_signals['rows'] = signals
    save(out_dir, 'signals_full.json', stored_signals)
    update_rows('sigstats_full.json', lambda stored: update_signal_stats(stored, signals, spx))

    vix_days = [i for i, r in enumerate(rows) if r['vix'] and r['v3']]
    update_rows('vixrule.json', lambda stored: [{**stored[0], **backtest_vix_rule(rows, vix_days[0])}])
    update_rows('vixeps.json', lambda stored: vix_episodes(rows, vix_days))

    cta_file = load(data_dir, 'cta_daily.json')
    if check:
        report['check_cta'] = check_cta(cta_file['rows'], pull['ctaDates'], pull['cta'])
    cta_daily, cta_now = update_cta_daily(cta_file['rows'], pull['ctaDates'], pull['cta'])
    cta_file['rows'] = cta_daily
    save(out_dir, 'cta_daily.json', cta_file)
    update_rows('cta_now.json', lambda stored: [cta_now])
    dots_file = load(data_dir, 'cta_dots.json')
    dots = dots_file['rows']
    for date in update_cta_dots(dots, cta_daily, rows, index_of):
        report['new_signals'].append(f'● Carson CTA extreme-short dot · {date}')
    save(out_dir, 'cta_dots.json', dots_file)
    update_rows('cta_stats.json', lambda stored: update_cta_stats(stored, dots, rows))

    liquidity = liquidity_rows(pull['fred'])
    if check:
        old = {r['dt']: r for r in load(data_dir, 'liq.json')['rows']}
        report['check_liq'] = [(r['dt'], r['netliq'], old[r['dt']]['netliq'], r['hy'], old[r['dt']]['hy'])
                               for r in liquidity[-4:] if r['dt'] in old]
    update_rows('liq.json', lambda stored: liquidity)

    digest = build_digest(rows, signals, index_of, dots, cta_daily, liquidity)
    note = ('One row: the latest gauge calls, flips vs the prior session, the last 120 sessions of vote tallies, '
            'and how close each signal is to firing.')
    save(out_dir, 'digest.json', {'rows': [digest], 'meta': {'note': note}})

    report['verdict'] = (f"{digest['verdict']} ({digest['b']} bullish · {digest['w']} setup · "
                         f"{digest['z']} neutral · {digest['r']} bearish)")
    report['flips'] = [f"{f['label']}: {WORDS[f['from']]} → {WORDS[f['to']]}" for f in digest['flips']]
    pending = [t for t in digest['triggers'] if t['status'] in ('armed', 'watch')]
    pending.sort(key=lambda t: -t['prox'])
    report['closest_triggers'] = [f"{t['dir']} {t['label']}: {t['text']}" for t in pending[:3]]
    report['latest'] = {k: rows[-1][k] for k in ('dt', 'spx', 'zbt', 'rasi', 'vts')}
    report['cta_now'] = cta_now
    save(out_dir, 'report.json', report, indent=1)
    print(json.dumps(report, indent=1, ensure_ascii=False)[:6000])


if __name__ == '__main__':
    main()
