"""One-time rebuild of the Carson CTA replica dot history (2000 onwards) with the v2 dot rule.

usage: python3 cta_rebuild.py HIST_JSON DATA_DIR OUT_DIR

HIST_JSON: {M: [dates], cta: {spx, mid, ndx, rut, efa, eem, acwi: [closes aligned to M]}} pulled from Yahoo (close,
not adjusted), the same series and alignment that B_yahoo.js produces. The model itself is in common.py.
"""
import csv
import datetime as dt
import json
import os
import statistics as st
import sys

from common import CTA_WEIGHTS, DOT_GAP, DOT_LEVEL, REARM_LEVEL, cta_exposure, forward_return, regime

CARSON_DOTS = ['2023-01-03', '2023-02-23', '2023-05-03', '2023-08-17', '2023-09-27', '2024-08-05', '2025-01-10',
               '2025-03-11', '2026-03-13', '2026-11-04']
START_ONLY = '2023+ start only'   # row for the first day of Carson's chart, where he draws a line
V1_DOT_GAP = 10


def exposure_series(dates, closes):
    """Daily exposure since 2000."""
    series = []
    for t, date in enumerate(dates):
        if date < '2000-01-01':
            continue
        exposure, _ = cta_exposure(closes, t)
        if exposure is None:
            continue
        acwi = closes['acwi'][t]
        series.append({'dt': date, 'expo': round(exposure, 1), 'spx': round(closes['spx'][t], 1),
                       'acwi': None if acwi is None else round(acwi, 2)})
    return series


def load_spx(data_dir):
    """Dates and S&P closes from the breadth file, indexed the way update.py indexes forward returns."""
    with open(f'{data_dir}/daily_full.csv') as f:
        reader = csv.reader(f)
        spx_col = next(reader).index('spx')
        rows = [(row[0], float(row[spx_col]) if row[spx_col] else None) for row in reader]
    return [date for date, _ in rows], [close for _, close in rows]


def nearest_carson_dot(date):
    """The closest of Carson's dots within 10 calendar days, or ''."""
    best = None
    for carson in CARSON_DOTS:
        gap = abs((dt.date.fromisoformat(carson) - dt.date.fromisoformat(date)).days)
        if gap <= 10 and (best is None or gap < best[0]):
            best = (gap, carson)
    return best[1] if best else ''


def find_dots(series, rule):
    """'v2' is the current rule (see common.py). 'v1' took any close in the zone, 10 or more sessions apart."""
    min_gap = V1_DOT_GAP if rule == 'v1' else DOT_GAP
    dots = []
    armed = True
    last_i = -999
    for i, row in enumerate(series):
        exposure = row['expo']
        if not armed and exposure > REARM_LEVEL:
            armed = True
            dots[-1]['rearmDt'] = row['dt']
            continue
        fresh = rule == 'v1' or i == 0 or series[i - 1]['expo'] > DOT_LEVEL
        if armed and exposure <= DOT_LEVEL and i - last_i >= min_gap and fresh:
            dots.append({'dt': row['dt'], 'i': i, 'rearmDt': None})
            armed = False
            last_i = i
    return dots


def describe_dots(dots, series, spx_dates, spx):
    """Add the episode low, forward returns, further drop and regime to each dot."""
    index_of = {date: i for i, date in enumerate(spx_dates)}
    described = []
    for dot in dots:
        row = series[dot['i']]
        i = index_of.get(row['dt'])
        end = next((j for j in range(dot['i'], len(series)) if series[j]['dt'] == dot['rearmDt']), len(series) - 1)
        trough = min(series[dot['i']:end + 1], key=lambda r: r['expo'])
        window = spx[i:i + 64]
        low = min(range(len(window)), key=lambda k: window[k])
        since_2023 = row['dt'] >= '2023-01-01'
        described.append({
            'dt': row['dt'], 'expo': row['expo'], 'acwi': row['acwi'], 'spx': round(row['spx']),
            'troughDt': trough['dt'], 'troughExpo': round(trough['expo']), 'rearmDt': dot['rearmDt'],
            'f1': forward_return(spx, i, 21), 'f3': forward_return(spx, i, 63),
            'f6': forward_return(spx, i, 126), 'f12': forward_return(spx, i, 252),
            'ddNext63': round((window[low] / spx[i] - 1) * 100, 1), 'daysToLow': low, 'lowDt': spx_dates[i + low],
            'inCarson': nearest_carson_dot(row['dt']) if since_2023 else '',
            'regime': regime(spx, i), 'window': '2023+' if since_2023 else '2000-22'})
    return described


def main():
    hist_path, data_dir, out_dir = sys.argv[1:4]
    with open(hist_path) as f:
        history = json.load(f)
    missing = set(CTA_WEIGHTS) - set(history['cta'])
    if missing:
        sys.exit(f'ERROR: no closes for {sorted(missing)} in {hist_path}.')
    series = exposure_series(history['M'], history['cta'])
    spx_dates, spx = load_spx(data_dir)
    os.makedirs(out_dir, exist_ok=True)

    # 1. Does this script reproduce what the dashboard has stored?
    with open(f'{data_dir}/cta_daily.json') as f:
        stored = {r['dt']: r['expo'] for r in json.load(f)['rows']}
    with open(f'{data_dir}/cta_dots.json') as f:
        dots_file = json.load(f)
    rebuilt = {r['dt']: r['expo'] for r in series}
    diffs = [abs(rebuilt[date] - exposure) for date, exposure in stored.items() if date in rebuilt]
    old_dates = [r['dt'] for r in dots_file['rows'] if r['window'] != START_ONLY]
    v1_dates = [d['dt'] for d in find_dots(series, 'v1')]
    report = {'daily_check': {'n': len(diffs), 'mean_abs': round(st.mean(diffs), 3), 'max_abs': max(diffs)},
              'v1_reproduces_stored_dots': v1_dates == old_dates,
              'v1_only': sorted(set(v1_dates) - set(old_dates)),
              'stored_only': sorted(set(old_dates) - set(v1_dates))}

    # 2. Rebuild with the v2 rule. The start-only row is not a model dot: it is paired with Carson's first line by hand.
    v2 = describe_dots(find_dots(series, 'v2'), series, spx_dates, spx)
    v2_dates = {r['dt'] for r in v2}
    start_only = [r for r in dots_file['rows'] if r['window'] == START_ONLY]
    for row in start_only:
        row['inCarson'] = CARSON_DOTS[0]
    dots_file['rows'] = sorted(start_only + v2, key=lambda r: (r['dt'], r['window'] != START_ONLY))
    report['v2_n'] = len(v2)
    report['removed'] = sorted(set(old_dates) - v2_dates)
    report['added'] = sorted(v2_dates - set(old_dates))
    report['since2023'] = [(r['dt'], r['inCarson']) for r in v2 if r['dt'] >= '2023-01-01']
    # drops into the zone since 2023 that get no dot (Carson leaves these unmarked too)
    report['undotted_reentries_2023plus'] = [
        row['dt'] for before, row in zip(series, series[1:])
        if row['dt'] >= '2023-01-01' and row['expo'] <= DOT_LEVEL < before['expo'] and row['dt'] not in v2_dates]

    with open(f'{out_dir}/cta_dots.json', 'w') as f:
        json.dump(dots_file, f, ensure_ascii=False)
    with open(f'{out_dir}/rebuild_report.json', 'w') as f:
        json.dump(report, f, indent=1)
    print(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
