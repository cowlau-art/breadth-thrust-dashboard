#!/usr/bin/env python3
"""Pull the JSON string returned by a browser javascript call out of the saved tool-result file.
usage: python3 extract.py TOOL_RESULT_FILE OUT.json   (or pass '-' and pipe the raw text on stdin)"""
import json, sys
src, dst = sys.argv[1], sys.argv[2]
raw = sys.stdin.read() if src == '-' else open(src).read()
try:
    a = json.loads(raw)
    if isinstance(a, list) and a and isinstance(a[0], dict) and 'text' in a[0]: raw = a[0]['text']
    elif isinstance(a, str): raw = a
except json.JSONDecodeError: pass
v, _ = json.JSONDecoder().raw_decode(raw.strip())
if isinstance(v, str): v = json.loads(v)
json.dump(v, open(dst, 'w'))
print('ok', dst, list(v)[:8] if isinstance(v, dict) else type(v))
