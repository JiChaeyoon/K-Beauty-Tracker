"""Temporary: first download of the K-Medical Aesthetics customs data; prints it packed into the log. Never fails."""
import base64, gzip, json, os, re, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
KEY = os.environ.get('DATAGO_API_KEY', '').strip(); K = KEY if '%' in KEY else urllib.parse.quote(KEY, safe='')
B = 'https://apis.data.go.kr/1220000/'
def get(path, **p):
    for i in range(6):
        try:
            t = urllib.request.urlopen(B + path + '?serviceKey=' + K + '&' + urllib.parse.urlencode(p), timeout=12).read().decode('utf8', 'replace')
            if '<resultCode>00' in t: return [dict(re.findall(r'<(\w+)>([^<]*)</\1>', x)) for x in re.findall(r'<item>(.*?)</item>', t, re.S)]
            err = re.sub(r'<[^>]+>', ' ', t)[:120]
        except Exception as e: err = type(e).__name__ + ' ' + str(getattr(e, 'code', ''))
        time.sleep(1 + i)
    print('FAILED', path, p, err.replace(KEY, '***'), flush=True); return None
n = lambda s: float((s or '0').replace(',', '').strip() or 0)
CN = 'ALL US CN JP TH BR VN HK TW RU AU SG ID PH MY TR AE SA GB DE FR ES IT PL MX CA KZ NL IN CO'.split()
HS = ['3002491000', '3002909000', '3002903090', '901890']
SH, T0 = int(os.environ['SHARD']), time.time()
Y = range(2015, 2027)
D = [('51', '300249'), ('51', '300290'), ('51', '330499'), ('11', '901890'), ('41', '300190'), ('41', '330499'), ('41', '901890')]
jobs = [('N', h, c, y) for h in HS for c in CN for y in Y] + [('D', h, s, y) for s, h in D for y in Y]
jobs = [j for j in jobs if j[0] == 'D' or j[2] == 'ALL'] if SH == 0 else [j for j in jobs if j[0] == 'N' and j[2] != 'ALL'][SH - 1::6]
def one(j):
    if time.time() - T0 > 600: return None
    k, h, c, y = j; e = f'{y}12' if y < 2026 else '202611'
    if k == 'D':
        r = get('sigunguperprlstperacrs/getSigunguPerPrlstPerAcrs', strtYymm=f'{y}01', endYymm=e, HsSgn=h, sidoCd=c)
        return None if r is None else [[x['priodTitle'].strip(), x['sggNm'].strip(), n(x.get('expUsdAmt')), n(x.get('impUsdAmt'))] for x in r]
    p = dict(strtYymm=f'{y}01', endYymm=e, hsSgn=h)
    r = get('Itemtrade/getItemtradeList', **p) if c == 'ALL' else get('nitemtrade/getNitemtradeList', cntyCd=c, **p)
    if r is None: return None
    a = {}
    for x in r:
        m = x.get('year', '').strip()
        if re.fullmatch(r'\d{4}\.\d\d', m): v = a.setdefault(m, [0, 0]); v[0] += n(x.get('expDlr')); v[1] += n(x.get('impDlr'))
    return a
try:
    with ThreadPoolExecutor(4) as ex: out = list(ex.map(one, jobs))
    print('jobs', len(jobs), 'failed', sum(o is None for o in out))
    b = base64.b64encode(gzip.compress(json.dumps([[j, o] for j, o in zip(jobs, out)], ensure_ascii=False).encode())).decode()
    for i in range(0, len(b), 4000): print('PACK' + b[i:i + 4000])
except Exception as e: print('stopped', type(e).__name__)
