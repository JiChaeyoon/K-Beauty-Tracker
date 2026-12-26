"""Download the MFDS (식약처) cosmetics lists from data.go.kr and save monthly counts in data/mfds.json.

Run by .github/workflows/mfds.yml (Update button on K-Beauty > MFDS, or "Run workflow" on the Actions tab). Every run reads both
lists from the start, so corrections and withdrawals of old reports come in too:
  firms    식약처_화장품 관련 정보                 about 33,000 registrations
  reports  식약처_기능성화장품 보고품목정보   about 200,000 since 2008
The key comes from the DATAGO_API_KEY secret (the site stores it there). The old file stays when anything is missing.

File: {v, at, f: {at, n, m: {yyyymm: [manufacturers, brand owners]}},
  r: {at, n, last, m: {yyyymm: [korea, imported, claim0..claim5]}, co: {key: [name, [month no., count, month no., count, ...]]}}}
at = ms since 1970; claims in the order of MF_CLAIM in index.html; company months are numbered from January 2000 (0).
"""
import http.client
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'mfds.json')
KEY = os.environ.get('DATAGO_API_KEY', '').strip()
BASE = os.environ.get('DATAGO_BASE', 'https://apis.data.go.kr/1471000/')  # another address only for tests
FIRMS = 'CsmtcsMfcrtrInfoService02/getCsmtcsMfcrtrInfoList02'
REPORTS = 'FtnltCosmRptPrdlstInfoService01/getRptPrdlstInq01'
ROWS, AT_ONCE, TRIES = 500, 4, 6


LINE = threading.local()


def ask(path):
    """(HTTP status, text); every thread keeps its connection open, because the server drops clients that open a new one for each page"""
    u = urllib.parse.urlsplit(BASE)
    if not getattr(LINE, 'c', None):
        LINE.c = (http.client.HTTPConnection if u.scheme == 'http' else http.client.HTTPSConnection)(u.netloc, timeout=30)
    try:
        LINE.c.request('GET', u.path + path, headers={'User-Agent': 'Mozilla/5.0'})
        r = LINE.c.getresponse()
        return r.status, r.read().decode('utf-8', 'replace')
    except Exception:
        LINE.c.close()
        LINE.c = None
        raise


def page(ep, n, tries=TRIES):
    """(rows in the whole list, rows of page n)"""
    key = KEY if '%' in KEY else urllib.parse.quote(KEY, safe='')
    path = f'{ep}?serviceKey={key}&type=json&numOfRows={ROWS}&pageNo={n}'
    for k in range(tries):
        if k:
            print(f'page {n}: {why}, asking again')
            time.sleep(5 * k)
        try:
            status, text = ask(path)
            why = f'HTTP {status}, not an answer in JSON'
        except Exception as e:
            text, why = '', f'no answer ({type(e).__name__})'
        try:
            r = json.loads(text)
            r = r.get('response') or r
            head, body = r['header'], r['body']
        except (ValueError, KeyError, TypeError, AttributeError):
            no = re.search(r'SERVICE_[A-Z_]+|LIMITED_NUMBER[A-Z_]*|UNREGISTERED[A-Z_]*|Unauthorized|Forbidden', text, re.I)
            if no:
                sys.exit(f'data.go.kr refused the request: {no.group(0)}')
            continue
        code = str(head.get('resultCode') or '')
        if code.strip('0'):
            why = f"API {code} {head.get('resultMsg', '')}"
            continue
        it = body.get('items') or []
        if isinstance(it, dict):
            it = it.get('item') or []
        return int(body.get('totalCount') or 0), it if isinstance(it, list) else [it]
    raise RuntimeError(f'page {n} of {ep.split("/")[1]}: {why}')


def everything(ep, name):
    total, first = page(ep, 1)
    pages = -(-total // ROWS)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        rest = pool.map(lambda n: page(ep, n)[1], range(2, pages + 1))
        rows = first + [x for it in rest for x in it]
    print(f'{name}: {len(rows):,} of {total:,} rows, {pages} pages')
    if not rows or len(rows) < total - 100:  # a list that grows or shrinks a little during the run is fine, a missing page is not
        raise RuntimeError(f'the list of {name} came back incomplete')
    return total, rows


def month(d):
    return d[:6] if re.fullmatch(r'[0-9]{8}', d or '') else ''


def claim(ee, spf):
    """sun protection first (SPF/PA or a UV claim), then whitening / wrinkle, hair, other"""
    t = ee or ''
    if spf or '자외선' in t:
        return 0
    w, r = '미백' in t, '주름' in t
    if w or r:
        return 1 if w and r else 2 if w else 3
    return 4 if re.search('모발|염모|탈색|탈염|탈모|두피|머리카락', t) else 5


def count_firms(rows):
    m = {}
    for x in rows:
        ym = month(x.get('ENTP_PERMIT_DATE'))
        if ym:
            m.setdefault(ym, [0, 0])[0 if '제조' in (x.get('INDUTY') or '') else 1] += 1
    return dict(sorted(m.items()))


def count_reports(rows):
    m, co, last = {}, {}, ''
    for x in rows:
        ym = month(x.get('REPORT_DATE'))
        if not ym or x.get('CANCEL_APPROVAL_YN') == 'Y':
            continue
        flag, name = x.get('REPORT_FLAG_NAME'), x.get('ENTP_NAME')
        c = m.setdefault(ym, [0] * 8)
        c[1 if flag == '수입' or (not flag and x.get('REPORT_FLAG_CODE') == 'F') else 0] += 1  # 제조/수입 counts as Korea
        c[2 + claim(x.get('EE_NAME'), x.get('SPF') or x.get('PA'))] += 1
        key = re.sub('[^0-9]', '', x.get('BIZRNO') or '') or 'n:' + re.sub(r'\s+', '', name or '')
        firm = co.setdefault(key, [name or key, {}])
        if name:
            firm[0] = name
        no = (int(ym[:4]) - 2000) * 12 + int(ym[4:]) - 1
        firm[1][no] = firm[1].get(no, 0) + 1
        last = max(last, x['REPORT_DATE'])
    return last, dict(sorted(m.items())), {k: [n, [v for pair in sorted(a.items()) for v in pair]] for k, (n, a) in sorted(co.items())}


def main():
    if not KEY:
        sys.exit('The DATAGO_API_KEY secret is missing: save the data.go.kr key on the site, then press Update again')
    try:
        with open(PATH, encoding='utf-8') as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    page(FIRMS, 1, tries=2)  # some GitHub machines cannot reach data.go.kr at all: give up soon, mfds.yml then tries another one
    n, rows = everything(FIRMS, 'firms')
    firms = {'at': int(time.time() * 1000), 'n': n, 'm': count_firms(rows)}
    n, rows = everything(REPORTS, 'reports')
    last, m, co = count_reports(rows)
    reports = {'at': int(time.time() * 1000), 'n': len(rows), 'last': last, 'm': m, 'co': co}
    for new, was, name in ((firms, old.get('f'), 'firms'), (reports, old.get('r'), 'reports')):
        if not new['m'] or was and new['n'] < was['n'] * 0.98:
            raise RuntimeError(f"far fewer {name} than in the saved file ({new['n']:,}); the old file is kept")
    out = {'v': 1, 'at': int(time.time() * 1000), 'f': firms, 'r': reports}
    with open(PATH, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print(f'Saved: reports to {last}, {len(co):,} companies')


if __name__ == '__main__':
    main()
