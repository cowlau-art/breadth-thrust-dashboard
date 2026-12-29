#!/usr/bin/env python3
"""Pull the JSON that B_yahoo.js returned out of the file the browser tool saved.

usage: python3 extract.py SAVED_OUTPUT OUT.json   (or pass '-' and pipe the raw text on stdin)
"""
import json
import sys


def unwrap(raw):
    """The saved file may wrap the output as [{"text": "..."}] or as a JSON string; return the text inside."""
    try:
        outer = json.loads(raw)
    except json.JSONDecodeError:
        return raw   # not wrapped, or followed by extra text that raw_decode ignores
    if isinstance(outer, list) and outer and isinstance(outer[0], dict) and 'text' in outer[0]:
        return outer[0]['text']
    return outer if isinstance(outer, str) else raw


def main():
    src, dst = sys.argv[1], sys.argv[2]
    raw = sys.stdin.read() if src == '-' else open(src).read()
    value, _ = json.JSONDecoder().raw_decode(unwrap(raw).strip())
    if isinstance(value, str):
        value = json.loads(value)
    with open(dst, 'w') as f:
        json.dump(value, f)
    print('ok', dst, list(value)[:8] if isinstance(value, dict) else type(value))


if __name__ == '__main__':
    main()
