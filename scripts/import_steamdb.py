"""Fill past daily players (data/kgame/steamdb.json) from chart files downloaded by hand on steamdb.info. Never fetches SteamDB itself: its FAQ forbids that.

On steamdb.info open the game > Charts, choose the longest range and download the chart as CSV (steamdb_chart_<app id>.csv), then:

    python scripts/import_steamdb.py steamdb_chart_578080.csv [more files]

The file has one row per day, then per hour (last month), then per 10 minutes (last week). Players is the highest number in each
row's period and Average Players the average of the day (from 2022-09-23). Both were checked against the monthly numbers of SteamCharts.
Days are UTC. The last day in the file is not over yet and is left out, and so are the days from OWN_FROM on:
from that day the site shows its own readings (days in Korea time). A newer file of the same game replaces and extends the older one.
"""
import csv
import re
import sys
from datetime import date, timedelta

from fetch_games import NOW, STEAM, load, save

OWN_FROM = '2026-12-25'   # first day of our own readings (the user's choice): SteamDB fills the days before it
names = {str(a): n for a, n, _ in STEAM}
d = load('steamdb.json') or {'v': 1, 'games': {}}
for path in sys.argv[1:]:
    m = re.search(r'steamdb_chart_(\d+)', path)
    if not m or m.group(1) not in names:
        sys.exit(f'{path}: the name must contain steamdb_chart_<app id> of a game in fetch_games.py')
    app, days = m.group(1), {}
    with open(path, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            x = days.setdefault(r['DateTime'][:10], [None, None])
            if r['Players']:
                x[0] = max(x[0] or 0, int(float(r['Players'])))
            if r['Average Players'] and x[1] is None:  # on the first row of the day
                x[1] = int(float(r['Average Players']))
    if not days:
        sys.exit(f'{path}: no rows')
    del days[max(days)]
    days = {k: v for k, v in days.items() if k < OWN_FROM}
    old = d['games'].get(app)
    if old:
        first = date.fromisoformat(old['from'])
        days = {**{(first + timedelta(days=i)).isoformat(): [p, a] for i, (p, a) in enumerate(zip(old['peak'], old['avg']))}, **days}
    # days with a few testers before the release are not interesting: start at the first day with 100 players
    start = min(k for k, v in days.items() if (v[0] or 0) >= 100)
    n = (date.fromisoformat(max(days)) - date.fromisoformat(start)).days + 1
    span = [days.get((date.fromisoformat(start) + timedelta(days=i)).isoformat(), [None, None]) for i in range(n)]
    d['games'][app] = {'from': start, 'to': max(days), 'peak': [v[0] for v in span], 'avg': [v[1] for v in span]}
    print(f"{names[app]}: {start} to {max(days)}, {n} days, {sum(v[0] is None for v in span)} without a number")
d['updated'] = NOW.strftime('%Y-%m-%dT%H:%M:%SZ')
save('steamdb.json', d)
