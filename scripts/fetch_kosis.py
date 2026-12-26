"""Download the KOSIS (Statistics Korea) tables the site shows and write data/kosis.json (K-Beauty), data/kpop/kosis.json
(K-Pop), data/kgame/kosis.json (K-Game) or data/kmed/kosis.json (K-Medical Aesthetics), data/telco/kosis.json (Telco)
or data/net/kosis.json (Internet); the environment variable INDUSTRY (kpop, kgame, kmed, telco, net) picks all but the first.

Run by .github/workflows/kosis.yml (Update button on the site). Needs the KOSIS Open API key in the
environment variable KOSIS_API_KEY (repository secret). Standard library only.

K-Beauty tables (KOSIS orgId / tblId):
  101 DT_1KE10071  Online shopping by sales channel and product group (monthly, KRW mn)
  101 DT_1KE10081  Online cross-border direct sales by region / product group / duty-free (quarterly, KRW mn)
  101 DT_1K41012   Retail sales index by product group, 2020=100 (monthly)
  145 DT_145011_A001  Cosmetics manufacturers / responsible sellers / custom sellers (annual, MFDS)
  145 DT_145011_A004  Production by responsible sellers: firms, items, value (annual, MFDS)
  145 DT_145011_A005  Production of the top 10 responsible sellers, by rank (annual, MFDS)
  145 DT_145011_A013  Production by product type (annual, MFDS, KRW 100 mn)
K-Pop tables:
  301 DT_304Y106   Bank of Korea trade in knowledge services by content industry (quarterly, USD mn)
  101 DT_1KE10081  the same cross-border table, product group albums, videos and musical instruments
K-Game table:
  301 DT_304Y106   the same Bank of Korea table, game industry
  101 DT_1KC2020   Index of services production, game software publishing (J5821): current, constant, seasonally adjusted (monthly, 2020=100)
  301 DT_304Y105   Bank of Korea ICT services trade: game software, online / mobile / other games (quarterly, USD mn)
K-Medical Aesthetics tables:
  354 DT_HIRA47    Clinics by specialty and province: dermatology, plastic surgery (quarterly, health insurance statistics)
  101 DT_1F02001   Industrial production, shipment and inventory index, medical instruments C271 (monthly, 2020=100)
Telco and Internet tables: see TABLES below; they are kept whole, with the names KOSIS gives.
"""
import json, os, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

KEY = os.environ.get('KOSIS_API_KEY', '').strip()
INDUSTRY = os.environ.get('INDUSTRY', '').strip().replace('beauty', '')
if INDUSTRY not in ('', 'kpop', 'kgame', 'kmed', 'telco', 'net'):
    sys.exit(f'Unknown INDUSTRY {INDUSTRY!r}')
OUT = os.environ.get('KOSIS_OUT', os.path.join('data', INDUSTRY, 'kosis.json'))
BASE = 'https://kosis.kr/openapi/'


def call(path, **p):
    p.update(apiKey=KEY, format='json', jsonVD='Y')
    url = BASE + path + '?' + urllib.parse.urlencode(p)
    last = None
    for i in range(25):  # kosis.kr often resets connections or never answers; give up on a call soon and ask again
        try:
            body = urllib.request.urlopen(url, timeout=40).read().decode('utf-8', 'replace')
            d = json.loads(body)
            if isinstance(d, dict) and d.get('err'):
                raise RuntimeError(f"KOSIS error {d.get('err')}: {d.get('errMsg')}")
            return d
        except RuntimeError:
            raise
        except Exception as e:  # network / bad JSON
            last = e
            print(f'  try {i + 1}: {type(e).__name__}', flush=True)
            time.sleep(min(2 + i, 10))
    raise RuntimeError(f'KOSIS did not answer ({p.get("tblId")}): {last}')


def data(org, tbl, itm, prd, start, end, **objs):
    rows = call('Param/statisticsParameterData.do', method='getList', orgId=org, tblId=tbl, itmId=itm,
                prdSe=prd, startPrdDe=start, endPrdDe=end, **objs)
    print(f'{tbl}: {len(rows)} rows', flush=True)
    return rows


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def qkey(p):  # KOSIS quarters come as YYYY0Q
    return f'{p[:4]}Q{p[-1]}'


def cross(group, y):
    """cross-border direct sales of one product group: ({quarter: {region: [total, duty-free, other]}}, {quarter: all goods}, region names)"""
    cb, names, allg = {}, {}, {}
    for r in data('101', 'DT_1KE10081', 'T10', 'Q', '201401', f'{y}04', objL1='ALL', objL2=f'B00 {group}', objL3='C0 C1 C2'):
        q = qkey(r['PRD_DE'])
        if r['C2'] == 'B00':
            if r['C1'] == 'A0' and r['C3'] == 'C0':
                allg[q] = num(r['DT'])
            continue
        names[r['C1']] = r['C1_NM']
        v = cb.setdefault(q, {}).setdefault(r['C1'], [None] * 3)
        v[['C0', 'C1', 'C2'].index(r['C3'])] = num(r['DT'])
    return dict(sorted(cb.items())), dict(sorted(allg.items())), names


def trade(item, y):
    """Bank of Korea exports and imports of one content industry: {quarter: [exports, imports]}; AA0200 = exports, AA0300 = imports"""
    bok, flow = {}, ['0200', '0300']
    for r in data('301', 'DT_304Y106', 'ALL', 'Q', '201001', f'{y}04', objL1='ALL', objL2=f'13102836579ACC_ITEM.{item}'):
        if r['C1'][-4:] in flow:
            bok.setdefault(qkey(r['PRD_DE']), [None] * 2)[flow.index(r['C1'][-4:])] = num(r['DT'])
    return dict(sorted(bok.items()))


def kgame(y):
    """svc {month: [current, constant, seasonally adjusted]}; ict {quarter: {total|online|mobile|other: [exports, imports]}}"""
    svc, itm = {}, ['T1', 'T2', 'T3']
    for r in data('101', 'DT_1KC2020', ' '.join(itm), 'M', '200001', f'{y}12', objL1='J5821'):
        svc.setdefault(r['PRD_DE'][:6], [None] * 3)[itm.index(r['ITM_ID'])] = num(r['DT'])
    ict, flow, kind = {}, ['0200', '0300'], {'ISE1220': 'total', 'ISE1221': 'online', 'ISE1222': 'mobile', 'ISE1223': 'other'}
    for r in data('301', 'DT_304Y105', 'ALL', 'Q', '201001', f'{y}04', objL1='ALL', objL2=' '.join('13102836575ACC_ITEM.' + k for k in kind)):
        if r['C1'][-4:] in flow:
            ict.setdefault(qkey(r['PRD_DE']), {}).setdefault(kind[r['C2'][-7:]], [None] * 2)[flow.index(r['C1'][-4:])] = num(r['DT'])
    return {'bok': trade('ISF0105', y), 'svc': dict(sorted(svc.items())), 'ict': dict(sorted(ict.items()))}


def kpop(y):
    cb, allg, names = cross('B06', y)
    return {'bok': trade('ISF0103', y), 'cb': cb, 'cb_all': allg, 'cb_regions': names}


def kmed(y):
    """clinics {quarter: {derm|plastic: {province: number}}}; med {month: [production, shipments, inventory, then the same seasonally adjusted]}"""
    spec = {'1535413102140060HD0.E': 'derm', '1535413102140060HD0.8': 'plastic'}
    clin, med = {}, {}
    itm = ['생산지수(원지수)', '생산자제품 출하지수(원지수)', '생산자제품 재고지수(원지수)', '생산지수(계절조정)', '생산자제품 출하지수(계절조정)', '생산자제품 재고지수(계절조정)']
    for r in data('354', 'DT_HIRA47', 'ALL', 'Q', '200901', f'{y}04', objL1=' '.join(spec), objL2='ALL'):
        clin.setdefault(qkey(r['PRD_DE']), {}).setdefault(spec[r['C1']], {})[r['C2_NM']] = num(r['DT'])
    for r in data('101', 'DT_1F02001', 'ALL', 'M', '200001', f'{y}12', objL1='00', objL2='C271'):
        if r['ITM_NM'] in itm:
            med.setdefault(r['PRD_DE'][:6], [None] * 6)[itm.index(r['ITM_NM'])] = num(r['DT'])
    return {'clinics': dict(sorted(clin.items())), 'med': dict(sorted(med.items()))}


# Telco and Internet: (organisation, table, frequency, first period, only the items whose name holds one of these words)
TABLES = {
    'telco': [('127', 'DT_127006_' + t, 'M', f, None) for t, f in (
        ('B010', '202401'), ('B011', '202401'), ('B012', '202401'), ('B013', '202401'), ('B014', '202401'), ('B015', '202401'), ('B016', '202401'), ('B017', '202401'),
        ('B005', '201701'), ('A001', '201701'), ('A003', '201712'), ('C001', '201501'), ('C006', '202401'))]
        + [('127', 'DT_092_115_2009_S024', 'M', '200001', ('중대형컴퓨터', '중대형 컴퓨터'))],
    'net': [('101', 'DT_1KE10071', 'M', '201701', None), ('101', 'DT_1K41002', 'M', '201001', None), ('101', 'DT_1K41003', 'M', '201001', None),
        ('101', 'DT_1KE1009', 'Q', '201401', None), ('101', 'DT_1KC2020', 'M', '201001', ('호스팅', '포털')),
        ('423', 'DT_42301N_056', 'Y', '2014', None), ('423', 'DT_42301N_051', 'Y', '2014', None)]}


def some(*a, **objs):
    try:
        return data(*a, **objs)
    except RuntimeError as e:
        if 'KOSIS error 30' in str(e): return []  # nothing in these years
        raise


def whole(org, tbl, prd, start, words, y):
    """one table: {periods, rows: [{c: [codes], n: [names], i: item, u: unit, v: [one value per period]}]} in the order of KOSIS"""
    meta = call('statisticsData.do', method='getMeta', type='ITM', orgId=org, tblId=tbl)
    dims = list(dict.fromkeys(r['OBJ_ID'] for r in meta if r['OBJ_ID'] != 'ITEM'))
    objs = {f'objL{i + 1}': 'ALL' for i in range(len(dims))}
    if words:
        for i, d in enumerate(dims):
            hit = [r['ITM_ID'] for r in meta if r['OBJ_ID'] == d and any(w in r['ITM_NM'] for w in words)]
            if hit: objs[f'objL{i + 1}'] = ' '.join(hit)
        if all(v == 'ALL' for v in objs.values()):
            raise RuntimeError(f'{tbl}: no item named {words}')
    first, step = int(start[:4]), 20 if words or prd == 'Y' else 2  # KOSIS answers a long table slowly or not at all, so it is asked for two years at a time
    spans = [(max(start, f'{a}01'[:len(start)]), f'{min(a + step - 1, y)}' + {'M': '12', 'Q': '04', 'Y': ''}[prd]) for a in range(first, y + 1, step)]
    got, per = {}, set()
    with ThreadPoolExecutor(3) as ex:
        parts = list(ex.map(lambda s: some(org, tbl, 'ALL', prd, *s, **objs), spans))
    for r in (r for part in parts for r in part):
        c = [r[f'C{i}'] for i in range(1, 9) if r.get(f'C{i}')]
        n = [r[f'C{i}_NM'] for i in range(1, 9) if r.get(f'C{i}')]
        t = qkey(r['PRD_DE']) if prd == 'Q' else r['PRD_DE']
        per.add(t)
        got.setdefault((*c, r['ITM_ID']), {'c': c, 'n': n, 'i': r['ITM_NM'], 'u': r.get('UNIT_NM') or '', 'd': {}})['d'][t] = num(r['DT'])
    per = sorted(per)
    for g in got.values():
        d = g.pop('d')
        g['v'] = [int(x) if x is not None and x == int(x) else x for x in (d.get(t) for t in per)]
    return {'periods': per, 'rows': list(got.values())}


def tables(y):
    """every table of the division; one that fails keeps what the last run saved"""
    try:
        old = json.load(open(OUT, encoding='utf-8'))['tables']
    except (OSError, ValueError, KeyError):
        old = {}
    out, bad = {}, []
    for org, tbl, prd, start, words in TABLES[INDUSTRY]:
        try:
            t = whole(org, tbl, prd, start, words, y)
        except RuntimeError as e:
            print(f'::warning::{tbl}: {e}', flush=True); t = None
        if t and t['rows']: out[tbl] = t
        else:
            bad.append(tbl)
            if tbl in old: out[tbl] = old[tbl]
    if len(bad) == len(TABLES[INDUSTRY]):
        sys.exit('KOSIS gave nothing; keeping the old data file.')
    return {'tables': out}


def save(out):
    os.makedirs(os.path.dirname(OUT) or '.', exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print('Wrote', OUT, os.path.getsize(OUT), 'bytes')


def main():
    if not KEY:
        sys.exit('KOSIS_API_KEY is not set (save the KOSIS key on the site, then press Update).')
    now = datetime.now(timezone.utc)
    y = now.year
    out = {'v': 1, 'updated': now.strftime('%Y-%m-%dT%H:%M:%SZ')}

    if INDUSTRY:
        out.update({'kpop': kpop, 'kgame': kgame, 'kmed': kmed, 'telco': tables, 'net': tables}[INDUSTRY](y))
        if not all(out[k] for k in ('bok', 'cb', 'svc', 'ict', 'clinics', 'med') if k in out):
            sys.exit('A table came back empty; keeping the old data file.')
        return save(out)

    # 1. Online shopping: all goods + cosmetics, total / mobile / internet
    on = {}
    for r in data('101', 'DT_1KE10071', 'T20', 'M', '201701', f'{y}12', objL1='000 010', objL2='00 10 20'):
        v = on.setdefault(r['PRD_DE'], [None] * 4)
        i = {('000', '00'): 0, ('010', '00'): 1, ('010', '10'): 2, ('010', '20'): 3}.get((r['C1'], r['C2']))
        if i is not None:
            v[i] = num(r['DT'])
    out['online'] = dict(sorted(on.items()))

    # 2. Cross-border direct sales: cosmetics by region x (total, duty-free, other); all goods total
    out['cb'], out['cb_all'], out['cb_regions'] = cross('B09', y)

    # 3. Retail sales index: cosmetics (G33) and all retail (G0); value / volume / seasonally adjusted volume
    rs = {}
    for r in data('101', 'DT_1K41012', 'T1 T2 T3', 'M', '199501', f'{y}12', objL1='G0 G33'):
        v = rs.setdefault(r['PRD_DE'], [None] * 6)
        v[(0 if r['C1'] == 'G33' else 3) + ['T1', 'T2', 'T3'].index(r['ITM_ID'])] = num(r['DT'])
    out['retail'] = dict(sorted(rs.items()))

    # 4. MFDS cosmetics industry (annual)
    m = {}
    firms = {}
    for r in data('145', 'DT_145011_A001', 'T001 T002 T003', 'Y', '2007', str(y), objL1='00'):
        firms.setdefault(r['PRD_DE'], [None] * 3)[['T001', 'T002', 'T003'].index(r['ITM_ID'])] = num(r['DT'])
    m['firms'] = dict(sorted(firms.items()))
    prod = {}
    for r in data('145', 'DT_145011_A004', 'T001 T002 T003', 'Y', '2007', str(y), objL1='ALL'):
        prod.setdefault(r['PRD_DE'], [None] * 3)[['T001', 'T002', 'T003'].index(r['ITM_ID'])] = num(r['DT'])
    m['prod'] = dict(sorted(prod.items()))
    top = {}
    for r in data('145', 'DT_145011_A005', 'T001', 'Y', '2007', str(y), objL1='ALL'):
        k = r['C1']  # A00 = top-10 subtotal, A01..A10 = rank
        top.setdefault(r['PRD_DE'], [None] * 11)[int(k[1:])] = num(r['DT'])
    m['top10'] = dict(sorted(top.items()))
    types, tnames = {}, {}
    for r in data('145', 'DT_145011_A013', 'T001', 'Y', '2007', str(y), objL1='ALL'):
        tnames[r['C1']] = r['C1_NM']
        types.setdefault(r['PRD_DE'], {})[r['C1']] = num(r['DT'])
    m['types'] = dict(sorted(types.items()))
    m['type_names'] = dict(sorted(tnames.items()))
    out['mfds'] = m

    if not out['online'] or not out['cb'] or not out['retail'] or not m['prod']:
        sys.exit('A table came back empty; keeping the old data file.')
    save(out)


if __name__ == '__main__':
    main()
