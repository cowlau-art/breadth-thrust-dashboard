#!/usr/bin/env python3
"""Download everything a refresh needs and count the daily breadth, without a browser.

usage: python3 pull.py OUT.json

Does the work of A_fred_tickers.js and B_yahoo.js in one step, for machines that can reach Wikipedia, FRED and
Yahoo Finance directly. The output has the same shape, so update.py reads either.
"""
import concurrent.futures
import csv
import datetime as dt
import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

FRED_SERIES = ['WALCL', 'WTREGEN', 'RRPONTSYD', 'BAMLH0A0HYM2', 'NFCI']
MEMBER_PAGES = {'L': 'List_of_S%26P_500_companies', 'M': 'List_of_S%26P_400_companies',
                'S': 'List_of_S%26P_600_companies'}
INDEXES = {'spx': '^GSPC', 'ndx': '^NDX', 'sox': '^SOX', 'xlk': 'XLK', 'smh': 'SMH', 'rsp': 'RSP', 'spy': 'SPY',
           'vix': '^VIX', 'v3': '^VIX3M', 'v9': '^VIX9D', 'mid': '^SP400', 'rut': '^RUT', 'efa': 'EFA', 'eem': 'EEM',
           'acwi': 'ACWI'}
CTA_MARKETS = ['spx', 'mid', 'ndx', 'rut', 'efa', 'eem', 'acwi']
COLUMNS = ['dt', 'n', 'a', 'd', 'uv', 'dv', 'nh', 'nl', 'a50', 'n50', 'a200', 'n200', 'aL', 'dL', 'aS', 'dS']
SESSIONS = 400     # sessions of breadth to return
YEAR = 252         # sessions in the new-high/new-low window
WORKERS = 8
NEW_YORK = ZoneInfo('America/New_York')
USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) breadth-thrust-dashboard'


def download(url, attempts=4):
    """The text at a URL, or None for a page that does not exist."""
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': '*/*'})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                return response.read().decode()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
        except OSError:
            pass
        time.sleep(1.5 * attempt)   # blocked or dropped: wait, then retry
    return None


def fred_series(series):
    text = download(f'https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd=2023-06-01')
    if not text:
        sys.exit(f'FRED did not answer for {series}')
    rows = list(csv.reader(io.StringIO(text)))[1:]
    return [[date, float(value)] for date, value in rows if value not in ('', '.')]


class MemberTable(HTMLParser):
    """Collects the cells of the table with id "constituents", row by row."""

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.rows = []
        self.in_cell = False

    def handle_starttag(self, tag, attrs):
        if tag == 'table' and (self.depth or dict(attrs).get('id') == 'constituents'):
            self.depth += 1
        elif self.depth == 1 and tag == 'tr':
            self.rows.append([])
        elif self.depth == 1 and tag in ('td', 'th') and self.rows:
            self.rows[-1].append('')
            self.in_cell = True

    def handle_endtag(self, tag):
        if tag == 'table' and self.depth:
            self.depth -= 1
        elif tag in ('td', 'th'):
            self.in_cell = False

    def handle_data(self, data):
        if self.depth == 1 and self.in_cell:
            self.rows[-1][-1] += data


def index_members(page):
    html = download('https://en.wikipedia.org/api/rest_v1/page/html/' + page)
    if not html:
        sys.exit(f'Wikipedia did not answer for {page}')
    table = MemberTable()
    table.feed(html)
    header, *rows = table.rows
    column = next(i for i, name in enumerate(header) if re.search('symbol|ticker', name, re.I))
    symbols = [row[column].strip().replace('.', '-') for row in rows if len(row) > column]   # Yahoo writes BRK-B
    return list(dict.fromkeys(s for s in symbols if re.fullmatch(r'[A-Z0-9-]{1,8}', s)))


def bars(symbol, years):
    """Daily closes and volumes as {date: (close, volume)}, oldest first."""
    url = (f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}'
           f'?range={years}y&interval=1d&includePrePost=false')
    text = download(url)
    if not text:
        return None
    result = (json.loads(text)['chart']['result'] or [None])[0]
    if not result or not result.get('timestamp'):
        return None
    quote, offset = result['indicators']['quote'][0], result['meta'].get('gmtoffset', 0)
    dates = [dt.datetime.fromtimestamp(t + offset, dt.timezone.utc).date().isoformat() for t in result['timestamp']]
    closes = list(quote['close'])
    if closes[-1] is None:
        closes[-1] = result['meta'].get('regularMarketPrice')
    return dates, closes, quote['volume']


def finished(dates, now):
    """Leave out today's session until half an hour after the close, when the last prices are in."""
    still_open = dates[-1] == now.date().isoformat() and now.time() < dt.time(16, 30)
    return dates[:-1] if still_open else dates


def add_stock(counts, history, group):
    """Add one stock to every session's counts. `group` is L for large caps, S for mid and small caps."""
    dates, closes, volumes = history
    for i in range(1, len(dates)):
        row = counts.get(dates[i])
        close, previous = closes[i], closes[i - 1]
        if row is None or close is None or previous is None:
            continue
        row['n'] += 1
        dollars = close * (volumes[i] or 0) / 1e6
        if close > previous:
            row['a'] += 1
            row['uv'] += dollars
            row['a' + group] += 1
        elif close < previous:
            row['d'] += 1
            row['dv'] += dollars
            row['d' + group] += 1
        if i >= YEAR:
            past_year = [c for c in closes[i - YEAR:i] if c is not None]
            row['nh'] += close > max(past_year)
            row['nl'] += close < min(past_year)
        for length in (50, 200):
            window = closes[max(0, i - length + 1):i + 1]
            if len(window) == length and None not in window:
                row[f'n{length}'] += 1
                row[f'a{length}'] += close > sum(window) / length


def main():
    members = {size: index_members(page) for size, page in MEMBER_PAGES.items()}
    fred = {series: fred_series(series) for series in FRED_SERIES}
    small = members['M'] + members['S']
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        indexes = dict(zip(INDEXES, pool.map(lambda s: bars(s, 5), INDEXES.values())))
        missing = [name for name, history in indexes.items() if history is None]
        if missing:
            sys.exit(f'Yahoo did not answer for {", ".join(missing)}')
        calendar = finished(indexes['spx'][0], dt.datetime.now(NEW_YORK))   # the S&P 500's sessions are the calendar
        counts = {date: dict.fromkeys(COLUMNS, 0) | {'dt': date} for date in calendar[-SESSIONS:]}
        jobs = [(s, 'L') for s in members['L']] + [(s, 'S') for s in small]
        failed = []
        for (symbol, group), history in zip(jobs, pool.map(lambda job: bars(job[0], 2), jobs)):
            if history is None:
                failed.append(symbol)
            else:
                add_stock(counts, history, group)
    for row in counts.values():
        row['uv'], row['dv'] = round(row['uv']), round(row['dv'])

    def closes_on(dates, name, digits):
        close = dict(zip(*indexes[name][:2]))
        return [None if close.get(d) is None else round(close[d], digits) for d in dates]

    with open(sys.argv[1], 'w') as f:
        json.dump({
            'made': dt.datetime.now(dt.timezone.utc).isoformat(), 'stocks': len(jobs) - len(failed), 'failed': failed,
            'cols': COLUMNS, 'rows': [[row[c] for c in COLUMNS] for row in counts.values()],
            'idx': {name: closes_on(list(counts), name, 4) for name in INDEXES},
            'ctaDates': calendar, 'cta': {name: closes_on(calendar, name, 3) for name in CTA_MARKETS},
            'fred': fred, 'members': {'L': len(members['L']), 'S': len(small)},
        }, f)
    print(f'{len(jobs) - len(failed)} stocks, {len(failed)} failed, last session {calendar[-1]}')


if __name__ == '__main__':
    main()
