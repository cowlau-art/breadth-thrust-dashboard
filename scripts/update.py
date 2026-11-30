#!/usr/bin/env python3
"""Breadth dashboard refresh: merge a fresh Yahoo/FRED pull into the stored datasets.

usage: python3 update.py DATA_DIR PULL_JSON OUT_DIR [--check]
PULL_JSON is the string returned by 5_yahoo_result.js (Yahoo bars + the FRED series carried in window.name).

DATA_DIR holds the current dataset files (daily_full.csv, signals_full.json, sigstats_full.json,
cta_daily.json, cta_dots.json, cta_stats.json, cta_now.json, liq.json, vixeps.json, vixrule.json).
Writes updated copies to OUT_DIR plus report.json. History before the last stored session is never
rewritten; the last stored session is recomputed (in case it was stored mid-day) and new sessions are
appended. --check recomputes the last 30 stored sessions and reports how closely they match.
"""
import csv, json, math, os, sys, statistics as st, datetime as D

DATA, YJ, OUT = sys.argv[1:4]
CHECK = '--check' in sys.argv
os.makedirs(OUT, exist_ok=True)
def jload(name): return json.load(open(os.path.join(DATA, name)))
def jsave(name, obj): json.dump(obj, open(os.path.join(OUT, name), 'w'), ensure_ascii=False)
def rnd(v, k): return None if v is None else round(v, k)
REPORT = {'notes': []}

# ---------------------------------------------------------------- inputs
COLS = None; rows = []
with open(os.path.join(DATA, 'daily_full.csv')) as f:
    rd = csv.reader(f); COLS = next(rd)
    for p in rd:
        o = {}
        for k, v in zip(COLS, p): o[k] = v if k == 'dt' else (None if v == '' else float(v))
        rows.append(o)
Y = json.load(open(YJ)); F = Y['fred']
R = [dict(zip(Y['cols'], r)) for r in Y['rows']]           # raw breadth counts, last 400 sessions
for i, r in enumerate(R):
    for k, arr in Y['idx'].items(): r['_' + k] = arr[i]
ydates = [r['dt'] for r in R]
last_dt = rows[-1]['dt']
if last_dt not in ydates: sys.exit(f'ERROR: last stored session {last_dt} is not in the Yahoo pull ({ydates[0]}..{ydates[-1]}).')

# ---------------------------------------------------------------- breadth recompute over the Yahoo window
def ema_series(xs, a, seed=0.0):
    out, e = [], seed
    for x in xs:
        if x is None: out.append(None); continue
        e = e + a * (x - e); out.append(e)
    return out
def rana(a, d): return 1000.0 * (a - d) / (a + d) if (a + d) else 0.0
def mcc(av, dv):
    x = [rana(a, d) for a, d in zip(av, dv)]
    e10 = ema_series(x, 0.10); e05 = ema_series(x, 0.05)
    return [p - q for p, q in zip(e10, e05)]
osc = mcc([r['a'] for r in R], [r['d'] for r in R])
oscL = mcc([r['aL'] for r in R], [r['dL'] for r in R])
oscS = mcc([r['aS'] for r in R], [r['dS'] for r in R])
def ppo(arr):
    e21 = ema_series([v for v in arr], 2/22); e34 = ema_series([v for v in arr], 2/35)
    # seed EMAs at the first value rather than 0
    first = next((v for v in arr if v is not None), None)
    e21 = ema_series(arr, 2/22, first); e34 = ema_series(arr, 2/35, first)
    return [None if (a is None or b is None or not b) else (a - b) / b * 100 for a, b in zip(e21, e34)]
pX = ppo([r['_xlk'] for r in R]); pS = ppo([r['_smh'] for r in R])

def yrow(j, prev_zbt):
    """Derived dashboard row for Yahoo index j, given the previous session's stored zbt."""
    r = R[j]
    def win(k, n): return [R[t][k] for t in range(max(0, j - n + 1), j + 1)]
    a5, d5 = sum(win('a', 5)), sum(win('d', 5)); u5, v5 = sum(win('uv', 5)), sum(win('dv', 5))
    a10, d10 = sum(win('a', 10)), sum(win('d', 10))
    x = r['a'] / (r['a'] + r['d']) if (r['a'] + r['d']) else 0.5
    zbt = x if prev_zbt is None else prev_zbt + 2/11 * (x - prev_zbt)
    hl = [100.0 * R[t]['nh'] / (R[t]['nh'] + R[t]['nl']) if (R[t]['nh'] + R[t]['nl']) else 50.0 for t in range(max(0, j - 9), j + 1)]
    o = {'dt': r['dt'], 'spx': rnd(r['_spx'], 1), 'n': r['n'], 'zbt': zbt, 'w5': a5 / (a5 + d5) if a5 + d5 else None,
         'wu5': u5 / (u5 + v5) if u5 + v5 else None, 'bam': a10 / d10 if d10 else None,
         'ramo': osc[j], 'oscL': oscL[j], 'oscS': oscS[j],
         'p50': 100.0 * r['a50'] / r['n50'] if r['n50'] else None, 'p200': 100.0 * r['a200'] / r['n200'] if r['n200'] else None,
         'nh': r['nh'], 'nl': r['nl'], 'hli': sum(hl) / len(hl), 'upv': 100.0 * r['uv'] / (r['uv'] + r['dv']) if r['uv'] + r['dv'] else None,
         'vix': r['_vix'], 'v3': r['_v3'], 'v9': r['_v9'], 'ewcw': r['_rsp'] / r['_spy'] if r['_rsp'] and r['_spy'] else None,
         'ndx': r['_ndx'], 'sox': r['_sox'], 'xlk': r['_xlk'], 'smh': r['_smh'], 'pxlk': pX[j], 'psmh': pS[j]}
    return o
def finish(o, prev, spx_hist):
    """Round like the stored file and add fields that need longer history."""
    s = spx_hist
    o['roc63'] = 100.0 * (s[-1] / s[-64] - 1) if len(s) > 63 else None
    o['_roc63raw'] = o['roc63']
    o['roc2'] = (o['roc63'] - prev['_roc63hist'][-21]) if o['roc63'] is not None and len(prev['_roc63hist']) >= 21 and prev['_roc63hist'][-21] is not None else None
    o['vts'] = o['vix'] / o['v3'] if o['vix'] and o['v3'] else None
    o['nhnl'] = o['nh'] - o['nl']
    out = {'dt': o['dt'], 'spx': o['spx'], 'n': o['n'], 'zbt': rnd(o['zbt'], 3), 'w5': rnd(o['w5'], 3), 'wu5': rnd(o['wu5'], 3), 'bam': rnd(o['bam'], 2),
           'ramo': round(o['ramo']), 'rasi': round(o['rasi']), 'rasiL': round(o['rasiL']), 'rasiS': round(o['rasiS']),
           'p50': rnd(o['p50'], 0), 'p200': rnd(o['p200'], 0), 'nh': o['nh'], 'nl': o['nl'], 'hli': rnd(o['hli'], 0), 'upv': rnd(o['upv'], 1),
           'vix': rnd(o['vix'], 2), 'v3': rnd(o['v3'], 2), 'v9': rnd(o['v9'], 2), 'ewcw': rnd(o['ewcw'], 4), 'roc63': rnd(o['roc63'], 1), 'roc2': rnd(o['roc2'], 1),
           'ndx': rnd(o['ndx'], 1), 'sox': rnd(o['sox'], 1), 'vts': rnd(o['vts'], 4), 'nhnl': o['nhnl'], 'xlk': rnd(o['xlk'], 2), 'smh': rnd(o['smh'], 2),
           'pxlk': rnd(o['pxlk'], 3), 'psmh': rnd(o['psmh'], 3)}
    for k in ('p50', 'p200', 'hli'):
        if out[k] is not None: out[k] = int(out[k])
    return out

def rebuild_from(cut_i):
    """Rows 0..cut_i-1 stay as stored; rows from cut_i on are rebuilt from the Yahoo pull."""
    base = rows[:cut_i]; anchor = base[-1]
    j0 = ydates.index(rows[cut_i]['dt']) if cut_i < len(rows) else ydates.index(anchor['dt']) + 1
    rasi, rasiL, rasiS, z = anchor['rasi'], anchor['rasiL'], anchor['rasiS'], anchor['zbt']
    spx_hist = [r['spx'] for r in base if r['spx'] is not None]
    rocs = [r['roc63'] for r in base]
    new = []
    for j in range(j0, len(R)):
        o = yrow(j, z); z = o['zbt']
        rasi += o['ramo']; rasiL += o['oscL']; rasiS += o['oscS']
        o['rasi'], o['rasiL'], o['rasiS'] = rasi, rasiL, rasiS
        spx_hist.append(R[j]['_spx'])
        fo = finish(o, {'_roc63hist': rocs}, spx_hist); rocs.append(fo['roc63'] if o['_roc63raw'] is None else o['_roc63raw'])
        new.append(fo)
    return new

if CHECK:
    k = 30; cut = len(rows) - k
    reb = rebuild_from(cut)
    diffs = {}
    for a, b in zip(rows[cut:], reb):
        for c in COLS[1:]:
            x, y = a.get(c), b.get(c)
            if x is None or y is None: continue
            diffs.setdefault(c, []).append(abs(x - y))
    REPORT['check'] = {c: {'mean_abs_diff': round(st.mean(v), 4), 'max_abs_diff': round(max(v), 4)} for c, v in diffs.items()}
    REPORT['check_last'] = {'stored': {c: rows[-1][c] for c in COLS}, 'rebuilt': reb[-1]}

cut = len(rows) - 1          # recompute the last stored session, append everything after it
new = rebuild_from(cut)
rows = rows[:cut] + new
REPORT['sessions_added'] = [r['dt'] for r in new[1:]]
REPORT['last_session'] = rows[-1]['dt']
REPORT['stocks'] = Y['stocks']; REPORT['failed_tickers'] = len(Y['failed'])
if Y['stocks'] < 1400: REPORT['notes'].append(f"Only {Y['stocks']} stocks downloaded; breadth for new sessions is thin.")
with open(os.path.join(OUT, 'daily_full.csv'), 'w', newline='') as f:
    w = csv.writer(f); w.writerow(COLS)
    for r in rows:
        line = []
        for c in COLS:
            v = r.get(c)
            if v is None: line.append('')
            elif c == 'dt': line.append(v)
            elif isinstance(v, float) and v.is_integer() and c not in ('spx','ndx','sox','xlk','smh','vix','v3','v9'): line.append(str(int(v)))
            else: line.append(str(v))
        w.writerow(line)

# ---------------------------------------------------------------- signals
N = len(rows); IDX = {r['dt']: i for i, r in enumerate(rows)}
spx = [r['spx'] for r in rows]
def g(i, k): return rows[i].get(k)
def fwd(arr, i, h): return round((arr[i + h] / arr[i] - 1) * 100, 1) if i + h < len(arr) and arr[i] and arr[i + h] else None
def ddw(arr, i, need=5):
    if i + need >= len(arr): return None
    w = [x for x in arr[i + 1:i + 64] if x is not None]
    return round((min(w) / arr[i] - 1) * 100, 1) if w else None
def cross(i, k, th, above=True):
    a, b = g(i, k), g(i - 1, k)
    if a is None: return False
    return (a > th and not (b is not None and b > th)) if above else (a < th and not (b is not None and b < th))
def spt(i): return spx[i] / spx[i - 5] - 1 if i >= 5 else None
def hi252(i): return i >= 252 and spx[i] >= max(spx[i - 252:i])
def nhp(i): return g(i, 'nh') / g(i, 'n') * 100 if g(i, 'nh') is not None and g(i, 'n') else None
def nlp(i): return g(i, 'nl') / g(i, 'n') * 100 if g(i, 'nl') is not None and g(i, 'n') else None
def zbt_c(i): return cross(i, 'zbt', 0.615) and any((g(k, 'zbt') or 1) < 0.40 for k in range(max(0, i - 10), i + 1))
def lowry(i):
    u, p = g(i, 'upv'), g(i - 1, 'upv')
    if u is None: return False
    if not (u >= 90 or (u >= 80 and p and p >= 80)): return False
    return any(g(k, 'upv') is not None and g(k, 'upv') <= 10 for k in range(max(0, i - 20), i))
def rasibull(i): return cross(i, 'rasi', 500) and any(g(k, 'rasi') < -500 for k in range(max(0, i - 250), i))
def rasifail(i):
    lo = None
    for k in range(i, max(-1, i - 251), -1):
        if g(k, 'rasi') < -500: lo = k; break
    if lo is None: return False
    pk = max(g(x, 'rasi') for x in range(lo, i + 1))
    return 0 <= pk < 500 and g(i, 'rasi') <= pk - 150 and g(i - 1, 'rasi') > pk - 150
def ho(i):
    a, b = nhp(i), nlp(i)
    return a is not None and b is not None and a >= 2.2 and b >= 2.2 and i >= 50 and spx[i] > spx[i - 50] and g(i, 'ramo') < 0 and g(i, 'nh') <= 2 * g(i, 'nl')
def hoc(i): return ho(i) and any(ho(k) for k in range(max(0, i - 36), i))
def vb(i):
    def r(k): return g(k, 'vix') / g(k, 'v3') if g(k, 'vix') and g(k, 'v3') else None
    a, b = r(i), r(i - 1)
    return a is not None and a >= 1 and not (b is not None and b >= 1)
def os_(key):
    def f(i):
        v = g(i, key)
        if v is None or v > -2.5: return False
        for k in range(i - 1, -1, -1):
            p = g(k, key)
            if p is None: return True
            if p > 0: return True
            if p <= -2.5: return False
        return True
    return f
f2 = lambda v: f'{v:.2f}'
SIG = {
 'ZBT': (zbt_c, lambda i: f"EMA {g(i,'zbt'):.3f}"),
 'WBT-ADT': (lambda i: cross(i, 'w5', 0.7366), lambda i: f"5d A/(A+D) {g(i,'w5'):.3f}"),
 'WBT-UDT': (lambda i: g(i, 'wu5') is not None and cross(i, 'wu5', 0.7788), lambda i: f"5d up-vol {g(i,'wu5'):.3f}"),
 'WBT-SPT': (lambda i: spt(i) is not None and spt(i) > 0.1005 and not (spt(i - 1) and spt(i - 1) > 0.1005), lambda i: f"5d S&P {spt(i)*100:+.1f}%"),
 'BAM': (lambda i: g(i, 'bam') is not None and g(i, 'bam') >= 1.97 and not (g(i - 1, 'bam') and g(i - 1, 'bam') >= 1.97), lambda i: f"10d A/D {g(i,'bam'):.2f}"),
 'LOWRY-UP': (lowry, lambda i: f"up-volume {g(i,'upv'):.1f}%"),
 'RASI+500': (rasibull, lambda i: f"RASI {g(i,'rasi'):.0f}"),
 'WBT-ADT-': (lambda i: cross(i, 'w5', 0.1905, False), lambda i: f"5d A/(A+D) {g(i,'w5'):.3f}"),
 'WBT-UDT-': (lambda i: g(i, 'wu5') is not None and cross(i, 'wu5', 0.1641, False), lambda i: f"5d up-vol {g(i,'wu5'):.3f}"),
 'RASI-FAIL': (rasifail, lambda i: f"RASI {g(i,'rasi'):.0f}"),
 'LOWRY-DN': (lambda i: g(i, 'upv') is not None and g(i, 'upv') <= 10, lambda i: f"up-volume {g(i,'upv'):.1f}%"),
 'HINDENBURG': (hoc, lambda i: f"NH {nhp(i):.1f}% / NL {nlp(i):.1f}%"),
 'NARROW': (lambda i: hi252(i) and g(i, 'p50') is not None and g(i, 'p50') < 50, lambda i: f"{g(i,'p50'):.0f}% above 50-day"),
 'TROOPS': (lambda i: hi252(i) and g(i, 'rasiS') is not None and g(i, 'rasiS') < -300, lambda i: f"mid/small RASI {g(i,'rasiS'):.0f}"),
 'VIX-BACK': (vb, lambda i: f"VIX/VIX3M {g(i,'vix')/g(i,'v3'):.2f}"),
 'XLK-OS': (os_('pxlk'), lambda i: f"XLK {g(i,'xlk'):.2f}, PPO {g(i,'pxlk'):.2f}"),
 'SMH-OS': (os_('psmh'), lambda i: f"SMH {g(i,'smh'):.2f}, PPO {g(i,'psmh'):.2f}"),
}
SD = jload('signals_full.json'); sigs = SD['rows']
known = {(s['code'], s['dt']) for s in sigs}
meta = {}
for s in sigs: meta[s['code']] = (s['name'], s['dir'])
OWN = {'XLK-OS': 'xlk', 'SMH-OS': 'smh'}
first_new = IDX[new[0]['dt']]
# drop any stored signal on/after the recomputed session (it gets re-evaluated), except weekly VIX-TERM (rebuilt below)
sigs = [s for s in sigs if s['code'] != 'VIX-TERM' and IDX.get(s['dt'], -1) < first_new]
lastfire = {}
for s in sigs:
    if s['dt'] in IDX: lastfire[s['code']] = max(lastfire.get(s['code'], -1), IDX[s['dt']])
added = []
for code, (cond, det) in SIG.items():
    if code not in meta: continue
    for i in range(max(first_new, 260), N):
        try: ok = cond(i)
        except (TypeError, ZeroDivisionError): ok = False
        if ok and (code in OWN or i - lastfire.get(code, -10**9) >= 30):
            lastfire[code] = i
            s = {'code': code, 'name': meta[code][0], 'dir': meta[code][1], 'dt': rows[i]['dt'], 'spx': spx[i], 'detail': det(i), 'era': '2000+'}
            sigs.append(s); added.append(s)
# weekly VIX/VIX3M spike-unwind signal, rebuilt each run from the weekly closes
W = []
for i, r in enumerate(rows):
    if r['vix'] is None or r['v3'] is None: continue
    wk = D.date.fromisoformat(r['dt']).isocalendar()[:2]
    v = r['vix'] / r['v3']
    if W and W[-1]['wk'] == wk: W[-1] = {'wk': wk, 'dt': r['dt'], 'i': i, 'v': v}
    else: W.append({'wk': wk, 'dt': r['dt'], 'i': i, 'v': v})
armed = None
fmt = lambda d: D.date.fromisoformat(d).strftime('%b %-d, %Y')
vt_name, vt_dir = meta.get('VIX-TERM', ('VIX/VIX3M spike unwinds (weekly)', '▲ Bullish'))
for w in W:
    if w['v'] > 1.13:
        if not armed or w['v'] >= armed['v']: armed = w
        continue
    if armed and w['v'] <= 1.0:
        s = {'code': 'VIX-TERM', 'name': vt_name, 'dir': vt_dir, 'dt': w['dt'], 'spx': spx[w['i']],
             'detail': f"weekly peak {armed['v']:.2f} ({fmt(armed['dt'])}) → {w['v']:.2f}", 'era': '2000+'}
        sigs.append(s)
        if w['i'] >= first_new: added.append(s)
        armed = None
# forward results: fill / refresh every signal whose windows were still open
for s in sigs:
    i = IDX.get(s['dt'])
    if i is None: continue
    if i + 252 >= N - 1 or any(s.get(k) is None for k in ('f1', 'f3', 'f6', 'f12', 'dd63')):
        s['f1'], s['f3'], s['f6'], s['f12'] = fwd(spx, i, 21), fwd(spx, i, 63), fwd(spx, i, 126), fwd(spx, i, 252)
        s['dd63'] = ddw(spx, i)
        if s['code'] in OWN:
            arr = [r[OWN[s['code']]] for r in rows]
            s['own1'], s['own3'], s['own12'], s['ownDD'] = fwd(arr, i, 21), fwd(arr, i, 63), fwd(arr, i, 252), ddw(arr, i, 6)
    for k in ('f1', 'f3', 'f6', 'f12', 'dd63'): s.setdefault(k, None)
order = ['code', 'name', 'dir', 'dt', 'spx', 'f1', 'f3', 'f6', 'f12', 'dd63', 'own1', 'own3', 'own12', 'ownDD', 'detail', 'era']
sigs = [{k: s[k] for k in order if k in s} for s in sigs]
sigs.sort(key=lambda s: (s['dt'], s['code']))
SD['rows'] = sigs; jsave('signals_full.json', SD)
REPORT['new_signals'] = [f"{s['dir']} {s['name']} · {s['dt']}" for s in added if (s['code'], s['dt']) not in known]

def summ(xs):
    o = {'n': len(xs)}
    for k in ('f1', 'f3', 'f6', 'f12'):
        v = [x[k] for x in xs if x.get(k) is not None]
        o[k] = round(st.mean(v), 1) if v else None; o[k + 'w'] = round(100 * sum(1 for y in v if y > 0) / len(v)) if v else None
    v = [x['dd63'] for x in xs if x.get('dd63') is not None]
    o['dd'] = round(st.mean(v), 1) if v else None; o['dd10'] = round(100 * sum(1 for y in v if y <= -10) / len(v)) if v else None
    return o
SS = jload('sigstats_full.json'); stats = []
for r in SS['rows']:
    if r['code'] == 'BASE':
        base = [{'f1': fwd(spx, i, 21), 'f3': fwd(spx, i, 63), 'f6': fwd(spx, i, 126), 'f12': fwd(spx, i, 252), 'dd63': ddw(spx, i)} for i in range(260, N)]
        stats.append({**r, **summ(base), 'n': None, 'n2000': None})
    else:
        xs = [s for s in sigs if s['code'] == r['code']]
        stats.append({**r, **summ(xs), 'n2000': sum(1 for s in xs if s['dt'] >= '2000')})
SS['rows'] = stats; jsave('sigstats_full.json', SS)

# ---------------------------------------------------------------- VIX backwardation rule and episodes
vi = [i for i, r in enumerate(rows) if r['vix'] and r['v3']]
start = vi[0]
eq, bh, out_days, exits, peak, mdd, bpk, bmdd, inside = 1.0, 1.0, 0, 0, 1.0, 0.0, 1.0, 0.0, True
for i in range(start + 1, N):
    ret = spx[i] / spx[i - 1] - 1
    prev_back = rows[i - 1]['vix'] and rows[i - 1]['v3'] and rows[i - 1]['vix'] / rows[i - 1]['v3'] >= 1
    if inside and prev_back: inside = False; exits += 1
    elif not inside and not prev_back: inside = True
    if inside: eq *= 1 + ret
    else: out_days += 1
    bh *= 1 + ret
    peak = max(peak, eq); mdd = min(mdd, eq / peak - 1); bpk = max(bpk, bh); bmdd = min(bmdd, bh / bpk - 1)
yrs = (D.date.fromisoformat(rows[-1]['dt']) - D.date.fromisoformat(rows[start]['dt'])).days / 365.25
VR = jload('vixrule.json')
VR['rows'] = [{**VR['rows'][0], 'from': rows[start]['dt'], 'cagr': round(eq ** (1 / yrs) - 1, 4), 'bhCagr': round(bh ** (1 / yrs) - 1, 4),
               'mdd': round(mdd, 4), 'bhMdd': round(bmdd, 4), 'pctOut': round(out_days / (N - start - 1), 2), 'episodes': exits}]
jsave('vixrule.json', VR)
eps, cur = [], None
for i in vi:
    back = rows[i]['vix'] / rows[i]['v3'] >= 1
    if back and cur is None: cur = {'s': i, 'lo': spx[i]}
    if back and cur: cur['lo'] = min(cur['lo'], spx[i])
    if not back and cur is not None:
        if i - cur['s'] >= 3: eps.append({'start': rows[cur['s']]['dt'], 'end': rows[i]['dt'], 'len': i - cur['s'], 'spxChg': round(spx[i] / spx[cur['s']] - 1, 4), 'maxDD': round(cur['lo'] / spx[cur['s']] - 1, 4)})
        cur = None
if cur is not None and N - 1 - cur['s'] + 1 >= 3:
    eps.append({'start': rows[cur['s']]['dt'], 'end': None, 'len': N - cur['s'], 'spxChg': round(spx[-1] / spx[cur['s']] - 1, 4), 'maxDD': round(cur['lo'] / spx[cur['s']] - 1, 4)})
VE = jload('vixeps.json'); VE['rows'] = eps; jsave('vixeps.json', VE)

# ---------------------------------------------------------------- Carson CTA replica
CW = {'spx': 44, 'mid': 2.5, 'ndx': 25, 'rut': 2.5, 'efa': 19, 'eem': 7}; HZ = [10, 20, 60, 120, 250]
cd = Y['ctaDates']; C = Y['cta']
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
    num = den = 0; per = {}
    for k, w in CW.items():
        if k not in C: continue
        s = trend(C[k], t)
        if s is None: continue
        per[k] = s; num += w * s; den += w
    return (100 * num / den if den else None), per
CTD = jload('cta_daily.json'); cdr = CTD['rows']; cdates = {r['dt'] for r in cdr}
if CHECK:
    pos = {d: i for i, d in enumerate(cd)}; diffs = []
    for r in cdr[-250:]:
        t = pos.get(r['dt'])
        if t is None: continue
        e, _ = expo_at(t)
        if e is not None: diffs.append(abs(e - r['expo']))
    REPORT['check_cta'] = {'n': len(diffs), 'mean_abs_diff': round(st.mean(diffs), 2) if diffs else None, 'max_abs_diff': round(max(diffs), 2) if diffs else None}
lastc = cdr[-1]['dt']
cdr = [r for r in cdr if r['dt'] < lastc]
for t, d in enumerate(cd):
    if d < lastc: continue
    e, per = expo_at(t)
    if e is None: continue
    a = C.get('acwi', [None] * len(cd))[t]
    cdr.append({'dt': d, 'expo': round(e, 1), 'spx': round(C['spx'][t], 1), 'acwi': None if a is None else round(a, 2)})
    lastper = (d, e, per)
CTD['rows'] = cdr; jsave('cta_daily.json', CTD)
d_now, e_now, per = lastper
since23 = [r['expo'] for r in cdr if r['dt'] >= '2023-01-01']
CN = jload('cta_now.json')
CN['rows'] = [{'dt': d_now, 'expo': round(e_now, 1), 'pct23': round(100 * sum(1 for v in since23 if v <= round(e_now, 1)) / len(since23), 1),
               'spx500': round(per.get('spx', 0) * 100), 'sp400': round(per.get('mid', 0) * 100), 'ndx': round(per.get('ndx', 0) * 100),
               'rut': round(per.get('rut', 0) * 100), 'efa': round(per.get('efa', 0) * 100), 'eem': round(per.get('eem', 0) * 100)}]
jsave('cta_now.json', CN)
# dots: continue the state machine. A dot is a close that crosses down to <= -4% after the model has re-armed
# (exposure back above +10% since the last dot) and at least 20 sessions after the last dot. Rule set 2026-11-29 from
# Carson's chart: his marked entries came 29+ sessions apart after recoveries to >= +21%; unmarked re-entries came
# within 15 sessions after recoveries of <= +6%. (Before 2026-11-29: any close <= -4% once re-armed, 10+ sessions apart.)
DT = jload('cta_dots.json'); dots = DT['rows']
ci = {r['dt']: i for i, r in enumerate(cdr)}
last = dots[-1]; armed = last.get('rearmDt') is not None
for r in cdr:
    if r['dt'] <= last['dt']: continue
    if not armed and r['expo'] > 10:
        armed = True; last['rearmDt'] = r['dt']
    elif armed and r['expo'] <= -4 and ci[r['dt']] > 0 and cdr[ci[r['dt']] - 1]['expo'] > -4 and ci[r['dt']] - ci.get(last['dt'], -999) >= 20:
        i = IDX.get(r['dt'])
        reg = 'Uptrend' if i is not None and i >= 200 and spx[i] > st.mean(spx[i - 199:i + 1]) else 'Downtrend'
        last = {'dt': r['dt'], 'expo': r['expo'], 'acwi': r['acwi'], 'spx': round(r['spx']), 'troughDt': r['dt'], 'troughExpo': round(r['expo']),
                'rearmDt': None, 'f1': None, 'f3': None, 'f6': None, 'f12': None, 'ddNext63': None, 'daysToLow': None, 'lowDt': None,
                'inCarson': '', 'regime': reg, 'window': '2023+'}
        dots.append(last); armed = False
        REPORT['new_signals'].append(f"● Carson CTA extreme-short dot · {r['dt']}")
for dtt in dots:
    i = IDX.get(dtt['dt'])
    if i is None or i + 252 < N - 1 and dtt.get('f12') is not None: continue
    dtt['f1'], dtt['f3'], dtt['f6'], dtt['f12'] = fwd(spx, i, 21), fwd(spx, i, 63), fwd(spx, i, 126), fwd(spx, i, 252)
    w = spx[i:i + 64]; m = min(range(len(w)), key=lambda k: w[k])
    dtt['ddNext63'] = round((w[m] / spx[i] - 1) * 100, 1); dtt['daysToLow'] = m; dtt['lowDt'] = rows[i + m]['dt']
    if dtt['dt'] in ci:
        endd = dtt.get('rearmDt') or cdr[-1]['dt']
        seg = [r for r in cdr if dtt['dt'] <= r['dt'] <= endd]
        lo = min(seg, key=lambda r: r['expo']); dtt['troughDt'] = lo['dt']; dtt['troughExpo'] = round(lo['expo'])
jsave('cta_dots.json', DT)
CS = jload('cta_stats.json')
def cst(xs):
    o = {'n': len(xs)}
    for k in ('f1', 'f3', 'f12'):
        v = [x[k] for x in xs if x.get(k) is not None]
        o[k] = round(st.mean(v), 1) if v else None; o[k + 'w'] = round(100 * sum(1 for y in v if y > 0) / len(v)) if v else None
    v = [x['ddNext63'] for x in xs if x.get('ddNext63') is not None]; o['dd'] = round(st.mean(v), 1) if v else None
    v = [x['daysToLow'] for x in xs if x.get('daysToLow') is not None]; o['dtl'] = round(st.median(v)) if v else None
    return o
full = [d for d in dots if d['window'] != '2023+ start only']
grp = {'All dots since 2000': full, 'S&P above 200-day at dot': [d for d in full if d['regime'] == 'Uptrend'],
       'S&P below 200-day at dot': [d for d in full if d['regime'] == 'Downtrend'], 'Since 2023 (Carson window)': [d for d in dots if d['window'] == '2023+']}
i0 = next(i for i, r in enumerate(rows) if r['dt'] >= '2000-01-01')
newcs = []
for r in CS['rows']:
    if r['group'] in grp: newcs.append({**r, **cst(grp[r['group']])})
    else:
        b = cst([{'f1': fwd(spx, i, 21), 'f3': fwd(spx, i, 63), 'f12': fwd(spx, i, 252)} for i in range(i0, N)])
        newcs.append({**r, **{k: b[k] for k in ('f1', 'f1w', 'f3', 'f3w', 'f12', 'f12w')}})
CS['rows'] = newcs; jsave('cta_stats.json', CS)

# ---------------------------------------------------------------- FRED liquidity (weekly, Wednesdays, since 2024)
def series(k): return [(d, v) for d, v in F[k]]
def at(s, d):
    v = None
    for x, y in s:
        if x <= d: v = y
        else: break
    return v
W_ = series('WALCL'); T_ = dict(series('WTREGEN')); RR = series('RRPONTSYD'); HY = series('BAMLH0A0HYM2'); NF = series('NFCI')
liq = []
for d, w in W_:
    if d < '2024-01-01': continue
    tga = T_.get(d); rrp = at(RR, d) or 0.0
    if tga is None: continue
    nl = round(w / 1e3 - tga / 1e3 - rrp)
    liq.append({'dt': d, 'netliq': float(nl), 'walcl': float(round(w / 1e3)), 'tga': float(round(tga / 1e3)), 'rrp': float(round(rrp)),
                'hy': at(HY, d), 'nfci': at(NF, d), 'chg13': None})
for i in range(13, len(liq)): liq[i]['chg13'] = liq[i]['netliq'] - liq[i - 13]['netliq']
if CHECK:
    old = {r['dt']: r for r in jload('liq.json')['rows']}
    REPORT['check_liq'] = [(r['dt'], r['netliq'], old[r['dt']]['netliq'], r['hy'], old[r['dt']]['hy']) for r in liq[-4:] if r['dt'] in old]
LQ = jload('liq.json'); LQ['rows'] = liq; jsave('liq.json', LQ)

# ---------------------------------------------------------------- digest: each gauge's call, flips, history, next triggers
# Mirrors the dashboard's gauge rules (app.js chip()) so the page and the push message read the same verdict.
def now_at(n):
    """The page's 'now' readings using only the first n sessions."""
    d = rows; r = d[n - 1]
    low = next((k for k in range(n - 1, max(0, n - 11) - 1, -1) if d[k]['zbt'] is not None and d[k]['zbt'] < 0.40), -1)
    fired = None
    for k in range(max(1, n - 10), n):
        if d[k]['zbt'] > 0.615 and d[k - 1]['zbt'] <= 0.615 and any(d[j]['zbt'] < 0.40 for j in range(max(0, k - 10), k + 1)): fired = d[k]['dt']
    left = low + 10 - (n - 1) if low >= 0 else None
    need = None
    if left and left > 0:
        q = (9 / 11) ** left; need = (0.615 - r['zbt'] * q) / (1 - q)
    dn90 = next((d[k]['dt'] for k in range(n - 1, max(0, n - 20) - 1, -1) if d[k]['upv'] is not None and d[k]['upv'] <= 10), None)
    rasi10 = r['rasi'] - d[n - 11]['rasi']; acc = rasi10 - (d[n - 11]['rasi'] - d[n - 21]['rasi'])
    ew63 = (r['ewcw'] / d[n - 64]['ewcw'] - 1) * 100 if r['ewcw'] and d[n - 64]['ewcw'] else None
    rmin = min(x['ramo'] for x in d[n - 10:n])
    lo = next((k for k in range(n - 1, max(0, n - 251) - 1, -1) if d[k]['rasi'] < -500), -1)
    pk = max(x['rasi'] for x in d[lo:n]) if lo >= 0 else None
    fail = pk is not None and 0 <= pk < 500 and r['rasi'] <= pk - 150
    return dict(r, zbtFired=fired, zbtLeft=left, zbtNeed=need, zbtLowDate=d[low]['dt'] if low >= 0 else None, dn90=dn90, rasi10=rasi10,
                rasiAcc=acc, ew63=ew63, ramoMin10=rmin, rasiLo=d[lo]['dt'] if lo >= 0 else None, rasiPk=pk, rasiFail=fail, i=n - 1)
def weekly_upto(n):
    out = []
    for r in rows[:n]:
        if r['vts'] is None: continue
        wk = D.date.fromisoformat(r['dt']).isocalendar()[:2]
        if out and out[-1][0] == wk: out[-1] = (wk, r['dt'], r['vts'])
        else: out.append((wk, r['dt'], r['vts']))
    armed = fired = None
    for w in out:
        if w[2] > 1.13:
            if not armed or w[2] > armed[2]: armed = w
        elif armed and w[2] <= 1.0: fired = (armed, w); armed = None
    return out, armed, fired
LIQ_ROWS = liq; CTA_ROWS = cdr
def asof(rs, dt):
    v = None
    for x in rs:
        if x['dt'] <= dt: v = x
        else: break
    return v
def calls(n):
    r = now_at(n); f3 = lambda v: f'{v:.3f}'
    v = []
    def add(label, href, cls, txt): v.append({'label': label, 'href': href, 'cls': cls, 'txt': txt})
    add('Zweig thrust', '#t-zbt', *(('ok', 'Thrust fired ' + r['zbtFired']) if r['zbtFired'] else ('warn', f"Armed · {r['zbtLeft']} sessions left") if (r['zbtLeft'] or 0) > 0 else ('', 'No thrust')))
    add('Whaley ADT', '#t-wadt', *(('ok', 'Thrust') if r['w5'] > 0.7366 else ('ok', 'Capitulation (contrarian, 6–12M)') if r['w5'] < 0.1905 else ('', 'Needs +' + f3(0.7366 - r['w5']) + ' to thrust')))
    add('Whaley UDT', '#t-wudt', *(('ok', 'Thrust') if r['wu5'] > 0.7788 else ('ok', 'Capitulation (contrarian, 6–12M)') if r['wu5'] < 0.1641 else ('', 'Needs +' + f3(0.7788 - r['wu5']) + ' to thrust')))
    add('Deemer', '#t-bam', *(('ok', 'Breakaway') if r['bam'] >= 1.97 else ('', 'Below 1.97')))
    add('Lowry 90%', '#t-upv', *(('ok', '90% up after 90% down') if r['upv'] >= 90 and r['dn90'] else ('bad', f"90% down day {r['dn90']}; no 90% up day yet") if r['dn90'] else ('ok', '90% up day') if r['upv'] >= 90 else ('', 'No 90% day')))
    add('McClellan osc.', '#t-ramo', *(('ok', 'Thrust (−50 → +50)') if r['ramo'] > 50 and r['ramoMin10'] < -50 else ('ok', 'Strong') if r['ramo'] > 50 else ('warn', 'Oversold (weak, bounce-prone)') if r['ramo'] < -50 else ('', 'Positive' if r['ramo'] > 0 else 'Negative')))
    add('Summation', '#t-rasi', *(('bad', f"+500 failure: rally topped at {r['rasiPk']:+.0f} and rolled over") if r['rasiFail'] else ('ok', 'Above +500') if r['rasi'] > 500 else ('warn', 'Below −500 (washed out)') if r['rasi'] < -500 else ('', 'Rising, below +500' if r['rasi10'] > 0 else 'Falling')))
    add('VIX term', '#t-vix', *(('bad', 'Backwardation') if r['vts'] >= 1 else ('warn', 'Near flat') if r['vts'] > 0.95 else ('ok', 'Contango')))
    add('Momentum', '#d-roc', *(('ok', 'Momentum improving') if (r['roc2'] or 0) > 0 else ('bad', 'Momentum decelerating')))
    add('Breadth accel.', '#d-bracc', *(('ok', 'Breadth accelerating') if r['rasiAcc'] > 0 else ('bad', 'Breadth decelerating')))
    add('Participation', '#d-ew', *(('ok', 'Broadening') if (r['ew63'] or 0) > 0 and r['rasiS'] > r['rasiL'] else ('warn', 'Equal-weight leading, small/mid lagging') if (r['ew63'] or 0) > 0 else ('bad', 'Megacaps carrying')))
    wk, armed, fired = weekly_upto(n)
    add('VIX weekly', '#t-vtw', *(('ok', 'Spike unwound this week') if fired and fired[1] == wk[-1] else ('warn', f'Spiked to {armed[2]:.2f}; fires at ≤ 1.00') if armed else ('', 'No spike above 1.13')))
    lq = asof(LIQ_ROWS, r['dt'])
    if lq and lq.get('chg13') is not None: add('Liquidity', '#d-liq', *(('ok', 'Fed liquidity expanding') if lq['chg13'] > 0 else ('bad', 'Fed liquidity draining')))
    ct = asof(CTA_ROWS, r['dt'])
    if ct: add('CTA positioning', '#t-cta', *(('ok', 'Extreme short (contrarian bullish)') if ct['expo'] <= -4 else ('', 'Net short' if ct['expo'] < 0 else 'Net long')))
    return r, v
def tally(v):
    t = {k: sum(1 for x in v if x['cls'] == c) for k, c in (('b', 'ok'), ('w', 'warn'), ('z', ''), ('r', 'bad'))}; t['net'] = t['b'] - t['r']; return t
def verdict(t):
    n = t['net']
    return ('Internals lean bullish', 'ok') if n >= 3 else ('Internals lean bearish', 'bad') if n <= -3 else \
           ('Internals are mixed, tilting bullish', 'warn') if n > 0 else ('Internals are mixed, tilting bearish', 'warn') if n < 0 else ('Internals are split', 'warn')
WORD = {'ok': '▲ Bullish', 'warn': '◆ Setup', '': '· Neutral', 'bad': '▼ Bearish'}
rN, vN = calls(N); _, vP = calls(N - 1)
prev = {x['label']: x['cls'] for x in vP}
flips = [{'label': x['label'], 'href': x['href'], 'from': prev[x['label']], 'to': x['cls']} for x in vN if x['label'] in prev and prev[x['label']] != x['cls']]
for x in vN:
    x['was'] = prev.get(x['label'], x['cls'])
hist = []
for n in range(max(300, N - 119), N + 1):
    _, v = calls(n); t = tally(v); hist.append({'dt': rows[n - 1]['dt'], **{k: t[k] for k in ('b', 'w', 'z', 'r', 'net')}})
tN = tally(vN); vt, tone = verdict(tN)

# next triggers: how close each signal is to firing
def clamp(x): return max(0.0, min(1.0, x))
TR = []
def trig(label, href, d, status, text, prox): TR.append({'label': label, 'href': href, 'dir': d, 'status': status, 'text': text, 'prox': round(clamp(prox), 3)})
r = rN; i = N - 1
def sess_after(dt, k):
    j = IDX[dt] + k
    return rows[j]['dt'] if j < N else f'{j - (N - 1)} sessions from now'
if r['zbtFired']: trig('Zweig breadth thrust', '#t-zbt', '▲', 'fired', f"Fired {r['zbtFired']}", 1)
elif (r['zbtLeft'] or 0) > 0: trig('Zweig breadth thrust', '#t-zbt', '▲', 'armed', f"Armed since the {r['zbtLowDate']} washout: needs A/(A+D) to average {r['zbtNeed']:.3f} for the next {r['zbtLeft']} sessions (EMA {r['zbt']:.3f}, fires above 0.615)", (r['zbt'] - 0.40) / 0.215)
else: trig('Zweig breadth thrust', '#t-zbt', '▲', 'watch' if r['zbt'] < 0.47 else 'far', f"EMA {r['zbt']:.3f}: a drop below 0.40 arms it for 10 sessions", 1 - (r['zbt'] - 0.40) / 0.2)
lowry_up = next((s for s in sigs if s['code'] == 'LOWRY-UP' and r['dn90'] and s['dt'] >= r['dn90']), None)
if lowry_up: trig('Lowry 90% up day', '#t-upv', '▲', 'fired', f"Fired {lowry_up['dt']} after the {r['dn90']} 90% down day", 1)
elif r['dn90']:
    left = IDX[r['dn90']] + 20 - i
    trig('Lowry 90% up day', '#t-upv', '▲', 'armed', f"90% down day on {r['dn90']}: needs a 90% up day within {left} more sessions (today {r['upv']:.1f}% up-volume)", r['upv'] / 90)
else: trig('Lowry 90% up day', '#t-upv', '▲', 'far', 'No 90% down day in the last 20 sessions, so not in play', 0)
if r['rasiLo'] and r['rasi'] < 500:
    trig('RASI +500 confirmation', '#t-rasi', '▲', 'armed', f"Washed out below −500 on {r['rasiLo']}: {500 - r['rasi']:.0f} points below +500 (RASI {r['rasi']:+.0f}, {r['rasi10']:+.0f} in 10 days)", (r['rasi'] + 500) / 1000)
    if r['rasiFail']: trig('RASI +500 failure', '#t-rasi', '▼', 'fired', f"Failed: the rally topped at {r['rasiPk']:+.0f} and RASI is {r['rasi']:+.0f}", 1)
    elif r['rasiPk'] is not None and r['rasiPk'] >= 0:
        lvl = r['rasiPk'] - 150; trig('RASI +500 failure', '#t-rasi', '▼', 'watch', f"Rally peaked at {r['rasiPk']:+.0f}; fails if RASI drops below {lvl:+.0f} (now {r['rasi']:+.0f})", 1 - (r['rasi'] - lvl) / 300)
else: trig('RASI +500 confirmation', '#t-rasi', '▲', 'far' if r['rasi'] < 300 else 'watch', f"RASI {r['rasi']:+.0f}; needs a dip below −500 first, then a cross above +500", 0.1)
mm = r['ramoMin10'] < -50
trig('McClellan thrust', '#t-ramo', '▲', 'armed' if mm else 'far', f"Oscillator {r['ramo']:+.0f}" + (f"; was below −50 in the last 10 sessions, thrust on a close above +50" if mm else "; needs a dip below −50, then +50 within 10 sessions"), (r['ramo'] + 50) / 100 if mm else 0.05)
trig('Whaley ADT thrust', '#t-wadt', '▲', 'watch' if r['w5'] > 0.62 else 'far', f"5-day advance share {r['w5']:.3f}; thrust above 0.7366", (r['w5'] - 0.5) / 0.2366)
trig('Deemer breakaway', '#t-bam', '▲', 'watch' if r['bam'] > 1.5 else 'far', f"10-day advances ÷ declines {r['bam']:.2f}; fires at 1.97", (r['bam'] - 1) / 0.97)
trig('VIX backwardation (Zee exit)', '#t-vix', '▼', 'fired' if r['vts'] >= 1 else 'watch' if r['vts'] > 0.95 else 'far', f"VIX/VIX3M {r['vts']:.4f}; risk-off at 1.0000 or above", (r['vts'] - 0.85) / 0.15)
wk, armed, fired = weekly_upto(N)
if fired and fired[1] == wk[-1]: trig('VIX/VIX3M spike unwinds', '#t-vtw', '▲', 'fired', f"Fired this week: peak {fired[0][2]:.2f} ({fired[0][1]}) back to {fired[1][2]:.4f}. Confirmed once the week's last session closes at or below 1.00", 1)
elif armed: trig('VIX/VIX3M spike unwinds', '#t-vtw', '▲', 'armed', f"Spiked to {armed[2]:.2f} ({armed[1]}); fires on a weekly close at or below 1.00 (now {wk[-1][2]:.4f})", 1 - (wk[-1][2] - 1) / 0.2)
else: trig('VIX/VIX3M spike unwinds', '#t-vtw', '▲', 'far', f"No weekly close above 1.13 to unwind (now {wk[-1][2]:.2f})", 0)
ld = DT['rows'][-1]; ce = cdr[-1]['expo']
if ld.get('rearmDt') is None: trig('Carson CTA dot', '#t-cta', '▲', 'fired' if IDX.get(ld['dt'], 0) >= N - 21 else 'far', f"Last dot {ld['dt']}; re-arms once exposure is back above +10% (now {ce:+.1f}%)", 1 if IDX.get(ld['dt'], 0) >= N - 21 else 0)
else: trig('Carson CTA dot', '#t-cta', '▲', 'watch' if ce < 5 else 'far', f"Exposure {ce:+.1f}%; a dot prints when it crosses down to −4% or below, 20+ sessions after the last dot", 1 - (ce + 4) / 30)
for key, nm, code in (('pxlk', 'XLK oversold', 'XLK-OS'), ('psmh', 'SMH oversold', 'SMH-OS')):
    p = r[key]; last = next((s for s in reversed(sigs) if s['code'] == code), None)
    since_pos = next((k for k in range(N - 1, -1, -1) if rows[k][key] is not None and rows[k][key] > 0), None)
    if last and since_pos is not None and IDX.get(last['dt'], -1) > since_pos:
        trig(nm + ' (PPO 21,34)', '#lab', '▲', 'fired', f"Fired {last['dt']}; PPO now {p:.2f}, re-arms once back above 0", 1 if IDX[last['dt']] >= N - 10 else 0.6)
    else: trig(nm + ' (PPO 21,34)', '#lab', '▲', 'watch' if p < -1 else 'far', f"PPO {p:.2f}; oversold at −2.50 or below", (2 - p) / 4.5)
import re
def nice_dates(t, ref=rN['dt'][:4]):
    def f(m):
        d = D.date.fromisoformat(m.group(0)); return d.strftime('%b %-d') + ('' if str(d.year) == ref else d.strftime(', %Y'))
    return re.sub(r'\d{4}-\d{2}-\d{2}', f, t)
for t in TR: t['text'] = nice_dates(t['text'])
for x in vN: x['txt'] = nice_dates(x['txt'])
ORDER = {'fired': 0, 'armed': 1, 'watch': 2, 'far': 3}
TR.sort(key=lambda t: (ORDER[t['status']], -t['prox']))
digest = {'dt': rN['dt'], 'verdict': vt, 'tone': tone, **{k: tN[k] for k in ('b', 'w', 'z', 'r', 'net')}, 'votes': vN, 'flips': flips, 'history': hist, 'triggers': TR}
json.dump({'rows': [digest], 'meta': {'note': 'One row: the latest gauge calls, flips vs the prior session, the last 120 sessions of vote tallies, and how close each signal is to firing.'}},
          open(os.path.join(OUT, 'digest.json'), 'w'), ensure_ascii=False)
REPORT['verdict'] = f"{vt} ({tN['b']} bullish · {tN['w']} setup · {tN['z']} neutral · {tN['r']} bearish)"
REPORT['flips'] = [f"{f['label']}: {WORD[f['from']]} → {WORD[f['to']]}" for f in flips]
REPORT['closest_triggers'] = [f"{t['dir']} {t['label']}: {t['text']}" for t in sorted([t for t in TR if t['status'] in ('armed', 'watch')], key=lambda t: -t['prox'])][:3]

REPORT['latest'] = {k: rows[-1][k] for k in ('dt', 'spx', 'zbt', 'rasi', 'vts')}
REPORT['cta_now'] = CN['rows'][0]
json.dump(REPORT, open(os.path.join(OUT, 'report.json'), 'w'), indent=1, ensure_ascii=False)
print(json.dumps(REPORT, indent=1, ensure_ascii=False)[:6000])
