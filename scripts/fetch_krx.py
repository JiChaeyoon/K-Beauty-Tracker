"""Download share prices and the KOSPI / KOSDAQ indices from data.go.kr and save them in data/<industry>/krx.json.

Run once a day by .github/workflows/krx.yml (also "Run workflow" on the Actions tab). It does the same as the Update button
of the Stocks pages: only days after the last saved day are asked for, and the file keeps the same shape, so the pages and
the button go on working. The data.go.kr key comes from the DATAGO_API_KEY secret (the site stores it there from Home).
data.go.kr posts a trading day on the next business day after 13:00 Korea time.

    python scripts/fetch_krx.py              # every industry
    python scripts/fetch_krx.py kpop kgame   # some
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = os.environ.get('DATAGO_API_KEY', '').strip()
BASE = os.environ.get('DATAGO_BASE', 'https://apis.data.go.kr/1160100/')  # another address only for tests
# industry -> (folder under data/, stock codes); the same companies as `cos` in index.html
INDUSTRIES = {
    'beauty': ('', ['278470', '090430', '483650', '192820', '161890', '241710']),
    'kpop': ('kpop', ['352820', '041510', '035900', '122870']),
    'kgame': ('kgame', ['259960', '036570', '251270', '263750', '462870', '078340', '095660', '194480']),
    'kmed': ('kmed', ['214450', '214150', '145020', '290650']),
    'telco': ('telco', ['017670', '030200', '032640']),
    'net': ('net', ['035420', '035720'])}  # Coupang is listed in New York, so it is not in this data
INDEX = [('KOSPI', '코스피'), ('KOSDAQ', '코스닥')]
EP = {  # the service has had several addresses; the first that answers is used for the rest of the run
    's': ['GetStockSecuritiesInfoService_V3/getStockPriceInfo', 'GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3', 'service/GetStockSecuritiesInfoService/getStockPriceInfo'],
    'i': ['GetMarketIndexInfoService_V3/getStockMarketIndex', 'GetMarketIndexInfoService_V3/getStockMarketIndex_V3', 'service/GetMarketIndexInfoService/getStockMarketIndex']}
START = '20200101'


class Refused(Exception):
    """The key or the call limit: no point in asking again."""


def page(ep, params):
    key = KEY if '%' in KEY else urllib.parse.quote(KEY, safe='')
    url = f'{BASE}{ep}?serviceKey={key}&' + urllib.parse.urlencode(params)
    for k in range(4):
        try:
            text = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=60).read().decode('utf-8')
            break
        except urllib.error.HTTPError as e:
            text = e.read().decode('utf-8', 'replace')
            break
        except Exception as e:
            err = e
            time.sleep(5 * (k + 1))
    else:
        raise RuntimeError(f'could not reach data.go.kr: {err}')
    why = re.search(r'SERVICE_[A-Z_]+|LIMITED_NUMBER[A-Z_]*|UNREGISTERED[A-Z_]*|NO_OPENAPI_SERVICE_ERROR|API not found|Unauthorized|Forbidden', text, re.I)
    try:
        r = json.loads(text)['response']
    except (ValueError, KeyError, TypeError):
        if why and re.search(r'LIMITED|SERVICE_KEY|UNREGISTERED|Unauthorized|Forbidden|ACCESS_DENIED', why.group(0), re.I):
            raise Refused(why.group(0))
        raise LookupError(why.group(0) if why else text[:80])  # this address does not serve it: try the next one
    code = str((r.get('header') or {}).get('resultCode') or '')
    if code and code.strip('0'):
        raise LookupError(f"API {code} {(r.get('header') or {}).get('resultMsg', '')}")
    b = r.get('body') or {}
    it = (b.get('items') or {}).get('item') if isinstance(b.get('items'), dict) else None
    return int(b.get('totalCount') or 0), it if isinstance(it, list) else [it] if it else []


def rows(kind, params):
    first = None
    for ep in list(EP[kind]):
        out, n = [], 1
        try:
            while True:
                total, it = page(ep, dict(resultType='json', numOfRows=1000, pageNo=n, **params))
                out += it
                if not it or len(out) >= total:
                    break
                n += 1
                time.sleep(0.5)
        except LookupError as e:
            first = first or e
            continue
        EP[kind].remove(ep)
        EP[kind].insert(0, ep)
        return out
    raise RuntimeError(str(first))


def num(v):
    try:
        x = float(str(v).replace(',', ''))
    except (TypeError, ValueError):
        return None
    return int(x) if x == int(x) else x


def after(saved):
    if not saved:
        return START
    return (datetime.strptime(saved[-1][0], '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')


def merge(old, add):
    m = {r[0]: r for r in old or []}
    m.update({r[0]: r for r in add})
    return [m[k] for k in sorted(m)]


def update(name):
    folder, codes = INDUSTRIES[name]
    path = os.path.join(ROOT, 'data', folder, 'krx.json')
    d = {'v': 1, 'at': 0, 's': {}, 'i': {}}
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
    new, bad = 0, []
    for code in codes:
        try:
            got = rows('s', {'likeSrtnCd': code, 'beginBasDt': after(d['s'].get(code))})
            add = [[r['basDt'], num(r.get('mkp')), num(r.get('hipr')), num(r.get('lopr')), num(r.get('clpr')), num(r.get('trqu')), num(r.get('trPrc')), num(r.get('mrktTotAmt')), num(r.get('lstgStCnt'))]
                   for r in got if str(r.get('srtnCd') or '').endswith(code) and re.fullmatch(r'\d{8}', str(r.get('basDt') or ''))]
            add = [r for r in add if r[4]]
            if add:
                d['s'][code] = merge(d['s'].get(code), add)
                new += len(add)
        except Refused:
            raise
        except Exception as e:
            bad.append(f'{code}: {e}')
        time.sleep(0.5)
    for k, nm in INDEX:
        try:
            got = rows('i', {'idxNm': nm, 'beginBasDt': after(d['i'].get(k))})
            add = [[r['basDt'], num(r.get('mkp')), num(r.get('hipr')), num(r.get('lopr')), num(r.get('clpr'))] for r in got if r.get('idxNm') == nm and re.fullmatch(r'\d{8}', str(r.get('basDt') or ''))]
            add = [r for r in add if r[4]]
            if add:
                d['i'][k] = merge(d['i'].get(k), add)
                new += len(add)
        except Refused:
            raise
        except Exception as e:
            bad.append(f'{k}: {e}')
        time.sleep(0.5)
    last = max((v[-1][0] for v in d['s'].values() if v), default='-')
    print(f'{name}: {new} new rows, prices to {last}' + ''.join(f'\n  FAILED {b}' for b in bad), flush=True)
    if new:
        d['at'] = int(time.time() * 1000)  # the pages take the file when it is newer than what the browser has
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, separators=(',', ':'))
    return len(bad), len(codes) + len(INDEX)


if __name__ == '__main__':
    names = sys.argv[1:] or list(INDUSTRIES)
    if [n for n in names if n not in INDUSTRIES]:
        sys.exit(f'Unknown industry in {names}')
    if not KEY:
        # not a failure (GitHub would send an email every day): the run shows a notice and stops
        print('::notice::Stock prices were not updated: the data.go.kr key is not stored on GitHub yet (secret DATAGO_API_KEY). Open the Home page of the site once with the data.go.kr key and the GitHub token saved.')
        sys.exit(0)
    bad = total = 0
    try:
        for n in names:
            b, t = update(n)
            bad += b
            total += t
    except Refused as e:
        sys.exit(f'data.go.kr refused the key ({e}). Check that 금융위원회_주식시세정보 and 금융위원회_지수시세정보 are approved for it.')
    if bad == total:
        sys.exit('Nothing could be downloaded.')
