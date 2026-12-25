"""One-off check (branch only, removed after use): does the original filing give revenue by region? Prints candidate tables and text."""
import os, re, sys, json, gzip
sys.path.insert(0, os.path.dirname(__file__))
import dart_docs as d
KEY = os.environ.get('DART_API_KEY', '').strip(); API = 'https://opendart.fss.or.kr/api/'
ROOT = os.path.join(os.path.dirname(__file__), '..', 'data')
WANT = {'kgame': ['NC', 'Neowiz'], 'telco': ['SKT', 'LG U+'], '': ['APR'], 'kmed': ['L&C Bio']}
GEO = re.compile(r'^(국내|한국|대한민국|해외|국외|북미|미국|미주|일본|중국|대만|유럽|아시아|동남아|기타(국가|지역)?)')
for div, names in WANT.items():
    J = json.load(open(os.path.join(ROOT, div, 'dart.json'))); R = json.loads(gzip.open(os.path.join(ROOT, div, 'dart_rows.json.gz'), 'rt').read())
    for c in J['companies']:
        if c['name'] not in names: continue
        for yk in ('2025-A', '2026-3'):
            v = R.get(f"{c['corp_code']}|{yk}")
            if not v: print('##', c['name'], yk, 'no report'); continue
            x = d.download(v[0], API, KEY)
            if not x: print('##', c['name'], yk, 'no document'); continue
            txt = d.clean(x) if hasattr(d, 'clean') else x
            hits = [txt[max(0, m.start() - 80):m.start() + 160].replace('\n', ' ') for m in re.finditer(r'지역별|지역에 대한|국가별|소재지', txt)]
            print('##', c['name'], yk, v[0], 'text hits', len(hits))
            for h in hits[:12]: print('   T:', h)
            n = 0
            for t in d.tables(x):
                g = t['g']; cells = [re.sub(r'\s', '', c0) for r in g for c0 in r[:3]] + [re.sub(r'\s', '', c0) for r in g[:3] for c0 in r]
                kinds = {m.group(0) for c0 in cells for m in [GEO.match(c0)] if m}
                if len(g) > 45 or not (len(kinds) >= 2 and (re.search('지역|국가', t['c'] + t['s'] + ' '.join(g[0])) or len(kinds) >= 3)): continue
                if re.search('임원|주주|소송|특허|상표|직원|종속기업|계열회사|법인세|환율|통화|파생|리스', t['s'] + t['c'][-60:]): continue
                n += 1
                if n > 8: break
                print('   TABLE', t['s'][:30], '|', t['c'][-90:].replace('\n', ' '))
                for r in g[:10]: print('      ', [c0[:14] for c0 in r[:8]])
