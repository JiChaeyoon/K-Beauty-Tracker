"""Collect the game data the K-Game section shows: Steam players and reviews, and App Store top grossing ranks.

Run by .github/workflows/games.yml (Update button on the site, and on a schedule once that is switched on).
Standard library only, no API key.

    python scripts/fetch_games.py            # both
    python scripts/fetch_games.py steam      # data/kgame/steam.json only
    python scripts/fetch_games.py appstore   # data/kgame/appstore.json and the month's file in data/kgame/top100/ only

Steam gives only the current number of players and Apple only the current ranking, so a day that is not collected cannot
be filled in later. Steam's review history goes back to the release of each game and is read again on every run.

steam.json:    now {app: [players, UTC time]}
               days {day (Korea time): {app: [48 readings, one per half hour from 00:00]}}   first reading of each half hour; our own readings start on 2026-12-25, which was hourly until 21:30 (earlier days: steamdb.json)
               hist {app: [[month, average players, peak players], ...]}   months before our own readings, never changed here
               rev {app: [[month, positive, negative], ...]}, r30 {app: [positive, negative]} (last 30 days)
appstore.json: days {day (Korea time): {country: {game: rank}}}   the last run of the day; a game not listed was outside the top 100
top100/YYYY-MM.json: every rank of the day (app ids in order), so that a game added later has a past
"""
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'kgame')
STEAM = [  # Steam app id, name on the site, company
    (578080, 'PUBG: Battlegrounds', 'Krafton'), (1962700, 'Subnautica 2', 'Krafton'), (2456740, 'inZOI', 'Krafton'),
    (1049590, 'Eternal Return', 'Krafton'), (264710, 'Subnautica', 'Krafton'),
    (899770, 'Last Epoch', 'Krafton'), (848450, 'Subnautica: Below Zero', 'Krafton'), (1062520, 'Dinkum', 'Krafton'), (2827200, 'MIMESIS', 'Krafton'),
    (3393110, 'AION 2', 'NC'), (1284210, 'Guild Wars 2', 'NC'), (2429640, 'Throne and Liberty', 'NC'), (29720, 'Guild Wars Reforged', 'NC'),
    (3679080, 'The Seven Deadly Sins: Origin', 'Netmarble'), (2373990, 'Solo Leveling: ARISE OVERDRIVE', 'Netmarble'),
    (3321460, 'Crimson Desert', 'Pearl Abyss'), (582660, 'Black Desert', 'Pearl Abyss'),
    (3489700, 'Stellar Blade', 'Shift Up'),
    (2426960, 'Summoners War', 'Com2uS'), (2569510, 'MLB 9 Innings Rivals', 'Com2uS'),
    (960170, 'DJMAX RESPECT V', 'Neowiz'), (2444750, 'Shape of Dreams', 'Neowiz'), (1627720, 'Lies of P', 'Neowiz')]
APPS = [  # key, name on the site, company, App Store ids (some games have one id per country or age rating: the best rank counts)
    # NC, Krafton, Pearl Abyss, Shift Up: every game the developer pages on the App Store list in Korea, Japan or the US (checked 2026-12-25),
    # Krafton with its studios Unknown Worlds and Dreamotion; PUBG Mobile is Tencent's listing in the US, Nikke is Level Infinite's
    ('lineagem', 'Lineage M', 'NC', [1474589366, 1128255542]), ('lineage2m', 'Lineage 2M', 'NC', [1478227443, 1452467965, 1538379462, 1575427154]),
    ('lineagew', 'Lineage W', 'NC', [1444980563]), ('aion2', 'AION 2', 'NC', [1470173983]),
    ('pubgm', 'PUBG Mobile', 'Krafton', [1366526331, 1330123889]), ('newstate', 'NEW STATE Mobile', 'Krafton', [1542727626]),
    ('cricket', 'Real Cricket', 'Krafton', [1577721431]), ('astro', 'Astro Arena', 'Krafton', [6473492526]),
    ('subm', 'Subnautica', 'Krafton', [6478639011]), ('subzm', 'Subnautica: Below Zero', 'Krafton', [6749406060]),
    ('ronin', 'Ronin: The Last Samurai', 'Krafton', [1534821475]), ('rtv2', 'Road to Valor: World War II', 'Krafton', [1446249141]), ('rtve', 'Road to Valor: Empires', 'Krafton', [1620805174]),
    ('bdm', 'Black Desert Mobile', 'Pearl Abyss', [1323002999, 1477186880]),
    ('7k', 'Seven Knights Re:Birth', 'Netmarble', [6479595079]), ('sol', 'SOL: enchant', 'Netmarble', [6748004690]), ('vampir', 'Vampir', 'Netmarble', [6738163891]),
    ('7ds', 'The Seven Deadly Sins: Grand Cross', 'Netmarble', [1268959718, 1475440231]), ('mff', 'MARVEL Future Fight', 'Netmarble', [955705796]),
    ('nikke', 'Goddess of Victory: Nikke', 'Shift Up', [1585915174]),
    ('bbv', 'Com2uS Pro Baseball V26', 'Com2uS', [1458848044]), ('bb', 'Com2uS Pro Baseball 2027', 'Com2uS', [880551258]),
    ('zeus', 'Zeus', 'Com2uS', [6504389641]), ('tougen', 'Tougen Anki: Crimson Inferno', 'Com2uS', [6476490037]),
    ('oven', 'Cookie Run: OvenBreak', 'Devsisters', [963067330]), ('crumble', 'Cookie Run: Crumble', 'Devsisters', [6749251466]),
    ('kingdom', 'Cookie Run: Kingdom', 'Devsisters', [1509450845]), ('cookie', 'Cookie Run (original)', 'Devsisters', [608808713])]
COUNTRIES = ['kr', 'jp', 'us']
LIGHT = os.environ.get('LIGHT') == '1'
NOW = datetime.now(timezone.utc)
KST = NOW + timedelta(hours=9)
DAY = KST.strftime('%Y-%m-%d')


def get(url):
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            return json.loads(urllib.request.urlopen(req, timeout=40).read())
        except Exception as e:
            err = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f'{url}: {err}')


def load(name):
    p = os.path.join(DIR, name)
    if not os.path.exists(p):
        return {}
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def save(name, d):
    p = os.path.join(DIR, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, separators=(',', ':'))
        f.write('\n')
    print('Wrote', name, os.path.getsize(p), 'bytes')


def months(rollups):
    """Steam gives months for older games and weeks for newer ones; a week counts in the month most of it falls in."""
    m = {}
    for r in rollups:
        v = m.setdefault((datetime.fromtimestamp(r['date'], timezone.utc) + timedelta(days=3)).strftime('%Y-%m'), [0, 0])
        v[0] += r['recommendations_up']
        v[1] += r['recommendations_down']
    return [[k, *v] for k, v in sorted(m.items())]


def steam():
    d, bad = load('steam.json'), []
    d.update(v=1, updated=NOW.strftime('%Y-%m-%dT%H:%M:%SZ'), games=[[str(a), n, c] for a, n, c in STEAM])
    now, day, rev, r30 = d.setdefault('now', {}), d.setdefault('days', {}).setdefault(DAY, {}), d.setdefault('rev', {}), d.setdefault('r30', {})
    d.setdefault('hist', {})
    for app, name, _ in STEAM:
        k = str(app)
        try:
            r = get(f'https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid={app}')['response']
            if r.get('result') != 1:
                raise RuntimeError(f'no player count for {app}')
            n = r['player_count']
            now[k] = [n, d['updated']]
            slot = day.setdefault(k, [None] * 48)
            if len(slot) == 4:  # the day the readings went from 4 to 24: keep what was read, in the hour that starts its quarter
                slot = [slot[i // 6] if i % 6 == 0 else None for i in range(24)]
            if len(slot) == 24:  # the day the readings went from 24 to 48: what was read stays in the first half of its hour
                slot = day[k] = [slot[i // 2] if i % 2 == 0 else None for i in range(48)]
            i = KST.hour * 2 + (KST.minute >= 30)
            if slot[i] is None:
                slot[i] = n
        except Exception as e:
            bad.append(f'{name} players: {e}')
        if LIGHT:  # hourly run: players only; reviews change slowly and are read with the App Store ranks
            continue
        try:
            r = get(f'https://store.steampowered.com/appreviewhistogram/{app}?l=english')['results']
            if not r['rollups']:
                raise RuntimeError(f'no reviews for {app}')
            rev[k] = months(r['rollups'])
            r30[k] = [sum(x['recommendations_up'] for x in r['recent']), sum(x['recommendations_down'] for x in r['recent'])]
        except Exception as e:
            bad.append(f'{name} reviews: {e}')
        time.sleep(1)
    print('\n'.join(bad))
    if len(bad) >= len(STEAM):
        sys.exit('Steam refused most requests; keeping the old data file.')
    save('steam.json', d)


def appstore():
    d, top, bad = load('appstore.json'), load(f'top100/{DAY[:7]}.json'), []
    d.update(v=1, updated=NOW.strftime('%Y-%m-%dT%H:%M:%SZ'), apps=[[k, n, c] for k, n, c, _ in APPS])
    day, raw = d.setdefault('days', {}).setdefault(DAY, {}), top.setdefault('days', {}).setdefault(DAY, {})
    names = top.setdefault('names', {})
    for c in COUNTRIES:
        try:
            rows = get(f'https://itunes.apple.com/{c}/rss/topgrossingapplications/limit=200/genre=6014/json')['feed']['entry']
            if len(rows) < 50:
                raise RuntimeError(f'only {len(rows)} ranks')
        except Exception as e:
            bad.append(f'{c}: {e}')
            continue
        ids = [int(r['id']['attributes']['im:id']) for r in rows]
        names.update({str(i): r['im:name']['label'] for i, r in zip(ids, rows)})
        raw[c] = ids
        day[c] = {k: min(ids.index(a) + 1 for a in apps if a in ids) for k, _, _, apps in APPS if any(a in ids for a in apps)}
    # a game added to APPS gets its past from the kept top 100 lists
    for f in sorted(os.listdir(os.path.join(DIR, 'top100'))) if os.path.isdir(os.path.join(DIR, 'top100')) else []:
        old = top if f == DAY[:7] + '.json' else load('top100/' + f)
        for dd, cs in old.get('days', {}).items():
            for c, ids in cs.items():
                d['days'].setdefault(dd, {})[c] = {k: min(ids.index(a) + 1 for a in apps if a in ids) for k, _, _, apps in APPS if any(a in ids for a in apps)}
    print('\n'.join(bad))
    if len(bad) == len(COUNTRIES):
        sys.exit('Apple gave no ranking; keeping the old data file.')
    save('appstore.json', d)
    save(f'top100/{DAY[:7]}.json', top)


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if what not in ('all', 'steam', 'appstore'):
        sys.exit(f'Unknown source {what!r}')
    if what != 'appstore':
        steam()
    if what != 'steam':
        appstore()
