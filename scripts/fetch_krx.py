"""Temporary, work branch only: read district exports of some HS codes and print them (nothing is saved)."""
import base64, gzip, json, os, re, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDUSTRIES = {}
KEY = os.environ.get('DATAGO_API_KEY', '').strip()
U = 'https://apis.data.go.kr/1220000/sigunguperprlstperacrs/getSigunguPerPrlstPerAcrs'
HS = ['901890','300490','330499','300249','391390','293499','300510','300590','330790','901839','902190','902139','300190','300120','300215','300670','340130','330510']
JOBS = [(h, s, y) for h in HS for s in ('51', '41') for y in range(2022, 2027)]
T0 = time.time()
def one(j):
    h, s, y = j
    q = urllib.parse.urlencode({'strtYymm': f'{y}01', 'endYymm': f'{y}12' if y < 2026 else '202611', 'HsSgn': h, 'sidoCd': s})
    for i in range(3):
        try:
            b = urllib.request.urlopen(U + '?serviceKey=' + (KEY if '%' in KEY else urllib.parse.quote(KEY, safe='')) + '&' + q, timeout=30).read()
            t = ET.fromstring(b); code = t.findtext('.//resultCode')
            if code not in (None, '00', '0'): raise ValueError('code ' + code)
            return j, [(x.findtext('priodTitle').strip(), x.findtext('sggNm').strip(), int(x.findtext('expUsdAmt').replace(',', '').strip() or 0)) for x in t.iter('item') if re.fullmatch(r'\d{4}\.\d\d', (x.findtext('priodTitle') or '').strip())]
        except Exception as e: err = type(e).__name__ + (str(e) if isinstance(e, ValueError) else ''); time.sleep(2 * (i + 1))
    return j, err
def go(j):
    if time.time() - T0 > 900: return
    j, r = one(j)
    if isinstance(r, str): print('BAD', j, r, flush=True); return
    d = {}
    for m, g, v in r:
        if v and any(x in g for x in ('강릉', '성남', '춘천', '원주')): d.setdefault(g, {})[m] = v
    print('OK' + json.dumps([j, d], ensure_ascii=False, separators=(',', ':')), round(time.time() - T0), flush=True)
if __name__ == '__main__':
    with ThreadPoolExecutor(4) as ex: list(ex.map(go, JOBS))
    os._exit(0)
