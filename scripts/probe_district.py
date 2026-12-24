"""Temporary: look at what the customs district API (data.go.kr 15134343) returns. Prints only; never fails."""
import os, re, urllib.error, urllib.parse, urllib.request
KEY = os.environ.get('DATAGO_API_KEY', '').strip()
BASE = 'https://apis.data.go.kr/1220000/sigunguperprlstperacrs'
def get(path, hs, sido, a, b, name='HsSgn'):
    q = urllib.parse.urlencode({'serviceKey': KEY, 'strtYymm': a, 'endYymm': b, name: hs, 'sidoCd': sido})
    try:
        with urllib.request.urlopen(BASE + path + '?' + q, timeout=60) as r: s, t = r.status, r.read().decode('utf8', 'replace')
    except urllib.error.HTTPError as e: s, t = e.code, e.read().decode('utf8', 'replace')
    except Exception as e: s, t = 0, type(e).__name__
    return s, t.replace(KEY, '***').replace(urllib.parse.quote_plus(KEY), '***') if KEY else t
def items(t): return [dict(re.findall(r'<(\w+)>([^<]*)</\1>', x)) for x in re.findall(r'<item>(.*?)</item>', t, re.S)]
def main():
    print('key set:', bool(KEY))
    good = None
    for p in ('/getSigunguPerPrlstPerAcrs', '/getSigunguperprlstperacrs', '/getSigunguPerPrlstPerAcrsList', '/getSigunguperprlstperacrsList', ''):
        s, t = get(p, '300249', '51', '202609', '202611')
        print('PATH', p, s, len(t), t[:500].replace('\n', ' '))
        if '<item>' in t: good = p; break
    if good is None: return
    print('--- raw'); print(t[:2500])
    for label, hs, codes, word in (('Hugel toxin', '300249', ('51', '42'), '춘천'), ('Hugel filler', '330499', ('51', '42'), '춘천'), ('PharmaResearch', '330499', ('51', '42'), '강릉'), ('Classys', '901890', ('11',), '강남')):
        for code in codes:
            for y in (2010, 2015, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026):
                s, t = get(good, hs, code, f'{y}01', f'{y}12')
                it = items(t); m = [i for i in it if any(word in v for v in i.values())]
                print(label, code, y, s, 'rows', len(it), 'match', len(m), (t[:200].replace('\n', ' ') if not it else ''))
                if y in (2019, 2022, 2025, 2026):
                    for i in m: print('   ', i)
    for hs in ('3002491000', '3002', '300190', '300290'):
        s, t = get(good, hs, '41', '202601', '202611'); it = items(t); print('HS', hs, s, len(it), it[:3], t[:200] if not it else '')
        if hs == '300190':
            for i in it: print('   ', i)
    s, t = get(good, '330499', '51', '201901', '202611'); print('LONG', s, len(items(t)), t[:300])
if __name__ == '__main__':
    try: main()
    except Exception as e: print('stopped:', type(e).__name__, str(e).replace(KEY or '\0', '***')[:200])
