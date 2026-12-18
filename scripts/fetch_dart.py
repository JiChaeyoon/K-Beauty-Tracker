#!/usr/bin/env python3
"""Fetch income statements (and segment / region revenue) from OpenDART into data/dart.json.

Run by .github/workflows/dart.yml with the DART_API_KEY secret. Standard library only.
- Income statement lines: fnlttSinglAcntAll (consolidated, separate if a company has none).
  Q1-Q3 are 3-month figures from each report; Q4 = full year minus 9-month cumulative.
- Segment and region revenue / operating profit: XBRL notes (fnlttXbrl.xml), which DART
  has in machine-readable form only for recent reports (about 2023 on).
"""
import io, json, os, re, sys, time, zipfile, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

KEY = os.environ.get('DART_API_KEY', '').strip()
if not KEY: sys.exit('DART_API_KEY is not set')
OUT = os.path.join(os.path.dirname(__file__), '..', 'data', 'dart.json')
API = 'https://opendart.fss.or.kr/api/'
FIRST_YEAR, XBRL_FROM = 2015, 2023
META = ('rcept_no', 'bs', 'cf', 'raw')
OUT_FULL = os.path.join(os.path.dirname(__file__), '..', 'data', 'dart_full.json')
COMPANIES = [  # name, DART corp_code, stock code
    ('APR', '01190568', '278470'), ('Amorepacific', '00583424', '090430'), ("d'Alba Global", '01649204', '483650'),
    ('Cosmax', '01009789', '192820'), ('Kolmar Korea', '00939331', '161890'), ('Cosmecca Korea', '00763473', '241710')]
REPORTS = {'1': '11013', '2': '11012', '3': '11014', 'A': '11011'}
ITEMS = [  # key, standard account ids (without prefix), Korean name starts
    ('rev', ['Revenue'], ['매출액', '영업수익', '수익(매출액)', '매출']),
    ('cogs', ['CostOfSales'], ['매출원가', '영업비용']),
    ('gp', ['GrossProfit'], ['매출총이익']),
    ('sga', ['SellingGeneralAndAdministrativeExpense', 'TotalSellingGeneralAdministrativeExpenses'], ['판매비와관리비', '판매비와 관리비']),
    ('op', ['OperatingIncomeLoss'], ['영업이익']),
    ('fin_inc', ['FinanceIncome'], ['금융수익']),
    ('fin_cost', ['FinanceCosts'], ['금융비용', '금융원가']),
    ('oth_inc', ['OtherGains'], ['기타수익', '기타영업외수익']),
    ('oth_exp', ['OtherLosses'], ['기타비용', '기타영업외비용']),
    ('oth', ['NonOperatingProfitLoss'], ['기타영업외손익']),
    ('assoc', ['ShareOfProfitLossOfAssociatesAccountedForUsingEquityMethod'], ['관계기업', '지분법']),
    ('pbt', ['ProfitLossBeforeTax'], ['법인세비용차감전']),
    ('tax', ['IncomeTaxExpenseContinuingOperations'], ['법인세비용', '법인세수익']),
    ('np_all', ['ProfitLoss'], ['당기순이익', '분기순이익', '반기순이익']),
    ('np', ['ProfitLossAttributableToOwnersOfParent'], []),
    ('nci', ['ProfitLossAttributableToNoncontrollingInterests'], [])]
# Same segment under different XBRL member names over time -> one key
ALIASES = {'DailyBeauty': 'HairAndBeauty', 'Canda': 'Canada', 'OtherCountries': 'AllOtherGeographicalAreas'}
LABELS = {'CountryOfDomicile': 'Korea', 'CN': 'China', 'JP': 'Japan', 'US': 'US', 'VN': 'Vietnam', 'TW': 'Taiwan', 'HK': 'Hong Kong', 'GB': 'UK'}

def get_json(ep, **p):
    p['crtfc_key'] = KEY
    for i in range(5):
        try: return json.load(urllib.request.urlopen(API + ep + '?' + urllib.parse.urlencode(p), timeout=120))
        except Exception as e: err = e; time.sleep(3 * (i + 1))
    raise RuntimeError(f'{ep} failed: {err}')

def num(x):
    try: return int(str(x).replace(',', ''))
    except (TypeError, ValueError): return None

def pick(rows, ids, names, key):
    rows = [r for r in rows if r.get('sj_div') in ('IS', 'CIS') and 'Comprehensive' not in r['account_id']]
    for r in rows:
        if r['account_id'].split('_', 1)[-1] in ids: return r
    for r in rows:
        nm = r['account_nm'].replace(' ', '')
        if any(nm.startswith(n.replace(' ', '')) for n in names):
            if key == 'tax' and '차감' in nm: continue
            return r

aid = lambda r: r['account_id'].split('_', 1)[-1]
anm = lambda r: re.sub(r'^[ⅠⅡⅢⅣⅤⅥⅦIVX0-9]+\.', '', r['account_nm']).replace(' ', '')
DEBT = re.compile(r'차입금|사채|유동성장기부채|^(단기|장기)금융부채$')
BS_ID = [('b_assets', ['Assets'], ['자산총계']), ('b_ca', ['CurrentAssets'], ['유동자산']), ('b_nca', ['NoncurrentAssets'], ['비유동자산']),
    ('b_liab', ['Liabilities'], ['부채총계']), ('b_cl', ['CurrentLiabilities'], ['유동부채']), ('b_ncl', ['NoncurrentLiabilities'], ['비유동부채']),
    ('b_eq', ['Equity'], ['자본총계']), ('b_eqown', ['EquityAttributableToOwnersOfParent'], []), ('b_nci', ['NoncontrollingInterests'], ['비지배지분', '비지배주주지분']),
    ('b_re', ['RetainedEarnings'], ['이익잉여금']), ('b_cash', ['CashAndCashEquivalents'], ['현금및현금성자산']), ('b_inv', ['Inventories'], ['재고자산']),
    ('b_ppe', ['PropertyPlantAndEquipment', 'PropertyPlantAndEquipmentIncludingRightofuseAssets'], ['유형자산']), ('b_rou', ['RightofuseAssets'], ['사용권자산']),
    ('b_invprop', ['InvestmentProperty'], ['투자부동산'])]
def bs_items(rows):
    """Balance sheet lines. Totals by standard id (then name); receivables, payables, borrowings and
    financial assets by Korean name within their section, because companies tag them differently."""
    rows = [r for r in rows if r.get('sj_div') == 'BS' and num(r['thstrm_amount']) is not None]
    out = {}
    for key, ids, names in BS_ID:
        r = next((r for r in rows if aid(r) in ids), None) or next((r for r in rows if anm(r) in names), None)
        if r: out[key] = num(r['thstrm_amount'])
    sec = None; heads = {'CurrentAssets': 'ca', 'NoncurrentAssets': 'nca', 'CurrentLiabilities': 'cl', 'NoncurrentLiabilities': 'ncl', 'Equity': 'eq', 'EquityAttributableToOwnersOfParent': 'eq',
                         '유동자산': 'ca', '비유동자산': 'nca', '유동부채': 'cl', '비유동부채': 'ncl', '자본총계': 'eq', '자본': 'eq'}
    def add(k, v): out[k] = out.get(k, 0) + v
    for r in rows:
        i, n, v = aid(r), anm(r), num(r['thstrm_amount'])
        if i in heads or n in heads: sec = heads.get(i) or heads.get(n); continue
        if i in ('Assets', 'Liabilities', 'EquityAndLiabilities'): continue
        # the name says current / non-current where it can; otherwise the section the line sits in
        lt = bool(re.search(r'비유동|장기', n)) and '유동성장기' not in n
        cur = (not lt and bool(re.search(r'단기|유동', n))) or (not lt and sec in ('ca', 'cl'))
        if n.startswith('매출채권') and not lt and sec in ('ca', None): add('b_recv', v)
        elif sec == 'ca' and re.search(r'금융기관예치금|단기금융|금융자산|금융상품', n) and '파생' not in n: add('b_stfin', v)
        elif sec == 'nca' and (n.startswith('무형자산') or n == '영업권'): add('b_intang', v)
        elif '리스' in n and '부채' in n: add('b_lease', v)
        elif n.startswith('매입채무') and not lt and sec != 'ncl': add('b_pay', v)
        elif DEBT.search(n) and sec not in ('ca', 'nca', 'eq'):
            if lt or (sec == 'ncl' and not re.search(r'단기|유동', n)): add('b_ltdebt', v)
            elif cur: add('b_stdebt', v)
    return out

CF_ID = [('c_cfo', ['CashFlowsFromUsedInOperatingActivities'], 0), ('c_cfi', ['CashFlowsFromUsedInInvestingActivities'], 0), ('c_cff', ['CashFlowsFromUsedInFinancingActivities'], 0),
    ('c_capex', ['PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities'], -1), ('c_intang', ['PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities'], -1),
    ('c_div', ['DividendsPaidClassifiedAsFinancingActivities', 'DividendsPaid'], -1), ('c_fx', ['EffectOfExchangeRateChangesOnCashAndCashEquivalents'], 0),
    ('c_cash', ['CashAndCashEquivalentsAtEndOfPeriodCf'], 0)]
CAPEX_NM = re.compile(r'^(토지|건물|구축물|기계장치|차량운반구|시설장치|금형|건설중인자산|공구.*|.*비품|.*유형자산)의(취득|증가)$')
def cf_items(rows):
    """Cash flow lines, cumulative from the start of the year as reported. Outflows are stored as negatives."""
    rows = [r for r in rows if r.get('sj_div') == 'CF' and num(r['thstrm_amount']) is not None]
    out = {}
    for key, ids, sign in CF_ID:
        r = next((r for r in rows if aid(r) in ids), None)
        if r: v = num(r['thstrm_amount']); out[key] = -abs(v) if sign else v
    if 'c_capex' not in out:  # some older reports list purchases by asset type instead of one line
        parts = [num(r['thstrm_amount']) for r in rows if CAPEX_NM.match(anm(r))]
        if parts: out['c_capex'] = -sum(abs(v) for v in parts)
    da = [num(r['thstrm_amount']) for r in rows if '상각비' in anm(r) and '대손' not in anm(r) and aid(r).startswith('Adjustments')]
    if da: out['c_da'] = sum(da)
    return out

def raw_lines(rows):
    """Every line of a report as filed: {'is'|'bs'|'cf': [(key, account id, Korean name, amount, cumulative amount)]}."""
    out = {}
    divs = {r.get('sj_div') for r in rows}
    for st, div in (('is', 'IS' if 'IS' in divs else 'CIS'), ('bs', 'BS'), ('cf', 'CF')):
        rs = [r for r in rows if r.get('sj_div') == div]
        try: rs.sort(key=lambda r: int(r.get('ord') or 0))
        except ValueError: pass
        seen, lines = {}, []
        for r in rs:
            v = num(r.get('thstrm_amount'))
            if v is None: continue
            i, nm = aid(r), r['account_nm'].strip()
            key = i if re.match(r'^[A-Za-z]', i) else 'x:' + anm(r)
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > 1: key += f'#{seen[key]}'
            lines.append((key, i if re.match(r'^[A-Za-z]', i) else '', nm, v, num(r.get('thstrm_add_amount'))))
        out[st] = lines
    return out

def full_statements(rep, periods):
    """As-reported lines of each statement over time. Line order follows the newest report; lines that
    only older reports have are slotted in after the line they followed there."""
    order = sorted(rep, key=lambda yk: (yk[0], '4' if yk[1] == 'A' else yk[1]), reverse=True)
    out = {}
    for st in ('is', 'bs', 'cf'):
        master, info = [], {}
        for yk in order:
            prev = None
            for key, i, nm, v, cum in rep[yk]['raw'].get(st, []):
                if key not in info:
                    info[key] = (i, nm); master.insert(master.index(prev) + 1 if prev in info and prev in master else len(master) if prev else 0, key)
                prev = key
        vals = {key: [None] * len(periods) for key in master}
        for pi, p in enumerate(periods):
            y, fy = int(p[:4]), p.endswith('FY'); q = None if fy else p[-1]
            k = 'A' if fy or q == '4' else q
            if (y, k) not in rep: continue
            cur = {key: (v, cum) for key, _, _, v, cum in rep[(y, k)]['raw'].get(st, [])}
            pk = None if fy or q == '1' else str(int(q) - 1)
            prv = {key: (v, cum) for key, _, _, v, cum in rep[(y, pk)]['raw'].get(st, [])} if pk and (y, pk) in rep else None
            for key, (v, cum) in cur.items():
                level = st == 'bs' or 'AtEndOfPeriod' in key or 'AtBeginningOfPeriod' in key or re.search(r'기말|기초', info[key][1])
                if level or fy or (st == 'is' and q != '4') or (st == 'cf' and q == '1'): x = v
                elif prv is None: continue
                elif st == 'is': x = v - prv[key][1] if key in prv and prv[key][1] is not None else None  # Q4 = year - 9-month cumulative
                else: x = v - (prv[key][0] if key in prv else 0)                                             # cash flow: this report - previous report
                if x is not None: vals[key][pi] = round(x / 1e9, 2)
        lines = [{'id': info[k][0], 'ko': info[k][1], 'v': vals[k]} for k in master
                 if any(x for x in vals[k]) and 'AtBeginningOfPeriod' not in k and '기초' not in info[k][1]]
        out[st] = lines
    return out

def statements(code):
    jobs = [(y, k) for y in range(FIRST_YEAR, datetime.now().year + 1) for k in REPORTS]
    def one(j):
        y, k = j
        for fs in ('CFS', 'OFS'):
            d = get_json('fnlttSinglAcntAll.json', corp_code=code, bsns_year=y, reprt_code=REPORTS[k], fs_div=fs)
            if d.get('status') == '000': return j, fs, d['list']
            if d.get('status') != '013': break
        return j, None, None
    with ThreadPoolExecutor(4) as ex: res = list(ex.map(one, jobs))
    rep, fs_used = {}, set()
    for (y, k), fs, rows in res:
        if not rows: continue
        fs_used.add(fs); e = {'rcept_no': rows[0]['rcept_no']}
        for key, ids, names in ITEMS:
            r = pick(rows, ids, names, key)
            if r: e[key] = (num(r['thstrm_amount']), num(r.get('thstrm_add_amount')))
        e['bs'], e['cf'], e['raw'] = bs_items(rows), cf_items(rows), raw_lines(rows)
        rep[(y, k)] = e
    return rep, fs_used

def xbrl_facts(rcept_no, reprt_code):
    N = '{http://www.xbrl.org/2003/instance}'
    cache = os.environ.get('DART_CACHE'); cf = cache and os.path.join(cache, f'{rcept_no}.zip')
    z = None
    if cf and os.path.exists(cf): z = zipfile.ZipFile(cf)
    for i in range(0 if z else 5):
        try:
            b = urllib.request.urlopen(f'{API}fnlttXbrl.xml?crtfc_key={KEY}&rcept_no={rcept_no}&reprt_code={reprt_code}', timeout=300).read()
            z = zipfile.ZipFile(io.BytesIO(b))
            if cf: open(cf, 'wb').write(b)
            break
        except Exception: time.sleep(4 * (i + 1))
    if not z: print('  xbrl failed', rcept_no, flush=True); return []
    name = next((n for n in z.namelist() if n.endswith('.xbrl')), None)
    if not name: return []
    t = ET.fromstring(z.read(name)); ctx = {}
    for c in t.iter(N + 'context'):
        p = c.find(N + 'period')
        dims = [(m.get('dimension').split(':')[-1], m.text.split(':')[-1]) for m in c.iter('{http://xbrl.org/2006/xbrldi}explicitMember')]
        ctx[c.get('id')] = (p.findtext(N + 'startDate'), p.findtext(N + 'endDate'), dims)
    out = []
    for el in t:
        tag = el.tag.split('}')[1]; c = ctx.get(el.get('contextRef'))
        if not c or not c[0] or num(el.text) is None: continue
        metric = rank = None
        for m, r, test in (('rev', 0, tag == 'Revenue'), ('rev', 1, tag.startswith('SegmentRevenue')), ('rev', 2, tag.startswith('RevenueFromExternalCustomers')),
                           ('op', 0, tag in ('OperatingIncomeLoss', 'ProfitLossFromOperatingActivities')), ('op', 1, tag.startswith('SegmentOperatingIncomeLoss') or tag.startswith('SegmentOperatingProfitLoss'))):
            if test: metric, rank = m, r; break
        if not metric: continue
        dims = dict(c[2]); sep = dims.pop('ConsolidatedAndSeparateFinancialStatementsAxis', 'ConsolidatedMember')
        if sep != 'ConsolidatedMember': continue
        dims = {a: m for a, m in dims.items() if not GENERIC.match(m)}
        if len(dims) != 1: continue
        axis, mem = next(iter(dims.items()))
        grp = {'SegmentsAxis': 'seg', 'SegmentConsolidationItemsAxis': 'seg', 'GeographicalAreasAxis': 'geo', 'ProductsAndServicesAxis': 'prod'}.get(axis)
        if not grp or SKIP.match(mem): continue
        out.append((grp, metric, rank, mem, c[0], c[1], num(el.text)))
    return out

GENERIC = re.compile(r'^(OperatingSegmentsMember|ReportableSegmentsMember|SegmentsMember)$')
SKIP = re.compile(r'^(EliminationOfIntersegment|IntersegmentElimination|MaterialReconcilingItems|ReconcilingItems|ConsolidationAdjustments|AdjustmentsForReconcil|UnallocatedAmounts|CorporateAndReconciling|Total|Consolidated)', re.I)
def mem_key(m, grp=''):
    base = m if m.startswith('CountryOfDomicile') else re.sub(r'(Segments?)?(Of[A-Z].*|Member.*)$', '', m)
    base = re.sub(r'(Segments?)?Member.*$', '', base) or m
    if base.startswith('AllOther'): base = 'AllOtherGeographicalAreas' if grp == 'geo' else 'AllOther'
    return ALIASES.get(base, base)
def mem_label(k):
    if k in LABELS: return LABELS[k]
    if k.startswith('AllOther'): return 'Other'
    s = re.sub(r'(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', k).replace(' And ', ' & ')
    return s[:1].upper() + s[1:]

def add_segments(P, facts):
    """Put segment / region values into the periods of P. A group (segments, regions) is kept for a
    period only if its parts add up to total revenue, so intersegment sales, mixed member sets or
    sub-totals never show up as wrong numbers."""
    V, labels = {}, {}
    for fl in facts:
        best = {}
        for grp, metric, rank, mem, s, e, v in fl:
            k = mem_key(mem, grp); key = f'{grp}:{k}' + (':op' if metric == 'op' else '')
            if (key, s, e) in best and best[(key, s, e)] <= rank: continue
            best[(key, s, e)] = rank; labels[f'{grp}:{k}'] = mem_label(k); V[(key, s, e)] = v
    ends = {1: '03-31', 2: '06-30', 3: '09-30', 4: '12-31'}; starts = {1: '01-01', 2: '04-01', 3: '07-01', 4: '10-01'}
    keys = {k for k, _, _ in V}
    for p, d in P.items():
        y = int(p[:4]); found = {}
        for key in keys:
            if p.endswith('FY'): v = V.get((key, f'{y}-01-01', f'{y}-12-31'))
            else:
                q = int(p[-1]); v = V.get((key, f'{y}-{starts[q]}', f'{y}-{ends[q]}'))
                if v is None:
                    cur = V.get((key, f'{y}-01-01', f'{y}-{ends[q]}'))
                    prev = 0 if q == 1 else V.get((key, f'{y}-01-01', f'{y}-{ends[q-1]}'))
                    if cur is not None and prev is not None: v = cur - prev
            if v is not None: found[key] = v
        rev = d.get('rev')
        for grp in ('seg', 'geo', 'prod'):
            parts = {k: v for k, v in found.items() if k.startswith(grp + ':') and not k.endswith(':op')}
            keep = set()
            if rev and len(parts) >= 2:
                close = lambda ks: abs(sum(parts[k] for k in ks) - rev) <= 0.015 * abs(rev)
                if close(parts): keep = set(parts)
                elif len(parts) >= 3:  # one member may be a sub-total (e.g. Foreign countries)
                    for x in parts:
                        if close([k for k in parts if k != x]): keep = set(parts) - {x}; break
            for k in keep:
                d[k] = found[k]
                if k + ':op' in found: d[k + ':op'] = found[k + ':op']
    used = {k for d in P.values() for k in d if ':' in k and not k.endswith(':op')}
    order = sorted(used, key=lambda k: (['seg', 'geo', 'prod'].index(k.split(':')[0]), -max(abs(d.get(k, 0)) for d in P.values())))
    return [{'key': k, 'label': labels[k], 'group': k.split(':')[0]} for k in order]

def build(name, code, stock):
    rep, fs_used = statements(code)
    P = {}
    years = sorted({y for y, _ in rep})
    for y in years:
        for k in '123':
            if (y, k) in rep: P[f'{y}Q{k}'] = {m: v[0] for m, v in rep[(y, k)].items() if m not in META and v[0] is not None}
        a, c = rep.get((y, 'A')), rep.get((y, '3'))
        if a:
            P[f'{y}FY'] = {m: v[0] for m, v in a.items() if m not in META and v[0] is not None}
            if c: P[f'{y}Q4'] = {m: a[m][0] - c[m][1] for m in a if m not in META and m in c and a[m][0] is not None and c[m][1] is not None}
    # segments / regions from XBRL, oldest report first so newer reports win
    order = sorted([yk for yk in rep if yk[0] >= XBRL_FROM], key=lambda yk: (yk[0], '4' if yk[1] == 'A' else yk[1]))
    with ThreadPoolExecutor(3) as ex:
        facts = list(ex.map(lambda yk: xbrl_facts(rep[yk]['rcept_no'], REPORTS[yk[1]]), order))
    segs = add_segments(P, facts)
    # balance sheet: balance at each period end. cash flow: reports are cumulative, so a quarter = this report minus the previous one
    for y in years:
        cum = {k: rep[(y, k)]['cf'] for k in '123A' if (y, k) in rep}
        for k, pk, prev in (('1', f'{y}Q1', None), ('2', f'{y}Q2', '1'), ('3', f'{y}Q3', '2'), ('A', f'{y}Q4', '3'), ('A', f'{y}FY', None)):
            if (y, k) not in rep or pk not in P: continue
            P[pk].update(rep[(y, k)]['bs'])
            for m, v in cum[k].items():
                if m == 'c_cash' or pk.endswith('FY') or k == '1': P[pk][m] = v
                elif prev in cum and (m in cum[prev] or m in ('c_div', 'c_intang', 'c_da')): P[pk][m] = v - cum[prev].get(m, 0)
    per = {p: {k: round(v / 1e9, 2) for k, v in d.items()} for p, d in sorted(P.items())}
    FULL[name] = dict(full_statements(rep, sorted(P)), periods=sorted(P))
    return {'name': name, 'corp_code': code, 'stock_code': stock, 'basis': 'separate' if fs_used == {'OFS'} else 'consolidated', 'segments': segs, 'periods': per}

FULL = {}
def main():
    out = {'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'unit': 'KRW bn', 'companies': []}
    old = {}
    try: old = {c['name']: c for c in json.load(open(OUT))['companies']}
    except Exception: pass
    for name, code, stock in COMPANIES:
        try:
            c = build(name, code, stock); print(name, len(c['periods']), 'periods', len(c['segments']), 'segments', flush=True)
        except Exception as e:
            print(name, 'FAILED:', e, '- keeping old data', flush=True); c = old.get(name)
        if c: out['companies'].append(c)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f: json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    # every line as filed, for the "As reported" view; a company that failed this time keeps its old lines
    full = {}
    try: full = json.load(open(OUT_FULL))['companies']
    except Exception: pass
    full.update(FULL)
    with open(OUT_FULL, 'w', encoding='utf-8') as f: json.dump({'updated': out['updated'], 'unit': 'KRW bn', 'companies': full}, f, ensure_ascii=False, separators=(',', ':'))

if __name__ == '__main__': main()
