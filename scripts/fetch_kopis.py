"""Download concert data of Korea (ticket sales, booking ranking, coming shows) from KOPIS and write data/kpop/kopis.json.

Run by .github/workflows/kopis.yml (Update button on K-Pop > Concerts). Needs the KOPIS Open API key in the environment
variable KOPIS_API_KEY (repository secret). Standard library only.

prfstsCate = statistics by genre for shows held between stdate and eddate (31 days at most, so one call per month).
Genre used: popular music (대중음악), which includes foreign acts and festivals. KOPIS changed its genres in January 2023,
so the series starts there. Every month is read again on each run because KOPIS keeps revising past months.
boxoffice = booking ranking, top 50 by tickets booked between two dates (31 days at most): last 7 and 30 days, and each month.
pblprfr   = shows on or after today, up to 6 months ahead. The agency, ticket prices and hall size take one more call per show and
venue, so they are kept from the last file and only read for shows where something is still missing.
"""
import calendar, json, os, re, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

KEY = os.environ.get('KOPIS_API_KEY', '').strip()
OUT = os.environ.get('KOPIS_OUT', 'data/kpop/kopis.json')
URL = 'https://kopis.or.kr/openApi/restful/'
START = (2023, 1)
GENRE, CODE = '대중음악', 'CCCD'
RANK_MONTHS = 12  # full months of booking ranking, besides the current one
FIELDS = ('amount', 'nmrs', 'prfprocnt', 'prfdtcnt')  # ticket sales (KRW), tickets, performances, shows


def get(path, good=None, wait=25, **p):
    """one KOPIS answer, or None when it never worked. Asked again when there is no answer after `wait` seconds (KOPIS sometimes
    leaves a call hanging, while the next one is quick) or when good(answer) is false."""
    q = urllib.parse.urlencode({'service': KEY, **p})
    why = ''
    for i in range(6):
        try:
            req = urllib.request.Request(URL + path + '?' + q, headers={'User-Agent': 'monthly-data-update/1.0'})  # KOPIS refuses Python's default name
            root = ET.fromstring(urllib.request.urlopen(req, timeout=wait).read())
        except Exception as e:  # network / bad XML; the address holds the key, so only the kind of error is printed
            why = type(e).__name__
            time.sleep(2 + i * 3)
            continue
        code = root.findtext('.//returncode')
        if code and code != '00':
            sys.exit(f'KOPIS error {code}: {root.findtext(".//errmsg")}')
        if not good or good(root):
            return root
        why = 'empty answer'
        time.sleep(2 + i * 3)
    print(f'{path} {p.get("stdate", "")}: no answer ({why})', flush=True)
    return None


def need(root, what):
    if root is None:
        sys.exit(f'KOPIS did not answer for {what}; keeping the old data file.')
    return root


def month(y, m, last):
    """[sales, tickets, performances, shows, sales of all genres] for the 1st to the `last` day of a month"""
    rows = lambda root: {r.findtext('cate'): r for r in root.iter('prfst')}
    d = rows(need(get('prfstsCate', lambda x: GENRE in rows(x), stdate=f'{y}{m:02d}01', eddate=f'{y}{m:02d}{last:02d}'), f'{y}-{m:02d}'))
    return [int(d[GENRE].findtext(f)) for f in FIELDS] + [sum(int(r.findtext('amount')) for r in d.values())]


def clean(x):
    x = re.sub(r'\s+', ' ', x or '').strip()
    return re.sub(r'\s+([)\]])', r'\1', x)


def place(x):
    """venue without its former name, and without the hall name when that only repeats the venue"""
    x = clean(re.sub(r'\(구\. ?[^()]*\)', '', x or ''))
    n = len(x) // 2
    return x[:n] if len(x) % 2 and x[n] == ' ' and x[:n] == x[n + 1:] else x


def num(x):
    x = re.sub(r'\D', '', x or '')
    return int(x) if x else 0


def ranking(a, b):
    """top 50 by tickets booked from a to b: [show, first day, last day, venue, area, seats]"""
    root = need(get('boxoffice', lambda x: x.find('boxof') is not None, stdate=f'{a:%Y%m%d}', eddate=f'{b:%Y%m%d}', catecode=CODE), f'the ranking {a} to {b}')
    rows = []
    for r in sorted(root.iter('boxof'), key=lambda r: num(r.findtext('rnum'))):
        d = (r.findtext('prfpd') or '').replace('.', '-').split('~')
        rows.append([clean(r.findtext('prfnm')), d[0], d[-1], place(r.findtext('prfplcnm')), clean(r.findtext('area')), num(r.findtext('seatcnt'))])
    return {'from': a.isoformat(), 'to': b.isoformat(), 'r': rows}


def agency(x):
    """organiser names without company forms, former names and repeats"""
    x = re.sub(r'\(구\. ?[^()]*\)|\(주\)|㈜|주식회사', '', x or '')
    return ', '.join(dict.fromkeys(filter(None, (clean(n) for n in x.split(',')))))


def detail(path):
    """a show's or venue's own record; None when KOPIS has none, so that one bad record does not stop the update"""
    try:
        return get(path, wait=15)
    except SystemExit as e:
        print(f'{path}: {e}', flush=True)
        return None


def schedule(today, old):
    """shows from today: [id, show, first day, last day, venue, area, seats, agency, highest ticket price (KRW)]"""
    shows, page = {}, 1
    end = today + timedelta(days=182)
    while page <= 30:
        rows = list(need(get('pblprfr', stdate=f'{today:%Y%m%d}', eddate=f'{end:%Y%m%d}', cpage=page, rows=100, shcate=CODE), 'the schedule').iter('db'))
        for r in rows:
            shows[r.findtext('mt20id')] = r
        if len(rows) < 100:
            break
        page += 1
    if not shows:
        sys.exit('KOPIS returned no coming shows; keeping the old data file.')
    print(f'{len(shows)} coming shows', flush=True)
    extra = {r[0]: r[6:9] for r in old if all(r[6:9]) and r[0] in shows}
    with ThreadPoolExecutor(5) as pool:
        new = [i for i in shows if i not in extra]
        info = {i: x.find('db') for i, x in zip(new, pool.map(lambda i: detail('pblprfr/' + i), new)) if x is not None and x.find('db') is not None}
        venues = sorted({d.findtext('mt10id') for d in info.values() if d.findtext('mt10id')})
        seats = {h.findtext('mt13id'): num(h.findtext('seatscale')) for x in pool.map(lambda v: detail('prfplc/' + v), venues) if x is not None for h in x.iter('mt13')}
    for i, d in info.items():
        t = lambda f: d.findtext(f) or ''
        # the planning agency (기획) if given, else the host; ticket text looks like "R석 143,000원, S석 132,000원"
        extra[i] = [seats.get(t('mt13id'), 0), agency(t('entrpsnmA')) or agency(t('entrpsnmP')) or agency(t('entrpsnmH')),
                    max((num(x) for x in re.findall(r'([\d,]+)원', t('pcseguidance'))), default=0)]
    print(f'{len(info)} of {len(new)} new shows and {len(venues)} venues read', flush=True)
    day = lambda r, f: (r.findtext(f) or '').replace('.', '-')
    rows = [[i, clean(r.findtext('prfnm')), day(r, 'prfpdfrom'), day(r, 'prfpdto'), place(r.findtext('fcltynm')), clean(r.findtext('area')), *extra.get(i, [0, '', 0])] for i, r in shows.items()]
    return sorted(rows, key=lambda r: (r[2], -r[6], r[1]))


def main():
    if not KEY:
        sys.exit('KOPIS_API_KEY is not set (save the KOPIS key on the site, then press Update).')
    now = datetime.now(timezone.utc)
    asof = (now + timedelta(hours=9)).date() - timedelta(days=1)  # yesterday in Korea: the last day whose shows are over
    days, (y, m) = [], START
    while (y, m) <= (asof.year, asof.month):
        last = asof.day if (y, m) == (asof.year, asof.month) else calendar.monthrange(y, m)[1]
        if (y, m) == (asof.year, asof.month) and last < 3:
            break  # the first days of a month often have no concert yet
        days.append((y, m, last))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    with ThreadPoolExecutor(4) as pool:
        out = {f'{y}{m:02d}': v for (y, m, _), v in zip(days, pool.map(lambda d: month(*d), days))}
    if f'{asof.year}{asof.month:02d}' not in out:
        asof = asof.replace(day=1) - timedelta(days=1)
    print(f'{len(out)} months of ticket sales', flush=True)
    try:
        with open(OUT, encoding='utf-8') as f:
            old = json.load(f).get('up') or []
    except (OSError, ValueError):
        old = []
    today = (now + timedelta(hours=9)).date()
    yday = today - timedelta(days=1)
    rank = {f'd{n}': ranking(yday - timedelta(days=n - 1), yday) for n in (7, 30)}
    y, m = yday.year, yday.month
    for _ in range(RANK_MONTHS + 1):
        first = yday.replace(year=y, month=m, day=1)
        rank[f'{y}{m:02d}'] = ranking(first, min(yday, first.replace(day=calendar.monthrange(y, m)[1])))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    print(f'{len(rank)} rankings', flush=True)
    up = schedule(today, old)
    os.makedirs(os.path.dirname(OUT) or '.', exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump({'v': 2, 'updated': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'asof': asof.isoformat(), 'm': out, 'rank': rank, 'up': up}, f, ensure_ascii=False, separators=(',', ':'))
    print(f'Wrote {OUT}: shows to {asof}')


if __name__ == '__main__':
    main()
