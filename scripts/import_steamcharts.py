"""One-time fill of earlier months in data/kgame/steam.json (hist) from steamcharts.com. Run by hand, not by a workflow.

Steam itself gives no past player numbers. SteamCharts has read the same Steam number every hour since 2012 and shows the
average and peak of each month. Finished months only; run it again after adding a game to STEAM in fetch_games.py:

    python scripts/import_steamcharts.py            # games without earlier months
    python scripts/import_steamcharts.py --all      # every game (also fills months since the last import)
"""
import html
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

from fetch_games import NOW, STEAM, load, save

d = load('steam.json')
hist = d.setdefault('hist', {})
for app, name, _ in STEAM:
    if hist.get(str(app)) and '--all' not in sys.argv:
        continue
    req = urllib.request.Request(f'https://steamcharts.com/app/{app}', headers={'User-Agent': 'Mozilla/5.0'})
    try:
        page = urllib.request.urlopen(req, timeout=40).read().decode('utf-8')
    except urllib.error.HTTPError as e:  # SteamCharts does not have every game
        print(f'{name}: HTTP {e.code}')
        continue
    title = html.unescape(re.sub(r'<[^>]+>', '', re.search(r'<h1[^>]*>(.*?)</h1>', page, re.S).group(1))).strip()
    rows = []
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', page, re.S):
        c = [html.unescape(re.sub(r'<[^>]+>', '', x)).strip() for x in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
        try:
            m = datetime.strptime(c[0], '%B %Y').strftime('%Y-%m')
        except (IndexError, ValueError):  # header, "Last 30 Days"
            continue
        if m < NOW.strftime('%Y-%m'):
            rows.append([m, round(float(c[1].replace(',', ''))), int(c[4].replace(',', ''))])
    print(f'{name}: {title}, {len(rows)} months', rows and (min(rows), max(rows)))
    if rows:
        hist[str(app)] = sorted(rows)
    time.sleep(3)
save('steam.json', d)
