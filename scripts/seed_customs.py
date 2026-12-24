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
Y = [('202501', '202512'), ('202601', '202611')]
J = [('N', h, c, y) for h in ('3002491000', '901890') for c in 'ALL US BR JP CN TH VN RU TW'.split() for y in Y] + [('D', h, s, y) for h, s in (('330499', '51'), ('901890', '11'), ('300249', '51'), ('300190', '41')) for y in Y]
def one(j):
    k, h, c, (a, b) = j; t = time.time()
    if k == 'D': r = get('sigunguperprlstperacrs/getSigunguPerPrlstPerAcrs', strtYymm=a, endYymm=b, HsSgn=h, sidoCd=c)
    elif c == 'ALL': r = get('Itemtrade/getItemtradeList', strtYymm=a, endYymm=b, hsSgn=h)
    else: r = get('nitemtrade/getNitemtradeList', cntyCd=c, strtYymm=a, endYymm=b, hsSgn=h)
    return r is not None, round(time.time() - t, 1)
for i in range(3):
    t = time.time()
    with ThreadPoolExecutor(4) as ex: o = list(ex.map(one, J))
    print('TIMED', len(J), 'calls', round(time.time() - t, 1), 's; failed', sum(not x for x, _ in o), 'slowest', max(x for _, x in o), flush=True)
