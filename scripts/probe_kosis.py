"""Temporary: periods and items of some KOSIS tables. Prints only; never fails."""
import json, os, re, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
KEY = os.environ.get('KOSIS_API_KEY', '').strip()
WORD = re.compile('피부|성형|미용|레이저|필러|보툴|톡신|조직|이식|주름|의료용 기기|의료, 정밀|계$|합계|전국|초음파|고주파|생체재료')
def call(t, kind):
    q = urllib.parse.urlencode({'method': 'getMeta', 'type': kind, 'apiKey': KEY, 'orgId': t[0], 'tblId': t[1], 'format': 'json', 'jsonVD': 'Y'})
    for i in range(12):
        try:
            with urllib.request.urlopen('https://kosis.kr/openapi/statisticsData.do?' + q, timeout=15) as r: return json.loads(r.read().decode('utf8'))
        except Exception as e: err = type(e).__name__; time.sleep(1)
    return err
def one(t):
    out = ['## ' + ' '.join(t)]
    for kind in ('PRD', 'ITM'):
        d = call(t, kind)
        if not isinstance(d, list): out.append(f'{kind} {str(d).replace(KEY, "***")[:200]}'); continue
        if kind == 'PRD': out += [str(x) for x in d][:6]
        else:
            out.append(f'items {len(d)}'); hit = [x for x in d if WORD.search(x.get('ITM_NM', ''))]
            out += [f"  {x.get('OBJ_NM')} {x.get('OBJ_ID')} {x.get('ITM_ID')} {x.get('ITM_NM')} {x.get('UNIT_NM', '')}" for x in (d if len(d) < 40 else hit[:60])]
    return '\n'.join(out)
T = [('145', 'DT_14508_018'), ('145', 'DT_14508_020'), ('145', 'DT_14508_014'), ('354', 'DT_HIRA47'), ('354', 'DT_HIRA4K'), ('354', 'DT_354006_2021A016'), ('101', 'DT_1F02001'), ('115', 'DT_115015_004'), ('145', 'DT_145009_033'), ('358', 'DT_358004_005'), ('354', 'DT_HIRA48_1'), ('145', 'DT_14508_008')]
try:
    with ThreadPoolExecutor(4) as ex:
        for s in ex.map(one, T): print(s, flush=True)
except Exception as e: print('stopped', type(e).__name__)
