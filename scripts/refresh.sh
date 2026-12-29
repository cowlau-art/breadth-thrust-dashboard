#!/usr/bin/env bash
# usage: bash refresh.sh <file holding script B's output> [OUT_DIR]
# Extracts the pull and updates the dataset files (data/) in a scratch copy, so data/ itself is not touched.
# Writes the updated files to OUT_DIR/data and a log line to OUT_DIR/log.md (default OUT_DIR: <kit>/out).
set -euo pipefail
kit="$(cd "$(dirname "$0")/.." && pwd)"
out="${2:-$kit/out}"
mkdir -p "$out/data"
out="$(cd "$out" && pwd)"
pull_file="$(realpath "$1")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp -r "$kit/scripts" "$kit/data" "$work/"
cd "$work"

python3 scripts/extract.py "$pull_file" pull.json >/dev/null
python3 - <<'PY'
import json
import sys

pull = json.load(open('pull.json'))
print(f"pull: {pull['stocks']} stocks, {len(pull['failed'])} failed, last session {pull['rows'][-1][0]}")
if pull['stocks'] < 1400:
    sys.exit('too few stocks downloaded: do not publish')
PY
python3 scripts/update.py data pull.json out >/dev/null
cp out/* "$out/data/"

python3 - "$kit/log.md" "$out/log.md" <<'PY'
import datetime as dt
import json
import os
import sys

old_log, new_log = sys.argv[1:3]
report = json.load(open('out/report.json'))
log = open(old_log).read() if os.path.exists(old_log) else '# Refresh log\n\n'
now = dt.datetime.now(dt.timezone(dt.timedelta(hours=-8))).strftime('%Y-%m-%d %H:%M PST')
added = ', '.join(report['sessions_added']) or 'none'
new_signals = '; '.join(report['new_signals']) or 'none'
with open(new_log, 'w') as f:
    f.write(log.rstrip('\n'))
    f.write(f"\n- {now} · through {report['last_session']} · added {added} · new: {new_signals}\n")

latest = report['latest']
fields = ('last_session', 'sessions_added', 'verdict', 'flips', 'new_signals', 'closest_triggers')
summary = {k: report[k] for k in fields}
summary.update(zweig_ema=latest['zbt'], rasi=latest['rasi'], vix_vix3m=latest['vts'],
               cta_exposure=report['cta_now']['expo'], stocks=report['stocks'], notes=report['notes'])
print(json.dumps(summary, ensure_ascii=False, indent=1))
PY
echo "Updated dataset files are in $out/data"
