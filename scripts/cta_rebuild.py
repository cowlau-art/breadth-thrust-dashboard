"""One-time rebuild of the Carson CTA replica dot history (2000- ) with the v2 dot rule.
usage: python3 cta_rebuild.py HIST_JSON DATA_DIR OUT_DIR
HIST_JSON: {M: [dates], cta: {spx, mid, ndx, rut, efa, eem, acwi: [closes aligned to M]}} pulled from Yahoo (close, not adjusted),
the same series and alignment the refresh's script B produces. Exposure math is copied from update.py unchanged."""
import json, math, sys, csv, statistics as st, datetime as D
HJ, DATA, OUT = sys.argv[1:4]
H = json.load(open(HJ)); cd = H['M']; C = H['cta']
CW = {'spx': 44, 'mid': 2.5, 'ndx': 25, 'rut': 2.5, 'efa': 19, 'eem': 7}; HZ = [10, 20, 60, 120, 250]
def trend(arr, t):
    if t < 251 or arr[t] is None: return None
    rets = [arr[k] / arr[k - 1] - 1 for k in range(t - 59, t + 1) if arr[k] is not None and arr[k - 1] is not None]
    if len(rets) < 40: return None
    vol = st.pstdev(rets)
    if not vol: return None
    sc = []
    for L in HZ:
        if arr[t - L] is None: return None
        z = (arr[t] / arr[t - L] - 1) / (vol * math.sqrt(L)); sc.append(max(-3, min(3, z)) / 3)
    return sum(sc) / len(sc)
def expo_at(t):
    num = den = 0
    for k, w in CW.items():
        s = trend(C[k], t)
        if s is None: continue
        num += w * s; den += w
    return 100 * num / den if den else None
# --- daily exposure since 2000
ser = []
for t, d in enumerate(cd):
    if d < '2000-01-01': continue
    e = expo_at(t)
    if e is None: continue
    a = C['acwi'][t]
    ser.append({'dt': d, 'expo': round(e, 1), 'spx': round(C['spx'][t], 1), 'acwi': None if a is None else round(a, 2)})
# --- S&P rows from the breadth file (same indexing update.py uses for forward returns)
rows = []
with open(f'{DATA}/daily_full.csv') as f:
    rd = csv.reader(f); cols = next(rd); ji = cols.index('spx')
    for p in rd: rows.append((p[0], float(p[ji]) if p[ji] else None))
IDX = {d: i for i, (d, _) in enumerate(rows)}; spx = [v for _, v in rows]; N = len(rows)
def fwd(i, h): return round((spx[i + h] / spx[i] - 1) * 100, 1) if i + h < N and spx[i] and spx[i + h] else None
CARSON = ['2023-01-03', '2023-02-23', '2023-05-03', '2023-08-17', '2023-09-27', '2024-08-05', '2025-01-10', '2025-03-11', '2026-03-13', '2026-11-04']
def near_carson(dt):
    best = None
    for c in CARSON:
        gap = abs((D.date.fromisoformat(c) - D.date.fromisoformat(dt)).days)
        if gap <= 10 and (best is None or gap < best[0]): best = (gap, c)
    return best[1] if best else ''
def dots_for(rule):
    """rule: 'v1' = re-arm above +10, then any close <= -4 at least 10 sessions after the last dot;
             'v2' = re-arm above +10, then a fresh cross to <= -4 at least 20 sessions after the last dot."""
    gap = 10 if rule == 'v1' else 20
    out = []; armed = True; last_i = -999
    for i, r in enumerate(ser):
        e = r['expo']
        if not armed and e > 10:
            armed = True; out[-1]['rearmDt'] = r['dt']; continue
        fresh = rule == 'v1' or i == 0 or ser[i - 1]['expo'] > -4
        if armed and e <= -4 and i - last_i >= gap and fresh:
            out.append({'dt': r['dt'], 'i': i, 'rearmDt': None}); armed = False; last_i = i
    return out
def enrich(dl):
    res = []
    for k, dd in enumerate(dl):
        r = ser[dd['i']]; i = IDX.get(r['dt'])
        endi = next((j for j in range(dd['i'], len(ser)) if ser[j]['dt'] == dd['rearmDt']), len(ser) - 1)
        lo = min(ser[dd['i']:endi + 1], key=lambda x: x['expo'])
        reg = 'Uptrend' if i is not None and i >= 200 and spx[i] > st.mean(spx[i - 199:i + 1]) else 'Downtrend'
        o = {'dt': r['dt'], 'expo': r['expo'], 'acwi': r['acwi'], 'spx': round(r['spx']), 'troughDt': lo['dt'], 'troughExpo': round(lo['expo']),
             'rearmDt': dd['rearmDt'], 'f1': fwd(i, 21), 'f3': fwd(i, 63), 'f6': fwd(i, 126), 'f12': fwd(i, 252)}
        w = spx[i:i + 64]; m = min(range(len(w)), key=lambda q: w[q])
        o.update({'ddNext63': round((w[m] / spx[i] - 1) * 100, 1), 'daysToLow': m, 'lowDt': rows[i + m][0],
                  'inCarson': near_carson(r['dt']) if r['dt'] >= '2023-01-01' else '', 'regime': reg,
                  'window': '2023+' if r['dt'] >= '2023-01-01' else '2000-22'})
        res.append(o)
    return res
if __name__ == '__main__':
    import os; os.makedirs(OUT, exist_ok=True)
    # 1) reproduction checks against what the dashboard has now
    CTD = json.load(open(f'{DATA}/cta_daily.json')); stored = {r['dt']: r['expo'] for r in CTD['rows']}
    mine = {r['dt']: r['expo'] for r in ser}
    diffs = [abs(mine[d] - v) for d, v in stored.items() if d in mine]
    old = json.load(open(f'{DATA}/cta_dots.json'))
    old_dates = [r['dt'] for r in old['rows'] if r['window'] != '2023+ start only']
    v1 = [d['dt'] for d in dots_for('v1')]
    rep = {'daily_check': {'n': len(diffs), 'mean_abs': round(st.mean(diffs), 3), 'max_abs': max(diffs)},
           'v1_reproduces_stored_dots': v1 == old_dates, 'v1_only': sorted(set(v1) - set(old_dates)), 'stored_only': sorted(set(old_dates) - set(v1))}
    # 2) v2 rebuild
    v2 = enrich(dots_for('v2'))
    start_only = [r for r in old['rows'] if r['window'] == '2023+ start only']
    for r in start_only: r['inCarson'] = '2023-01-03'
    new_rows = sorted([r for r in v2 if r['dt'] < '2023-01-03'] + start_only + [r for r in v2 if r['dt'] >= '2023-01-03'], key=lambda r: (r['dt'], r['window'] != '2023+ start only'))
    # keep the pre-2023 dot that precedes the start-only row in date order (2022-12-15 sits before 2023-01-03)
    rep['v2_n'] = len(v2); rep['removed'] = sorted(set(old_dates) - {r['dt'] for r in v2}); rep['added'] = sorted({r['dt'] for r in v2} - set(old_dates))
    rep['since2023'] = [(r['dt'], r['inCarson']) for r in v2 if r['dt'] >= '2023-01-01']
    # zone re-entries in 2023+ that get no dot (Carson leaves these unmarked too)
    dset = {r['dt'] for r in v2}; re_ = []
    for i in range(1, len(ser)):
        if ser[i]['dt'] >= '2023-01-01' and ser[i]['expo'] <= -4 and ser[i - 1]['expo'] > -4 and ser[i]['dt'] not in dset: re_.append(ser[i]['dt'])
    rep['undotted_reentries_2023plus'] = re_
    old['rows'] = new_rows
    json.dump(old, open(f'{OUT}/cta_dots.json', 'w'), ensure_ascii=False)
    json.dump(rep, open(f'{OUT}/rebuild_report.json', 'w'), indent=1)
    print(json.dumps(rep, indent=1))
