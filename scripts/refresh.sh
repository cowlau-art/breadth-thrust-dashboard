#!/usr/bin/env bash
# usage: bash refresh.sh <file holding script B's output> [OUT_DIR]
# Extracts the pull, updates the dataset files in a scratch copy of the kit, appends a log line, and writes
# everything to OUT_DIR (default: <kit>/out) for publishing and for saving back as the next refresh's inputs.
set -euo pipefail
KIT="$(cd "$(dirname "$0")/.." && pwd)"; W="$(mktemp -d)"; O="${2:-$KIT/out}"
mkdir -p "$O/data" && cp -r "$KIT/scripts" "$KIT/data" "$W/" && cd "$W"
python3 scripts/extract.py "$1" pull.json >/dev/null
python3 - <<'PY'
import json; p = json.load(open('pull.json'))
print(f"pull: {p['stocks']} stocks, {len(p['failed'])} failed, last session {p['rows'][-1][0]}")
assert p['stocks'] >= 1400, 'too few stocks downloaded: do not publish'
PY
python3 scripts/update.py data pull.json out >/dev/null
cp out/* "$O/data/"
python3 - "$KIT/log.md" "$O/log.md" <<'PY'
import json, sys, datetime as D
r = json.load(open('out/report.json')); src, dst = sys.argv[1], sys.argv[2]
try: log = open(src).read()
except FileNotFoundError: log = '# Refresh log\n\n'
now = D.datetime.now(D.timezone(D.timedelta(hours=-8))).strftime('%Y-%m-%d %H:%M PT')
line = f"- {now} · through {r['last_session']} · added {', '.join(r['sessions_added']) or 'none'} · new: {'; '.join(r['new_signals']) or 'none'}\n"
open(dst, 'w').write(log.rstrip('\n') + '\n' + line)
L = r['latest']; c = r['cta_now']
print(json.dumps({'last_session': r['last_session'], 'sessions_added': r['sessions_added'], 'verdict': r['verdict'], 'flips': r['flips'],
  'new_signals': r['new_signals'], 'closest_triggers': r['closest_triggers'],
  'zweig_ema': L['zbt'], 'rasi': L['rasi'], 'vix_vix3m': L['vts'], 'cta_exposure': c['expo'], 'stocks': r['stocks'], 'notes': r['notes']}, ensure_ascii=False, indent=1))
PY
echo "Updated dataset files are in $O/data"
