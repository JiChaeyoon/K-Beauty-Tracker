"""Temporary, work branch only: read district exports of some HS codes and print them (nothing is saved)."""
import base64, gzip, json, os, re, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDUSTRIES = {}
KEY = os.environ.get('DATAGO_API_KEY', '').strip()
U = 'https://apis.data.go.kr/1220000/sigunguperprlstperacrs/getSigunguPerPrlstPerAcrs'
HS = ['330499','901890','300490','300249','300290','300215','391390','293499','300510','300590','300670','330790','330410','330420','340130','901839','902190','902139','300190','300120','350790','210690','300439','300420','902519','330510','901819','901920','300610','300691']
JOBS = [(h, s, y) for h in HS for s in ('51', '41', '11') for y in range(2021, 2027)]
def one(j):
    h, s, y = j
    q = urllib.parse.urlencode({'strtYymm': f'{y}01', 'endYymm': f'{y}12' if y < 2026 else '202611', 'HsSgn': h, 'sidoCd': s})
    for i in range(6):
        try:
            b = urllib.request.urlopen(U + '?serviceKey=' + (KEY if '%' in KEY else urllib.parse.quote(KEY, safe='')) + '&' + q, timeout=60).read()
            t = ET.fromstring(b); code = t.findtext('.//resultCode')
            if code not in (None, '00', '0'): raise ValueError('code ' + code)
            return j, [(x.findtext('priodTitle').strip(), x.findtext('sggNm').strip(), int(x.findtext('expUsdAmt').replace(',', '').strip() or 0)) for x in t.iter('item') if re.fullmatch(r'\d{4}\.\d\d', (x.findtext('priodTitle') or '').strip())]
        except Exception as e: err = type(e).__name__ + (str(e) if isinstance(e, ValueError) else ''); time.sleep(2 * (i + 1))
    return j, err
if __name__ == '__main__':
    out, bad = {}, []
    with ThreadPoolExecutor(8) as ex:
        for (h, s, y), r in ex.map(one, JOBS):
            if isinstance(r, str): bad.append((h, s, y, r)); continue
            for m, g, v in r:
                if v: out.setdefault(h + '|' + g, {})[m] = v
    print('bad', len(bad), bad[:5]); z = base64.b64encode(gzip.compress(json.dumps(out, ensure_ascii=False, separators=(',', ':')).encode())).decode()
    for i in range(0, len(z), 4000): print('ZZ' + z[i:i+4000])
