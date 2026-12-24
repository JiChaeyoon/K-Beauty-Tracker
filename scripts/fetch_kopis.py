"""Download monthly concert ticket sales in Korea from KOPIS and write data/kpop/kopis.json.

Run by .github/workflows/kopis.yml (Update button on K-Pop > Concerts). Needs the KOPIS Open API key in the environment
variable KOPIS_API_KEY (repository secret). Standard library only.

prfstsCate = statistics by genre for shows held between stdate and eddate (31 days at most, so one call per month).
Genre used: popular music (대중음악), which includes foreign acts and festivals. KOPIS changed its genres in January 2023,
so the series starts there. Every month is read again on each run because KOPIS keeps revising past months.
"""
import calendar, json, os, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

KEY = os.environ.get('KOPIS_API_KEY', '').strip()
OUT = os.environ.get('KOPIS_OUT', 'data/kpop/kopis.json')
URL = 'https://kopis.or.kr/openApi/restful/prfstsCate?'
START = (2023, 1)
GENRE = '대중음악'
FIELDS = ('amount', 'nmrs', 'prfprocnt', 'prfdtcnt')  # ticket sales (KRW), tickets, performances, shows


def month(y, m, last):
    """[sales, tickets, performances, shows, sales of all genres] for the 1st to the `last` day of a month"""
    q = urllib.parse.urlencode({'service': KEY, 'stdate': f'{y}{m:02d}01', 'eddate': f'{y}{m:02d}{last:02d}'})
    why = ''
    for i in range(6):
        try:
            req = urllib.request.Request(URL + q, headers={'User-Agent': 'monthly-data-update/1.0'})  # KOPIS refuses Python's default name
            root = ET.fromstring(urllib.request.urlopen(req, timeout=60).read())
        except Exception as e:  # network / bad XML; the address holds the key, so only the kind of error is printed
            why = type(e).__name__
            time.sleep(2 + i * 3)
            continue
        code = root.findtext('.//returncode')
        if code and code != '00':
            sys.exit(f'KOPIS error {code}: {root.findtext(".//errmsg")}')
        rows = {r.findtext('cate'): r for r in root.iter('prfst')}
        if GENRE in rows:
            return [int(rows[GENRE].findtext(f)) for f in FIELDS] + [sum(int(r.findtext('amount')) for r in rows.values())]
        why = 'no popular music row'
        time.sleep(2 + i * 3)
    sys.exit(f'KOPIS did not answer for {y}-{m:02d} ({why}); keeping the old data file.')


def main():
    if not KEY:
        sys.exit('KOPIS_API_KEY is not set (save the KOPIS key on the site, then press Update).')
    now = datetime.now(timezone.utc)
    asof = (now + timedelta(hours=9)).date() - timedelta(days=1)  # yesterday in Korea: the last day whose shows are over
    out, (y, m) = {}, START
    while (y, m) <= (asof.year, asof.month):
        last = asof.day if (y, m) == (asof.year, asof.month) else calendar.monthrange(y, m)[1]
        if (y, m) == (asof.year, asof.month) and last < 3:
            break  # the first days of a month often have no concert yet
        out[f'{y}{m:02d}'] = month(y, m, last)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    if f'{asof.year}{asof.month:02d}' not in out:
        asof = asof.replace(day=1) - timedelta(days=1)
    os.makedirs(os.path.dirname(OUT) or '.', exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump({'v': 1, 'updated': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'asof': asof.isoformat(), 'm': out}, f, separators=(',', ':'))
    print(f'Wrote {OUT}: {len(out)} months, shows to {asof}')


if __name__ == '__main__':
    main()
