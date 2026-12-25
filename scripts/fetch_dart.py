#!/usr/bin/env python3
"""Fetch income statements (and segment / region revenue) from OpenDART into data/dart.json.

Run by .github/workflows/dart.yml with the DART_API_KEY secret. Standard library only.
- Income statement lines: fnlttSinglAcntAll (consolidated, separate if a company has none).
  Q1-Q3 are 3-month figures from each report; Q4 = full year minus 9-month cumulative.
- Segment and region revenue / operating profit: XBRL notes (fnlttXbrl.xml), which DART
  has in machine-readable form only for recent reports (about 2023 on).
"""
import gzip, io, json, os, re, sys, time, zipfile, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dart_docs as docs

KEY = os.environ.get('DART_API_KEY', '').strip()
if not KEY: sys.exit('DART_API_KEY is not set')
# INDUSTRY picks the companies: '' = K-Beauty (data/dart.json), 'kpop' = K-Pop (data/kpop/dart.json), 'kgame' = K-Game (data/kgame/dart.json), 'kmed' = K-Medical Aesthetics (data/kmed/dart.json), 'telco' = Telco, 'net' = Internet (Coupang files with the SEC, not here)
INDUSTRY = os.environ.get('INDUSTRY', '').strip().replace('beauty', '')
if INDUSTRY not in ('', 'kpop', 'kgame', 'kmed', 'telco', 'net'): sys.exit(f'Unknown INDUSTRY {INDUSTRY!r}')
DATA = os.path.join(os.path.dirname(__file__), '..', 'data', INDUSTRY)
OUT = os.path.join(DATA, 'dart.json')
API = 'https://opendart.fss.or.kr/api/'
FIRST_YEAR, XBRL_FROM = 2015, 2023
META = ('rcept_no', 'bs', 'cf', 'raw')
OUT_FULL = os.path.join(DATA, 'dart_full.json')
COMPANIES = [  # name, DART corp_code, stock code
    ('APR', '01190568', '278470'), ('Amorepacific', '00583424', '090430'), ("d'Alba Global", '01649204', '483650'),
    ('Cosmax', '01009789', '192820'), ('Kolmar Korea', '00939331', '161890'), ('Cosmecca Korea', '00763473', '241710')]
if INDUSTRY == 'kpop':  # DART corp_code None = looked up by stock code
    COMPANIES = [('HYBE', None, '352820'), ('SM Entertainment', None, '041510'), ('JYP Entertainment', None, '035900'), ('YG Entertainment', None, '122870')]
if INDUSTRY == 'kgame':
    COMPANIES = [('Krafton', None, '259960'), ('NC', None, '036570'), ('Netmarble', None, '251270'), ('Pearl Abyss', None, '263750'), ('Shift Up', None, '462870'),
        ('Com2uS', None, '078340'), ('Neowiz', None, '095660'), ('Devsisters', None, '194480')]
if INDUSTRY == 'kmed':
    COMPANIES = [('PharmaResearch', None, '214450'), ('Classys', None, '214150'), ('Hugel', None, '145020'), ('L&C Bio', None, '290650')]
if INDUSTRY == 'telco':
    COMPANIES = [('SKT', None, '017670'), ('KT', None, '030200'), ('LG U+', None, '032640')]
if INDUSTRY == 'net':
    COMPANIES = [('Naver', None, '035420'), ('Kakao', None, '035720')]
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
if os.environ.get('INDUSTRY', '').strip() == 'kgame':
    ALIASES.update({'KR': 'CountryOfDomicile', 'Tw': 'TW', 'Vn': 'VN', 'De': 'DE', 'Ky': 'KY', 'Gamemember': 'Game', 'GameBusiness': 'Game', 'RentalBusiness': 'Rental', 'Pc': 'PC',
                    'Broadcastcontentproductionmember': 'BroadcastContentProduction', 'Vfxandnewmediamember': 'VfxAndNewMedia', 'Vfxandnewmedia': 'VfxAndNewMedia'})
    LABELS.update({'DE': 'Germany', 'KY': 'Cayman Islands', 'AmericaEurope': 'Americas & Europe', 'ForeignCountries': 'Overseas', 'Game': 'Games', 'PC': 'PC', 'Online': 'PC / online',
                   'BroadcastContentProduction': 'Broadcast content', 'VfxAndNewMedia': 'VFX & new media', 'PerformanceAndPerformancePlanning': 'Concerts'})

def get_json(ep, **p):
    p['crtfc_key'] = KEY
    for i in range(5):
        try: return json.load(urllib.request.urlopen(API + ep + '?' + urllib.parse.urlencode(p), timeout=40))
        except Exception as e: err = e; time.sleep(3 * (i + 1))
    raise RuntimeError(f'{ep} failed: {err}')

def corp_codes():
    """stock code -> DART corp_code, from DART's company list."""
    for i in range(5):
        try: b = urllib.request.urlopen(f'{API}corpCode.xml?crtfc_key={KEY}', timeout=120).read(); z = zipfile.ZipFile(io.BytesIO(b)); break
        except Exception as e: err = type(e).__name__; time.sleep(3 * (i + 1))
    else: raise RuntimeError(f'corpCode failed: {err}')
    return {c.findtext('stock_code').strip(): c.findtext('corp_code') for c in ET.fromstring(z.read(z.namelist()[0])).iter('list') if (c.findtext('stock_code') or '').strip()}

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
DEBT = re.compile(r'차입금|차입부채|사채|유동성장기부채|^(단기|장기)금융부채$')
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
        lt = bool(re.search(r'비유동|장기', n)) and not n.startswith('유동') and '유동성장기' not in n
        cur = (not lt and bool(re.search(r'단기|유동', n))) or (not lt and sec in ('ca', 'cl'))
        if re.match('(유동|단기)?매출채권', n) and not lt and sec in ('ca', None): add('b_recv', v)
        elif sec == 'ca' and re.search(r'금융기관예치금|단기금융|금융자산|금융상품|^(단기|유동)투자자산$', n) and '파생' not in n: add('b_stfin', v)
        elif sec == 'nca' and (n.startswith('무형자산') or n in ('영업권', '영업권이외의무형자산', '기타무형자산')): add('b_intang', v)
        elif '리스' in n and '부채' in n: add('b_lease', v)
        elif re.match('(유동|단기)?매입채무', n) and not lt and sec != 'ncl': add('b_pay', v)
        elif DEBT.search(n) and sec not in ('ca', 'nca', 'eq'):
            if lt or (sec == 'ncl' and not re.search(r'단기|유동', n)): add('b_ltdebt', v)
            elif cur: add('b_stdebt', v)
    if 'b_stdebt' not in out and 'b_ltdebt' not in out:  # borrowings given only inside one line of financial liabilities (Cosmax 2024)
        for k, nm in (('b_stdebt', '유동금융부채'), ('b_ltdebt', '비유동금융부채')):
            r = next((r for r in rows if anm(r) == nm), None)
            if r and any(re.search('전환상환우선주|단기금융부채', anm(x)) for x in rows): out[k] = num(r['thstrm_amount'])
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
    da = [num(r['thstrm_amount']) for r in rows if '상각비' in anm(r) and '대손' not in anm(r) and (aid(r).startswith('Adjustments') or not re.match('[A-Z]', aid(r)))]
    if da: out['c_da'] = sum(da)
    return out

BS_BLOCK = {'CurrentAssets': 'ca', 'NoncurrentAssets': 'nca', 'Assets': 'as', 'CurrentLiabilities': 'cl', 'NoncurrentLiabilities': 'ncl', 'Liabilities': 'li', 'Equity': 'eq', 'EquityAndLiabilities': 'el',
    '유동자산': 'ca', '비유동자산': 'nca', '자산총계': 'as', '유동부채': 'cl', '비유동부채': 'ncl', '부채총계': 'li', '자본총계': 'eq', '부채와자본총계': 'el', '자본과부채총계': 'el', '부채및자본총계': 'el'}
CF_TAIL = re.compile(r'^(EffectOfExchangeRate|IncreaseDecreaseInCash|CashAndCashEquivalentsAt)')
CF_TAIL_NM = re.compile(r'^(기초|기말|분기말|반기말|당기말).*현금|환율변동|현금및현금성자산의?(순)?증|현금의(순)?증|외화환산으로인한현금|외화표시현금')
IS_RANK = [r'EarningsPerShare|EarningsLossPerShare|주당', r'^ComprehensiveIncome|총포괄', r'OtherComprehensive|^GainsLosses|포괄', r'^Revenue|^매출액|^영업수익|^수익\(매출액\)|^매출$', r'^CostOfSales|^매출원가',
    r'^GrossProfit|^매출총이익', r'SellingGeneral|^판매비', r'^OperatingIncomeLoss|^영업이익|^영업손익', r'^Other(Gains|Income)|^기타수익|^기타이익', r'^Other(Losses|Expense)|^기타비용|^기타손실', r'NonOperating|기타영업외',
    r'^FinanceIncome|^금융수익', r'^FinanceCosts|^금융비용|^금융원가', r'Associates|EquityMethod|관계기업|지분법', r'ProfitLossBeforeTax|법인세비용차감전|법인세차감전', r'^IncomeTax|^법인세',
    r'ContinuingOperations|계속영업', r'Discontinued|중단영업', r'^ProfitLoss$|순이익$|순손익$|순이익\(손실\)$', r'^ProfitLossAttributableToOwners|지배기업', r'^ProfitLossAttributableToNon|비지배']
IS_POS = [103, 102, 101, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17]
def is_rank(i, n):
    for rx, pos in zip(IS_RANK, IS_POS):
        if re.search(rx, i) or re.search(rx, n): return pos
    return 7.5

def raw_lines(rows):
    """Every line of a report as filed: {'is'|'bs'|'cf': [(key, account id, Korean name, amount, cumulative amount, block)]}.
    DART returns recent reports sorted by account code inside each section, not in statement order, so sections are
    put back in the usual order (assets, liabilities, equity / operating, investing, financing) and a scrambled
    income statement is sorted into the standard sequence."""
    out = {}
    divs = {r.get('sj_div') for r in rows}
    for st, div in (('is', 'IS' if 'IS' in divs else 'CIS'), ('bs', 'BS'), ('cf', 'CF')):
        rs = [r for r in rows if r.get('sj_div') == div and num(r.get('thstrm_amount')) is not None]
        std = lambda r: aid(r) if re.match(r'^[A-Za-z]', aid(r)) else ''
        if st == 'is':
            first = next((n for n, r in enumerate(rs) if is_rank(std(r), anm(r)) == 0), 0)
            if first > 2: rs = sorted(rs, key=lambda r: is_rank(std(r), anm(r)))
            tagged = [('p', r) for r in rs]
        elif st == 'bs':
            blk, tagged = 'ca', []
            for r in rs:
                b = BS_BLOCK.get(std(r)) or BS_BLOCK.get(anm(r))
                if b: blk = b
                elif blk == 'li' and (std(r) in ('EquityAttributableToOwnersOfParent', 'IssuedCapital') or anm(r) in ('자본금', '지배기업소유주지분', '지배기업의소유주에게귀속되는자본')): blk = 'eq'
                tagged.append((blk, r))
            tagged.sort(key=lambda t: ['ca', 'nca', 'as', 'cl', 'ncl', 'li', 'eq', 'el'].index(t[0]))
        else:
            blk, tagged = 'o', []
            for r in rs:
                i, n = std(r), anm(r)
                if CF_TAIL.match(i) or (not i and CF_TAIL_NM.search(n)): tagged.append(('t', r)); continue
                m = re.match(r'CashFlowsFromUsedIn(O|I|F)\w+Activities$', i) or re.match(r'^(영업|투자|재무)활동.*현금흐름$', n)
                if m: blk = {'O': 'o', 'I': 'i', 'F': 'f', '영업': 'o', '투자': 'i', '재무': 'f'}[m.group(1)]
                tagged.append((blk, r))
            tail = lambda r: 0 if 'Before' in aid(r) else 1 if 'Effect' in aid(r) or '환율' in anm(r) or '외화' in anm(r) else 3 if 'AtEnd' in aid(r) or re.match('기말|분기말|반기말|당기말', anm(r)) else 2
            tagged.sort(key=lambda t: ('oift'.index(t[0]), tail(t[1]) if t[0] == 't' else 0))
        seen, lines = {}, []
        for blk, r in tagged:
            i = std(r); key = blk + '|' + (i or 'x:' + anm(r))
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > 1: key += f'#{seen[key]}'
            lines.append((key, i, r['account_nm'].strip(), num(r['thstrm_amount']), num(r.get('thstrm_add_amount')), blk))
        out[st] = lines
    return out

def full_statements(rep, periods, name=None, again={}):
    """As-reported lines of each statement over time. Line order follows the newest report; lines that only older
    reports have are slotted in after the line they followed there. Lines with the same name in the same section
    that never appear in the same period (a company changing the account code) are joined into one row."""
    order = sorted(rep, key=lambda yk: (yk[0], '4' if yk[1] == 'A' else yk[1]), reverse=True)
    out = {}
    for st in ('is', 'bs', 'cf'):
        master, info, age = [], {}, {}
        for n, yk in enumerate(order):
            prev = None
            for key, i, nm, v, cum, blk in rep[yk]['raw'].get(st, []):
                if key not in info:
                    info[key] = (i, nm, blk); age[key] = n
                    same = [n for n, k in enumerate(master) if info[k][2] == blk and k != key]
                    if prev is not None and info[prev][2] == blk: master.insert(master.index(prev) + 1, key)
                    elif prev is not None: master.insert(same[-1] + 1 if same else master.index(prev) + 1, key)  # first line of a section: keep sections together
                    else:  # first line of an older report: start of its section
                        at = next((n for n, k in enumerate(master) if info[k][2] == blk), len(master)); master.insert(at, key)
                prev = key
        vals = {key: [None] * len(periods) for key in master}
        for pi, p in enumerate(periods):
            y, fy = int(p[:4]), p.endswith('FY'); q = None if fy else p[-1]
            k = 'A' if fy or q == '4' else q
            if (y, k) not in rep: continue
            cur = {l[0]: (l[3], l[4]) for l in rep[(y, k)]['raw'].get(st, [])}
            pk = None if fy or q == '1' else str(int(q) - 1)
            prv = {l[0]: (l[3], l[4]) for l in rep[(y, pk)]['raw'].get(st, [])} if pk and (y, pk) in rep else None
            if st == 'is' and q == '4' and (name, p) in RESTATED: prv = {l[0]: (l[3], l[4]) for l in again[p]['raw'].get(st, [])} if p in again else None  # nine months as restated a year later
            for key, (v, cum) in cur.items():
                level = st == 'bs' or 'AtEndOfPeriod' in key or 'AtBeginningOfPeriod' in key or re.search(r'기말|기초', info[key][1])
                if level or fy or (st == 'is' and q != '4') or (st == 'cf' and q == '1'): x = v
                elif prv is None: continue
                elif st == 'is': x = v - prv[key][1] if key in prv and prv[key][1] is not None else None  # Q4 = year - 9-month cumulative
                else: x = v - (prv[key][0] if key in prv else 0)                                             # cash flow: this report - previous report
                if x is not None: vals[key][pi] = round(x / 1e9, 2)
        keep, byname = [], {}
        for k in master:
            if not any(vals[k]) or 'AtBeginningOfPeriod' in k or '기초' in info[k][1]: continue
            nm = (info[k][2], re.sub(r'[\s()·ㆍ,.-]', '', info[k][1]))
            size = lambda x: max(abs(v) for v in vals[x] if v is not None)
            twin = next((x for x in master if x.split('#')[0] == k.split('#')[0] and x != k and any(vals[x]) and size(x) > 5 * size(k)), None)  # a report with two lines of this name, e.g. cash of the finance and of the other businesses (Kakao): the large one continues the row
            tgt = next((t for t in ([] if twin else byname.get(nm, [])) if not any(a is not None and b is not None for a, b in zip(vals[t], vals[k]))), None)
            if tgt:
                vals[tgt] = [a if a is not None else b for a, b in zip(vals[tgt], vals[k])]
                if age[k] < age[tgt]: info[tgt] = info[k]; age[tgt] = age[k]  # show the newest code and name
            else:
                keep.append(k)
                if not twin: byname.setdefault(nm, []).append(k)
        out[st] = [{'id': info[k][0], 'ko': info[k][1], 'v': vals[k]} for k in keep]
    return out

def filed(code):
    """{(year, report key): (receipt number, filing date, only an attachment corrected)} of the newest version of every periodic report, from one list per company; {} if DART does not give it."""
    out, n, pages = {}, 1, 1
    try:
        while n <= pages:
            d = get_json('list.json', corp_code=code, bgn_de=f'{FIRST_YEAR}0101', end_de=datetime.now().strftime('%Y%m%d'), pblntf_ty='A', last_reprt_at='Y', page_count=100, page_no=n)
            if d.get('status') != '000': return {}
            for x in d['list']:
                m = re.search(r'(사업|반기|분기)보고서\s*\((\d{4})\.(\d{2})\)', x['report_nm'])
                k = m and ('A' if m[1] == '사업' else '2' if m[1] == '반기' else {'03': '1', '09': '3'}.get(m[3]))
                if k and x['rcept_no'] > out.get((int(m[2]), k), ('',))[0]: out[(int(m[2]), k)] = (x['rcept_no'], x['rcept_dt'], '[첨부' in x['report_nm'])
            pages = int(d.get('total_page') or 1); n += 1
    except Exception as e: print('  report list failed', type(e).__name__, flush=True); return {}
    return out if len(out) >= 4 else {}

def statements(code):
    jobs = [(y, k) for y in range(FIRST_YEAR, datetime.now().year + 1) for k in REPORTS]
    have = {} if RAW_IN else filed(code)
    if have: jobs = [j for j in jobs if j in have]  # the others are not filed yet
    recent = sorted(have, key=lambda j: (j[0], '123A'.index(j[1])))[-4:]
    def one(j):
        # A report already read is not asked for again until a corrected version (new receipt number) is filed; the last 4 quarters are always asked for again
        key, no = f'{code}|{j[0]}-{j[1]}', have.get(j, ('', '', False))
        kept = ROWS.get(key) if no[0] and ROWS.get(key, [None])[0] == no[0] else None
        if kept and j not in recent: return j, kept[1], kept[2]
        res = ask(j)
        if kept and not res[2]: return j, kept[1], kept[2]  # no answer this time
        if not no[0] or res[1] == 'error': return res
        if res[2] and res[2][0].get('rcept_no') != no[0] and not no[2]:  # DART still gives the figures from before the correction: ask again next time (a corrected attachment has no figures of its own)
            print('  not the newest version yet:', key, flush=True); return res
        if res[2] or (datetime.now() - datetime.strptime(no[1], '%Y%m%d')).days > 60:  # no statements soon after filing can still change
            new = [no[0], res[1], res[2] and [{f: r.get(f) for f in RAW_F} for r in res[2]]]
            if new != kept: ROWS[key] = new; NEWROWS.append(key)
        return res
    def ask(j):
        y, k = j
        for fs in ('CFS', 'OFS'):
            d = get_json('fnlttSinglAcntAll.json', corp_code=code, bsns_year=y, reprt_code=REPORTS[k], fs_div=fs)
            if d.get('status') == '000': return j, fs, d['list']
            if d.get('status') != '013': return j, 'error', None  # e.g. the daily limit: not remembered
        return j, None, None
    if RAW_IN: res = [((int(j.split('-')[0]), j.split('-')[1]), fs, rows) for j, (fs, rows) in RAW_IN[code].items()]
    else:
        with ThreadPoolExecutor(4) as ex: res = list(ex.map(one, jobs))
    if RAW_OUT is not None: RAW_OUT[code] = {f'{y}-{k}': (fs, [{f: r.get(f) for f in RAW_F} for r in rows]) for (y, k), fs, rows in res if rows}
    rep, fs_used = {}, set()
    for (y, k), fs, rows in res:
        if not rows: continue
        fs_used.add(fs); e = {'rcept_no': rows[0]['rcept_no']}
        for key, ids, names in ITEMS:
            r = pick(rows, ids, names, key)
            if r: e[key] = (num(r['thstrm_amount']), num(r.get('thstrm_add_amount')))
        e['bs'], e['cf'], e['raw'] = bs_items(rows), cf_items(rows), raw_lines(rows)
        complete(rows, e)
        rep[(y, k)] = e
    return rep, fs_used

def complete(rows, e):
    """What the report gives but the standard reading above missed, because a company used another code, another name or two lines. Every value here is tied to a total of the same report."""
    inc, F = [r for r in rows if r.get('sj_div') in ('IS', 'CIS')], ('thstrm_amount', 'thstrm_add_amount')
    pair = lambda r: (num(r['thstrm_amount']), num(r.get('thstrm_add_amount')))
    find = lambda rx: next((r for r in inc if re.match(rx, anm(r)) and num(r['thstrm_amount']) is not None), None)
    for k, rx in (('np_all', r'연결?(당기|반기|분기)연?결?순(이익|손익)'), ('pbt', r'(계속영업)?법인세(비용)?차감전'), ('tax', r'계속(영업|사업)법인세비용')):
        r = find(rx) if k not in e else None
        if r: e[k] = pair(r)
    if 'np_all' not in e and 'np' in e and 'nci' in e: e['np_all'] = tuple(None if None in x else sum(x) for x in zip(e['np'], e['nci']))
    if 'tax' in e and 'pbt' in e and 'np_all' in e and None not in (e['tax'][0], e['pbt'][0], e['np_all'][0]) and e['tax'][0] < 0 and e['pbt'][0] + e['tax'][0] == e['np_all'][0]:
        e['tax'] = tuple(None if v is None else -v for v in e['tax'])  # the expense is written as a deduction
    if 'np_all' in e: owners(inc, e, F)
    if 'tax' not in e and 'pbt' in e and 'np_all' in e and not any('중단' in r['account_nm'] and num(r['thstrm_amount']) for r in inc): e['tax'] = tuple(None if None in x else x[0] - x[1] for x in zip(e['pbt'], e['np_all']))
    r = find('관계기업투자손실$')
    if r and 'assoc' in e: e['assoc'] = tuple(None if v is None else -v for v in pair(r))  # a loss written without a minus sign
    if INDUSTRY == 'kgame' and 'rev' in e and 'op' in e and ('gp' not in e or e['gp'][0] == e['rev'][0]) and None not in (e['rev'][0], e['op'][0]):  # game companies give one line of operating expenses under several codes: the notes list what is in it
        e['sga'] = tuple(None if None in x else x[0] - x[1] for x in zip(e['rev'], e['op']))
    if INDUSTRY == 'net' and 'sga' not in e and 'rev' in e and 'op' in e and any(aid(r) == 'OperatingExpense' for r in inc):  # one line of operating expenses: the notes split it
        e['sga'] = tuple(None if None in x else x[0] - x[1] for x in zip(e['rev'], e['op']))
    non_operating(inc, e)
    b, c = e['bs'], e['cf']
    bs, cf = ([r for r in rows if r.get('sj_div') == d] for d in ('BS', 'CF'))
    if 'b_eqown' not in b and 'b_eq' in b:
        if 'b_nci' in b: b['b_eqown'] = b['b_eq'] - b['b_nci']
        elif not any('비지배' in r['account_nm'] or '소수주주' in r['account_nm'] for r in bs): b['b_eqown'] = b['b_eq']
    line = lambda rx: next((num(r['thstrm_amount']) for r in cf if re.fullmatch(rx, anm(r)) and num(r['thstrm_amount']) is not None), None)
    for k, rx in (('c_cfo', '영업활동(으로인한|으로부터의)?현금흐름'), ('c_capex', '유형자산(및투자부동산)?의+취득'), ('c_intang', '무형자산의취득'), ('c_div', '배당[금급]?의?지급|현금배당'), ('c_cash', '(기말|당기말|반기말|분기말)의?(연결)?(재무상태표상의?)?현금및현금성자산')):
        v = line(rx) if k not in c else None
        if v is not None: c[k] = v if k in ('c_cfo', 'c_cash') else -abs(v)
    if 'c_cff' not in c and any(aid(r) == 'CashFlowsFromUsedInFinancingActivities' for r in cf) and 'c_cfo' in c: c['c_cff'] = 0  # the line is there, left empty
    if 'c_da' not in c:  # shown on the income statement by nature of expense (SKT)
        da = [pair(r) for r in inc if r.get('sj_div') == ('IS' if any(x.get('sj_div') == 'IS' for x in inc) else 'CIS') and re.fullmatch('감가상각비|무형자산상각비|감가상각비및무형자산상각비', anm(r)) and num(r['thstrm_amount'])]
        if da: c['c_da'] = sum(abs(x[1] if x[1] is not None else x[0]) for x in da)
    fx = [r for r in cf if re.search(r'환율변동|외화환산으로인한현금', anm(r)) and '반영전' not in anm(r) and num(r['thstrm_amount']) is not None]
    if 'c_fx' not in c and len(fx) == 1: c['c_fx'] = num(fx[0]['thstrm_amount'])  # the line by its name, where the company gave it no code
    cash = [num(r['thstrm_amount']) for r in bs if anm(r).startswith('현금및현금성자산') and num(r['thstrm_amount']) is not None]
    end, same = c.get('c_cash'), lambda x, y: abs(x - y) <= 2e6
    first = next((num(r['thstrm_amount']) for r in cf if aid(r) == 'CashAndCashEquivalentsAtBeginningOfPeriodCf'), None)
    if 'c_cff' not in c and None not in (end, first) and 'c_cfo' in c and 'c_cfi' in c: c['c_cff'] = end - first - c['c_cfo'] - c['c_cfi'] - c.get('c_fx', 0)  # what is left of the change in cash
    if end is not None and cash:
        if end < 0 and same(-end, sum(cash)): c['c_cash'] = end = -end
        if same(sum(cash), end): b['b_cash'] = sum(cash)  # finance and other businesses on two lines (Kakao 2020-2024)
        else:
            got = {aid(r): num(r['thstrm_amount']) for r in cf}
            start, move = got.get('CashAndCashEquivalentsAtBeginningOfPeriodCf'), got.get('IncreaseDecreaseInCashAndCashEquivalents')
            if start is not None and move is not None and same(start + move, sum(cash)): c['c_cash'] = sum(cash)  # the closing line repeats the opening one (JYP 1Q21)

FIN_IN, FIN_OUT = r'(기타)?금융수익$', r'금융(비용|원가)$'
OTH_IN, OTH_OUT = [r'기타(영업외)?(수익|이익)$', r'기타영업외수익$', r'영업외수익$', r'기타영업수익$'], [r'기타(영업외)?(비용|손실)$', r'기타영업외비용$', r'영업외비용$', r'기타영업비용$']
ASSOC = re.compile(r'지분법|관계기업|공동기업')
def non_operating(inc, e):
    """Finance, other and associate lines between operating and pre-tax profit. Companies name them in many ways, give totals next to their parts, and write costs with or without a minus sign,
    so the lines are taken in the combination that leads exactly from operating profit to pre-tax profit; without one, the standard reading stays."""
    if any(k not in e or e[k][0] is None for k in ('op', 'pbt')): return
    at = lambda rx: next((i for i, r in enumerate(inc) if re.match(rx, anm(r))), None)
    rows = [r for r in inc if num(r['thstrm_amount']) is not None and '포괄' not in r['account_nm'] and '자본변동' not in r['account_nm'] and 'Comprehensive' not in r['account_id']]
    pair = lambda r: (num(r['thstrm_amount']), num(r.get('thstrm_add_amount')))
    def options(rxs): return [pair(r) for rx in rxs for r in rows if re.fullmatch(rx.rstrip('$'), anm(r))][:4]
    uniq = lambda x: list(dict.fromkeys(x))
    none = [(0, 0)]
    fi, fc = uniq(options([FIN_IN])) or none, uniq(options([FIN_OUT])) or none
    oi, oo = uniq(options(OTH_IN)) or none, uniq(options(OTH_OUT)) or none
    for more, rx in ((fi, r'이자수익|배당금?수익'), (fc, r'이자비용')):  # interest shown on a line of its own next to finance income (Naver)
        for r in rows:
            if re.fullmatch(rx, anm(r)) and pair(r) not in more: more += [tuple(None if None in x else sum(x) for x in zip(m, pair(r))) for m in list(more)]
    eq = [r for r in rows if ASSOC.search(anm(r)) and not re.search('처분|손상', anm(r))]
    up = [pair(r) for r in eq if re.search('이익$', anm(r))]; down = [pair(r) for r in eq if re.search('손실$', anm(r))]; net = [pair(r) for r in eq if not re.search('이익$|손실$', anm(r))]
    add = lambda a, b, s: tuple(None if None in x else x[0] + s * x[1] for x in zip(a, b))
    zero = (0, 0)
    assoc = uniq(net + ([add(up[0], down[0], -1), add(up[0], down[0], 1)] if up and down else []) + up + down + [tuple(None if v is None else -v for v in d) for d in down]) + [None]
    for i in (0, 1):  # the three-month column, else the year to date
        a, b = e['op'][i], e['pbt'][i]
        if a is None or b is None: continue
        for eqv in assoc:
            for sign in (1, -1):
                for w in fi:
                    for x in fc:
                        for y in oi:
                            for z in oo:
                                if None in (w[i], x[i], y[i], z[i]) or (eqv and eqv[i] is None): continue
                                if abs(a + w[i] - sign * x[i] + y[i] - sign * z[i] + (eqv[i] if eqv else 0) - b) > 3e6: continue
                                cost = lambda t: tuple(None if v is None else sign * v for v in t)
                                e.pop('oth', None); found = {'fin_inc': w, 'fin_cost': cost(x), 'oth_inc': y, 'oth_exp': cost(z), 'assoc': eqv}
                                for k, v in found.items():
                                    if v is not None and v is not none[0]: e[k] = v
                                    elif k == 'assoc' and not any(num(r['thstrm_amount']) for r in eq): e[k] = zero  # no such line: nothing to report
                                return

def owners(inc, e, F):
    """Net profit of the owners and of minority shareholders: the lines between total net profit and comprehensive income that add up to total net profit."""
    T, near = e['np_all'], lambda x, t: abs(x - t) <= max(2e6, abs(t) * 1e-5)
    fits = lambda i: None not in (e['np'][i], e['nci'][i], T[i]) and near(e['np'][i] + e['nci'][i], T[i])
    if 'np' in e and 'nci' in e and T[0] is not None and None not in (e['np'][0], e['nci'][0]) and fits(0): return
    at = next((i for i, r in enumerate(inc) if num(r['thstrm_amount']) == T[0] and re.search('순이익|순손익|순손실', anm(r))), None)
    if at is not None and T[0] is not None:
        after = []
        for r in inc[at + 1:]:
            if 'Comprehensive' in r['account_id'] or '포괄' in r['account_nm']:
                if any('지배' in x['account_nm'] for x in after): break
                continue  # YG gives the split only after comprehensive income
            if '주당' in r['account_nm']: break
            after.append(r)
        val = lambda r, f: num(r[f]) or 0
        own = [r for r in after if '지배' in anm(r) and '비지배' not in anm(r)]; mino = [r for r in after if '비지배' in anm(r)]
        parts = [r for r in after if re.match('계속영업|중단영업', anm(r)) and not re.match('[A-Z]', aid(r))][:4]
        sets = [(own[:n], mino[:n]) for n in (1, 2)] + ([(parts[:2], parts[2:])] if len(parts) == 4 else [])
        for a, b in sets:
            if not a or not any(num(r[F[0]]) is not None for r in a): continue
            v = [[sum(val(r, f) for r in x) for x in (a, b)] for f in F]
            if b is parts[2:] or (len(parts) == 4 and a == parts[:2]):
                if near(val(parts[0], F[0]) + val(parts[2], F[0]), T[0]) and not near(sum(v[0]), T[0]): v[0] = [val(parts[0], F[0]), val(parts[2], F[0])]  # Naver 3Q21 repeats the nine months' discontinued profit in the three-month column
            ok = [t is not None and near(sum(x), t) for x, t in zip(v, T)]
            if any(ok):
                e['np'] = tuple(x[0] if o else None for x, o in zip(v, ok)); e['nci'] = tuple(x[1] if o else None for x, o in zip(v, ok)); return
    if 'np' in e and 'nci' in e and e['np'][0] is not None and e['nci'][0] is not None:
        if T[1] is not None and fits(1): e['np'], e['nci'] = (None, e['np'][1]), (None, e['nci'][1])  # only the three-month column is wrong in the filing: taken from the year to date (YG 3Q22)
        return
    known = 'np' if 'np' in e and e['np'][0] is not None else 'nci' if 'nci' in e and e['nci'][0] is not None else None
    if known:
        other = 'nci' if known == 'np' else 'np'
        e[other] = tuple(None if None in x else x[0] - x[1] for x in zip(T, e[known]))
    elif all(k not in e['bs'] or not e['bs'][k] for k in ('b_nci',)) and not any('비지배' in r['account_nm'] and num(r['thstrm_amount']) for r in inc): e['np'], e['nci'] = T, tuple(None if t is None else 0 for t in T)  # no minority shareholders at all

def xbrl_saved(rcept_no, reprt_code, name):
    """xbrl_facts, kept with the report documents: a filed report never changes (a correction gets a new number), so it is read once."""
    kept = DOCS.setdefault('_xb', {})
    if rcept_no not in kept:
        f = xbrl_facts(rcept_no, reprt_code)
        if f is None: return []
        kept[rcept_no] = f; DIRTY.append(name)
    return kept[rcept_no]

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
    if not z: print('  xbrl failed', rcept_no, flush=True); return None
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

def restated(name, code):
    """{period: figures as the same quarter's report of a later year repeats them}. For a fourth quarter: the nine months, on the same basis as the annual report, so that Q4 = year - nine months works."""
    out, kept = {}, DOCS.setdefault('_again', {})
    for (n, p), (y, _) in {k: v for k, v in RESTATED.items() if v}.items():
        if n != name: continue
        q = p[-1].replace('4', '3'); k = f'{code}|{y}-{q}'
        if k not in kept and not RAW_IN:
            d = get_json('fnlttSinglAcntAll.json', corp_code=code, bsns_year=y, reprt_code=REPORTS[q], fs_div='CFS')
            if d.get('status') != '000': raise RuntimeError(f'restated figures not read: {k}')  # the company keeps its old figures until the next update
            kept[k] = [{**{f: r.get(f) for f in ('sj_div', 'account_id', 'account_nm', 'ord')}, 'thstrm_amount': r.get('frmtrm_q_amount'), 'thstrm_add_amount': r.get('frmtrm_add_amount')} for r in d['list'] if r.get('sj_div') in ('IS', 'CIS')]
            DIRTY.append('restated figures')
        if k in kept:
            e = {'raw': raw_lines(kept[k])}
            for key, ids, names in ITEMS:
                r = pick(kept[k], ids, names, key)
                if r: e[key] = num(r.get('thstrm_add_amount' if p.endswith('Q4') else 'thstrm_amount'))
            for key in ('rev', 'op'): r = pick(kept[k], *[(i, n) for x, i, n in ITEMS if x == key][0], key); e[key + '_ytd'] = num(r.get('thstrm_add_amount')) if r else None
            out[p] = e
    return out

FIRST_FILED = {('Kakao', '2022Q4')}  # the year was corrected, its nine months never were: the quarter = the annual report as first filed minus the nine months
def first_filed(code, y):
    """The annual report of year y as first filed: {'is': {key: KRW}, 'parts': {'geo:..' | 'sga:..' | 'prod:..': KRW}}, read once. The statements API only knows the corrected version, so the XBRL file and the document of the first one are read."""
    kept, k = DOCS.setdefault('_first', {}), f'{code}|{y}'
    if k in kept or RAW_IN: return kept.get(k)
    d = get_json('list.json', corp_code=code, bgn_de=f'{y + 1}0101', end_de=f'{y + 1}0831', pblntf_ty='A', last_reprt_at='N', page_count=100)
    no = min((x['rcept_no'] for x in d.get('list', []) if f'사업보고서 ({y}.12)' in x['report_nm']), default=None)
    if not no: print('  first annual report not found', k, flush=True); return None
    N, z = '{http://www.xbrl.org/2003/instance}', None
    try:
        z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(f'{API}fnlttXbrl.xml?crtfc_key={KEY}&rcept_no={no}&reprt_code={REPORTS["A"]}', timeout=300).read()))
        t = ET.fromstring(z.read(next(n for n in z.namelist() if n.endswith('.xbrl'))))
    except Exception as e: print('  first annual report not read', k, type(e).__name__, flush=True); return None
    ok = set()
    for c in t.iter(N + 'context'):
        dims = [m.text.split(':')[-1] for m in c.iter('{http://xbrl.org/2006/xbrldi}explicitMember')]
        if dims == ['ConsolidatedMember'] and c.findtext(f'{N}period/{N}startDate') == f'{y}-01-01' and c.findtext(f'{N}period/{N}endDate') == f'{y}-12-31': ok.add(c.get('id'))
    got = {el.tag.split('}')[1]: num(el.text) for el in t if el.get('contextRef') in ok and num(el.text) is not None}
    I = {key: next((got[i] for i in ids if i in got), None) for key, ids, _ in ITEMS}
    if I.get('rev') is None: I['rev'] = I.get('gp')  # Kakao tagged its operating revenue as gross profit
    I = {a: b for a, b in I.items() if b is not None and a not in ('cogs', 'gp', 'sga')}
    x = docs.download(no, API, KEY); parts = {}
    if x and 'rev' in I and 'op' in I:
        ts = docs.pick(docs.tables(x)); parts = docs.nine_months(ts, I['rev'], I['rev'] - I['op'])
        parts.update({f'prod:{a[0]}': v for a, v in docs.rev_groups(ts, I['rev']).get('prod', {}).items()})
    print('  first filed', k, no, {a: round(b / 1e9, 2) for a, b in {**I, **parts}.items()}, flush=True)
    kept[k] = {'is': I, 'parts': parts}; DIRTY.append('first filed')
    return kept[k]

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
    keys = sorted({k for k, _, _ in V})  # a fixed order: the same report must always give the same result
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
                    for x in sorted(parts):
                        if close([k for k in parts if k != x]): keep = set(parts) - {x}; break
            for k in keep:
                d[k] = found[k]
                if k + ':op' in found: d[k + ':op'] = found[k + ':op']
    used = {k for d in P.values() for k in d if ':' in k and not k.endswith(':op')}
    order = sorted(used, key=lambda k: (['seg', 'geo', 'prod'].index(k.split(':')[0]), -max(abs(d.get(k, 0)) for d in P.values()), k))
    return [{'key': k, 'label': labels[k], 'group': k.split(':')[0]} for k in order]

NONE = {'b_stdebt': 'cl', 'b_ltdebt': 'ncl', 'b_inv': 'ca', 'b_stfin': 'ca', 'b_invprop': 'nca'}
def none_such(d, lines):
    """A balance sheet without a line for borrowings, inventories, short-term financial assets or investment property has none: 0 instead of a blank. Only when the lines of that part of the balance sheet add up to its total, so that a line missing from the data is not taken for nothing (LG U+ 2Q-3Q18 came without its long-term borrowings)."""
    if 'b_assets' not in d or not lines: return []
    new = []
    whole = {}
    for blk in set(NONE.values()):
        ls = [l for l in lines if l[5] == blk]
        head = [l for l in ls if l[1] in BS_BLOCK or re.sub(r'\s', '', l[2]) in BS_BLOCK]
        v = [l[3] for l in ls if l not in head]
        rest = sum(x for i, x in enumerate(v) if not any(x and abs(sum(v[i + 1:i + 1 + n]) - x) <= 1e-6 * abs(x) for n in range(1, 7)))  # without the lines that are the sum of the lines below them
        whole[blk] = bool(head) and abs(rest - head[0][3]) <= 0.002 * abs(head[0][3])
    for k, blk in NONE.items():
        if k not in d and whole[blk]: d[k] = 0; new.append(k)
    if 'b_nci' not in d and 'b_eq' in d and (d.get('b_eqown', d['b_eq']) == d['b_eq']) and not any(re.search('비지배|소수주주', l[2]) and l[3] for l in lines): d['b_nci'] = 0
    return new

def da_fill(P, rep, years):
    """Depreciation & amortisation for every period: the report notes where they give a full figure (they are more
    complete than the cash flow face for some companies), else the cash flow face, else asset roll-forwards. A quarter
    = year to date minus the previous report, only when both come from the same kind of source; a quarter far out of
    line with the quarters around it is left blank rather than shown wrong."""
    notes = docs.da(rep, DOCS)
    ytd, sure = {}, set()  # sure: on the cash flow statement itself, or tied to the balance sheet
    for yk, e in rep.items():
        n, f = notes.get(yk), e['cf'].get('c_da')
        if f is not None or n and n[1] == 'tied': sure.add(yk)
        if n and n[1] in ('flow', 'tied') and (f is None or n[0] >= f * 0.98): ytd[yk] = (n[0], 'full')
        elif f is not None: ytd[yk] = (f, 'full')
        elif n: ytd[yk] = n
    q = {}
    for y in years:
        for k, pk, prev in (('1', f'{y}Q1', None), ('2', f'{y}Q2', '1'), ('3', f'{y}Q3', '2'), ('A', f'{y}Q4', '3'), ('A', f'{y}FY', None)):
            a = ytd.get((y, k))
            if not a or pk not in P: continue
            if prev is None: q[pk] = a[0]
            else:
                b = ytd.get((y, prev))
                if b and b[1] == a[1] and a[0] > b[0]: q[pk] = a[0] - b[0]
    ks = sorted(k for k in q if 'Q' in k); bad = []
    for i, k in enumerate(ks):
        nb = sorted(q[x] for x in ks[max(0, i - 2):i] + ks[i + 1:i + 3])
        med = nb[len(nb) // 2] if nb else None
        if (int(k[:4]), 'A' if k[-1] == '4' else k[-1]) in sure and (k[-1] == '1' or (int(k[:4]), str(int(k[-1]) - 1)) in sure): continue
        if med and (q[k] > med * 2.2 or q[k] < med * 0.45): bad.append(k)
    for k in bad: q[k] = None
    for p in P:
        P[p].pop('c_da', None)
        if q.get(p): P[p]['c_da'] = q[p]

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
        for k, prev in (('2', '1'), ('3', '2')):  # the three-month figure is missing: this report's year to date minus the previous one
            c, b = rep.get((y, k)), rep.get((y, prev))
            for m in [m for m in (c or {}) if m not in META and c[m][0] is None and c[m][1] is not None and b and m in b and b[m][1 if prev != '1' or b[m][1] is not None else 0] is not None]:
                P[f'{y}Q{k}'][m] = c[m][1] - b[m][1 if b[m][1] is not None else 0]
    # segments / regions from XBRL, oldest report first so newer reports win
    order = sorted([yk for yk in rep if yk[0] >= XBRL_FROM], key=lambda yk: (yk[0], '4' if yk[1] == 'A' else yk[1]))
    with ThreadPoolExecutor(3) as ex:
        facts = [] if RAW_IN else list(ex.map(lambda yk: xbrl_saved(rep[yk]['rcept_no'], REPORTS[yk[1]], name), order))
    segs = add_segments(P, facts)
    # SG&A detail and product / domestic-export / channel revenue from the report documents
    if not RAW_IN and docs.ensure(DOCS, [e['rcept_no'] for e in rep.values()], API, KEY): DIRTY.append(name)
    segs += docs.add(P, rep, DOCS, segs)
    if INDUSTRY == 'kmed' and not any('dx:수출' in d for d in P.values()):  # not shown in the DART tabs, only in Exports / Imports > By company
        for p, v in docs.parent_exports(rep, DOCS).items():
            if p in P: P[p]['px'] = v
    # balance sheet: balance at each period end. cash flow: reports are cumulative, so a quarter = this report minus the previous one
    for y in years:
        cum = {k: rep[(y, k)]['cf'] for k in '123A' if (y, k) in rep}
        for k, pk, prev in (('1', f'{y}Q1', None), ('2', f'{y}Q2', '1'), ('3', f'{y}Q3', '2'), ('A', f'{y}Q4', '3'), ('A', f'{y}FY', None)):
            if (y, k) not in rep or pk not in P: continue
            P[pk].update(rep[(y, k)]['bs'])
            for m, v in cum[k].items():
                if m == 'c_cash' or pk.endswith('FY') or k == '1': P[pk][m] = v
                elif prev in cum and (m in cum[prev] or m in ('c_div', 'c_intang')): P[pk][m] = v - cum[prev].get(m, 0)
    for p, d in P.items():
        for m in ('c_div', 'c_intang'):
            if 'Q' in p and d.get(m, 0) > 0: del d[m]; MOVED.add((name, p, m))  # an outflow cannot be positive: the company moved amounts between lines during the year
        if 'c_cfo' in d and not any(re.search('배당', r[2]) and r[3] for r in rep.get((int(p[:4]), 'A' if p[-1] in 'Y4' else p[-1]), {}).get('raw', {}).get('cf', []) if '수취' not in r[2] and '수입' not in r[2] and '수익' not in r[2]): d.setdefault('c_div', 0)  # no dividend line = none paid
    zero = [(p, k) for p, d in P.items() for k in none_such(d, rep.get((int(p[:4]), 'A' if p[-1] in 'Y4' else p[-1]), {}).get('raw', {}).get('bs', []))]
    qs = sorted(p for p in P if 'Q' in p)
    for p, k in zero:  # a large amount in the reports before and after: the line was folded into another one in this report, not gone (LG U+ 2Q-3Q18)
        near = [next((P[x][k] for x in order if P[x].get(k)), 0) for order in (qs[:qs.index(p)][::-1], qs[qs.index(p) + 1:])] if p in qs else [0]
        if min(near) > 0.05 * P[p].get('b_liab', 0): del P[p][k]
    da_fill(P, rep, years)
    per = {p: {k: round(v / 1e9, 2) for k, v in d.items()} for p, d in sorted(P.items())}
    again = restated(name, code) if any(n == name for n, _ in RESTATED) else {}
    first = {}  # restated periods as first reported
    for p in [p for n, p in RESTATED if n == name and p in per]:
        fy = rep[(int(p[:4]), 'A')]
        first[p] = {k: per[p].pop(k) for k in list(per[p]) if not k.startswith(('b_', 'c_'))}
        per[p].update({m: round(((fy[m][0] if p.endswith('Q4') else 0) - v) / 1e9 * (1 if p.endswith('Q4') else -1), 2) for m, v in again.get(p, {}).items() if m != 'raw' and not m.endswith('_ytd') and v is not None and (not p.endswith('Q4') or m in fy and fy[m][0] is not None)})
    FULL[name] = dict(full_statements(rep, sorted(P), name, again), periods=sorted(P))
    if INDUSTRY in ('kgame', 'telco', 'net'): tidy_game(per); fill_owner_profit(per, FULL[name])
    if INDUSTRY in ('telco', 'net'): segs = tidy_telco(name, per, segs)
    if INDUSTRY == 'net':
        segs = net_parts(name, rep, dict(zip(order, facts)), per, segs)
        restated_parts(name, rep, per, again, first)
        for p in [p for n, p in FIRST_FILED if n == name and p in per]:
            y, f = int(p[:4]), first_filed(code, int(p[:4])); d = per[p]
            three = lambda k: [first.get(f'{y}Q{q}', per[f'{y}Q{q}']).get(k) for q in '123']
            for k, v in f['is'].items() if f else ():
                if None not in three(k): d[k] = round(v / 1e9 - sum(three(k)), 2)
            if 'rev' in d and 'op' in d: d['opex'] = round(d['rev'] - d['op'], 2)
            for g, t in (('geo:', 'rev'), ('prod:', 'rev'), ('sga:', 'opex')):
                x = {g + NAMES.get(k[len(g):], k[len(g):]): v / 1e9 for k, v in f['parts'].items() if k.startswith(g)} if f else {}
                x = {k: round(v - sum(a or 0 for a in three(k)), 2) for k, v in x.items()}
                if x and t in d and abs(sum(x.values()) - d[t]) <= 0.01 * abs(d[t]): d.update(x)
        tidy_game(first)
        for d in first.values():
            for k in [k for k in d if ':' in k and k.split(':')[1] in NAMES]: g, n = k.split(':')[:2]; d[f'{g}:{NAMES[n]}'] = d.pop(k)
    if name == 'KT': kt_cloud(rep, per)
    mend_parts(per)
    for d in per.values():
        if 'tax' not in d and None not in (d.get('pbt'), d.get('np_all')) and d['pbt'] == d['np_all']: d['tax'] = 0  # no tax line and pre-tax profit = net profit (Devsisters)
    found = self_check(name, per, rep)
    blank = blanks(name, per)
    more = {'calc': {p: RESTATED[(name, p)][1] for p in again}, 'newbasis': NEW_BASIS[name]} if name in NEW_BASIS else {}  # calc: quarters worked out from restated figures
    return {'name': name, 'corp_code': code, 'stock_code': stock, 'basis': 'separate' if fs_used == {'OFS'} else 'consolidated', 'segments': segs, 'periods': per, **more, **({'check': found} if found else {}), **({'blank': blank} if blank else {}), **({'first': {p: d for p, d in first.items() if d and not p.endswith('Q4')}} if INDUSTRY == 'net' and first else {})}

NAVER_NEW = {'NaverPlatform': 'NaverPlatform', 'FinancialPlatform': 'FinancialPlatform', 'GlobalExpanding': 'Global business'}  # Naver's segments since 2026, given next to the old ones for 2025
CORE = {'rev': 'revenue', 'op': 'operating profit', 'pbt': 'pre-tax profit', 'tax': 'income tax', 'np_all': 'net profit', 'np': 'net profit (owners)', 'b_assets': 'total assets', 'b_liab': 'total liabilities', 'b_eq': 'total equity',
    'b_eqown': 'equity (owners)', 'b_cash': 'cash', 'c_cfo': 'operating cash flow', 'c_cfi': 'investing cash flow', 'c_cff': 'financing cash flow', 'c_capex': 'capex', 'c_cash': 'cash at period end'}
def self_check(name, P, rep):
    """Runs on every update. A figure that contradicts another figure of the same report is taken out; everything found is returned, printed in the log and shown under the table.
    [(period, what)]"""
    out, q = [], sorted(p for p in P if 'Q' in p)
    held = lambda p: any('매각예정' in l[2] and l[3] for l in rep.get((int(p[:4]), 'A' if p[-1] in 'Y4' else p[-1]), {}).get('raw', {}).get('bs', []))  # part of the cash sits in "held for sale"
    basis = {p[:4] for n, p in RESTATED if n == name} | {b[:4] for b in NEW_BASIS.get(name, [])}
    for p, d in sorted(P.items()):
        g = d.get; off = lambda a, b, tol: None not in (a, b) and abs(a - b) > max(0.05, tol * abs(b))
        if off(g('b_cash'), g('c_cash'), 0.02) and not held(p):
            out.append((p, f"cash {g('b_cash')} on the balance sheet, {g('c_cash')} in the cash flow statement"))
            if d['b_cash'] < d['c_cash'] / 2: del d['b_cash']
        if None not in (g('np'), g('nci'), g('np_all')) and off(g('np') + g('nci'), g('np_all'), 0.01): out.append((p, 'net profit of owners and minority do not add up')); del d['np'], d['nci']
        if None not in (g('b_assets'), g('b_liab'), g('b_eq')) and off(g('b_liab') + g('b_eq'), g('b_assets'), 0.01): out.append((p, 'assets are not liabilities plus equity'))
    for y in sorted({p[:4] for p in P} - basis):
        F, Q = P.get(y + 'FY', {}), [P.get(f'{y}Q{i}', {}) for i in range(1, 5)]
        for k in ('rev', 'op', 'np_all', 'np', 'c_cfo', 'c_capex'):
            if k in F and all(k in x for x in Q) and abs(sum(x[k] for x in Q) - F[k]) > 0.01 * abs(F[k]) + 0.2: out.append((y + 'FY', f'{CORE[k]}: quarters add up to {sum(x[k] for x in Q):.1f}, the year is {F[k]}'))
    for k in CORE:
        at = [i for i, p in enumerate(q) if k in P[p]]
        if not at: out.append(('all periods', f'{CORE[k]} missing')); continue
        out += [(q[i], f'{CORE[k]} missing') for i in range(at[0], len(q)) if k not in P[q[i]]]
        if k in ('rev', 'b_assets', 'b_eq', 'b_eqown') or (k == 'b_cash' and 'c_cash' not in P[q[-1]]):
            v = [P[p].get(k) for p in q]
            out += [(q[i], f'{CORE[k]}: {v[i]} next to {v[i - 1]} and {v[i + 1]}') for i in range(1, len(v) - 1) if None not in v[i - 1:i + 2] and min(v[i - 1], v[i + 1]) > 0 and not min(v[i - 1], v[i + 1]) / 5 < v[i] < max(v[i - 1], v[i + 1]) * 5]
    for p, d in sorted(P.items()):  # operating profit to pre-tax profit, when every line between them was read
        mid = [d.get(k) for k in ('fin_inc', 'fin_cost', 'oth_inc', 'oth_exp', 'assoc')]
        if None not in mid and None not in (d.get('op'), d.get('pbt')) and abs(d['op'] + mid[0] - mid[1] + mid[2] - mid[3] + mid[4] - d['pbt']) > 0.01 * abs(d['pbt']) + 0.3 and p[:4] not in basis:
            out.append((p, 'the lines between operating and pre-tax profit do not add up'))
    for p, x in out: print(f'  CHECK {name} {p} {x}', flush=True)
    return out

MOVED = set()
GROUPS = ('seg', 'prod', 'dx', 'ch', 'geo', 'sga')
KNOWN = {  # blanks looked up in the filings: (company, row) -> [(first quarter, last quarter, kind, why)]
    ('NC', '@sga'): [('2023Q4', '2023Q4', 'b', 'the annual report groups the expenses differently from the quarterly ones')],
    ('Amorepacific', 'c_da'): [('2019Q1', '2021Q4', 'c', 'depreciation of leased assets is only in the annual reports')],
    ('Neowiz', '@sga'): [('2016Q1', '2099Q4', 'c', 'detail only in the annual reports')],
    ('Naver', '@sga'): [('2016Q1', '2099Q4', 'c', 'detail only in the annual reports')],
    ('Naver', 'c_da'): [('2020Q3', '2020Q3', 'b', 'LINE left the group during the year')],
    ('LG U+', 'b_ltdebt'): [('2018Q2', '2018Q3', 'c', 'inside "long-term trade and other payables" in these two reports')],
    ('Cosmecca Korea', '@dx'): [('2017Q2', '2017Q4', 'b', 'the annual report splits domestic and export differently from the quarterly ones'), ('2024Q2', '2024Q4', 'b', 'the annual report splits domestic and export differently from the quarterly ones')],
}
def blanks(name, P):
    """Blank quarters of every row that has figures, with the reason: [[row, 'c' | 'b' | 'x', why, [quarters]]].
    c = the company does not give it, b = not comparable (basis or grouping changed), x = not read, to be looked at."""
    q = sorted(p for p in P if 'Q' in p)
    if not q: return []
    basis = {p for n, p in RESTATED if n == name} | set(NEW_BASIS.get(name, []))
    keys = sorted({k for p in q for k in P[p] if ':' not in k and k not in ('px', 'opex')})
    rows = [(k, lambda d, k=k: k in d) for k in keys] + [('@' + g, lambda d, g=g: any(k.startswith(g + ':') and not k.endswith(':op') for k in d)) for g in GROUPS]
    out = {}
    for row, has in rows:
        at = [i for i, p in enumerate(q) if has(P[p])]
        if not at: continue
        for i, p in enumerate(q):
            if has(P[p]): continue
            face = row[0] != '@' and row not in ('c_da', 'ktc')  # a line of the statements themselves, as DART gives them
            known = next(((c, w) for a, b, c, w in KNOWN.get((name, row), []) if a <= p <= b), None)
            if known: c, w = known
            elif row in ('b_lease', 'b_rou') and p < '2019': c, w = 'c', 'before 2019 leases were not on the balance sheet (IFRS 16)'
            elif i == 0 and not p.endswith('Q1') and (row.startswith('c_') or 'rev' not in P[p]): c, w = 'c', 'the first report after listing gives only the year to date'
            elif (name, p, row) in MOVED: c, w = 'b', 'amounts moved between lines during the year'
            elif p in basis and not face: c, w = 'b', 'results restated, no comparable quarter'
            elif row == 'ktc': c, w = 'c', 'KT Cloud was set up in April 2022'
            elif row in ('np', 'nci'): c, w = 'x', 'owners and minority not read'
            elif face and i < at[0]: c, w = 'c', 'no such line in the earlier reports'
            elif face and i > at[-1]: c, w = 'c', 'no longer a separate line'
            elif face: c, w = 'c', 'no such line in that report'
            elif i < at[0]: continue  # breakdowns start where the reports first give them
            else: c, w = 'x', 'not read, or the reports do not agree'
            out.setdefault((row, c, w), []).append(p)
    lab = lambda p: f'{p[5]}Q{p[2:4]}'
    def runs(ps):
        r = []
        for i in [q.index(p) for p in ps]:
            if r and r[-1][1] == i - 1: r[-1][1] = i
            else: r.append([i, i])
        return ', '.join(lab(q[a]) if a == b else f'{lab(q[a])}–{lab(q[b])}' for a, b in r)
    return [[row, c, w, runs(ps), len(ps)] for (row, c, w), ps in sorted(out.items(), key=lambda t: (t[0][1], t[0][0]))]

def mend_parts(P):
    """Breakdowns of revenue (KRW bn). A part that changed its name during the year can hold the year to date instead of the quarter: taking off the earlier quarters must bring the sum back to revenue.
    A missing fourth quarter = year - three quarters, when the parts are the same all year and add up to revenue. A breakdown that still does not add up is left out."""
    for g in ('seg:', 'geo:', 'prod:', 'dx:', 'ch:'):
        get = lambda p: {k: v for k, v in P.get(p, {}).items() if k.startswith(g) and not k.endswith(':op') and k[4:] not in NAVER_NEW.values()}
        for p in sorted(P):
            d, rev = get(p), P[p].get('rev')
            if not d or not rev or abs(sum(d.values()) - rev) <= 0.02 * abs(rev): continue
            before = [f'{p[:4]}Q{i}' for i in range(1, int(p[-1]))] if 'Q' in p else []
            fix = [(k, sum(P.get(b, {}).get(k, 0) for b in before)) for k in d]
            off = lambda x: abs(sum(d.values()) - x - rev)
            k, x = min(((k, x) for k, x in fix if x), key=lambda f: off(f[1]), default=(None, 0))
            if k and off(x) <= 0.001 * abs(rev): P[p][k] = round(d[k] - x, 2)
            else:
                print('  left out, does not add up:', p, g[:-1], round(sum(d.values()), 1), 'against', rev, flush=True)
                for k in [k for k in P[p] if k.startswith(g)]: del P[p][k]
        for y in sorted({p[:4] for p in P}):
            f, q, p = get(y + 'FY'), [get(f'{y}Q{i}') for i in (1, 2, 3)], y + 'Q4'
            if p not in P or get(p) or not f or not P[p].get('rev') or any(set(x) != set(f) for x in q): continue
            d = {k: round(f[k] - sum(x[k] for x in q), 2) for k in f}
            if abs(sum(d.values()) - P[p]['rev']) <= 0.005 * abs(P[p]['rev']) and all(v >= -0.05 or 'Adjustment' in k for k, v in d.items()): P[p].update(d)

def tidy_game(P):
    """K-Game, Telco and Internet: these companies report one line of operating expenses, read above as cost of sales (NC with a minus sign in 2019-2020).
    Operating expenses = revenue - operating profit; cost of sales, gross profit and SG&A stay only where they were really reported."""
    for d in P.values():
        if 'rev' not in d or 'op' not in d: continue
        d['opex'] = round(d['rev'] - d['op'], 2)
        if 'gp' not in d or abs(d['gp'] - d['rev']) < 0.02:
            for k in ('cogs', 'gp', 'sga'): d.pop(k, None)

# Fourth quarters where the annual report is on another basis than that year's quarterly reports, so year - nine months does not work.
# SKT 2021: SK Square was split off (discontinued operations). Kakao 2022 and 2023: Kakao Mobility's revenue was corrected in the annual reports.
# Value = (year of the third-quarter report that restates the nine months, its name), checked against the companies' own releases on 2026-12-25:
# SKT 4Q21 4,295 here, 4,298 in its release; Kakao 4Q23 1,998 here, about 1,999 from the growth rate in its 4Q24 release. Kakao's 3Q23 report did not restate 2022 (1,466 against 1,774), so 4Q22 comes from the annual report as first filed (FIRST_FILED).
# Kakao 1Q-3Q23 (the same correction) and Naver 1Q-2Q20 (LINE left the accounts) are taken from the next year's reports, so that the four quarters add up to the year.
RESTATED = {('SKT', '2021Q4'): (2022, '3Q22'), ('Kakao', '2022Q4'): None, ('Kakao', '2023Q1'): (2024, '1Q24'), ('Kakao', '2023Q2'): (2024, '2Q24'), ('Kakao', '2023Q3'): (2024, '3Q24'), ('Kakao', '2023Q4'): (2024, '3Q24'),
            ('Naver', '2020Q1'): (2021, '1Q21'), ('Naver', '2020Q2'): (2021, '2Q21')}
NEW_BASIS = {'SKT': ['2021Q4', '2021FY'], 'Kakao': ['2023Q1', '2022FY', '2023Q4'], 'Naver': ['2020Q1', '2020FY', '2020Q3']}  # first quarter and first year on the new basis (and the first such quarter in the lines as filed): the page gives no growth rate across it
NAMES = {  # Korean or XBRL segment name -> one key and English name, so that a segment keeps one row when its name changes between reports
    '무선통신사업': 'Wireless', 'WirelessServiceContracts': 'Wireless', '유선통신사업': 'Fixed line', 'WiredCommunicationContract': 'Fixed line', '보안사업': 'Security', '보안': 'Security', '커머스사업': 'Commerce', '커머스': 'Commerce',
    '기타사업': 'Other', '기타': 'Other', 'AllOther': 'Other', '금융': 'Finance', '위성방송': 'Satellite TV', '부동산': 'Real estate', '기업': 'Enterprise', '기업사업부분': 'Enterprise', 'Marketing/Customer': 'Marketing / customer', '연결조정': 'Adjustment',
    'LgUplus': 'LG U+', 'LG유플러스': 'LG U+', 'LgHellovision': 'LG HelloVision', '엘지헬로비전': 'LG HelloVision', 'udf_NOTE_20245410232861': 'LG HelloVision', '통신및기타매출': 'Telecom & other', '통신및관련서비스': 'Telecom & related services', '단말기판매': 'Handset sales', '단말기매출': 'Handset sales',
    'Kakao': 'Kakao', '카카오': 'Kakao', '카카오엔터테인먼트': 'Kakao Entertainment', 'KakaoEntertainment': 'Kakao Entertainment', '카카오모빌리티': 'Kakao Mobility', 'KakaoMobility': 'Kakao Mobility', '카카오페이': 'Kakao Pay', 'KakaoPay': 'Kakao Pay',
    '에스엠엔터테인먼트': 'SM Entertainment', 'SmEntertainment': 'SM Entertainment', '카카오게임즈': 'Kakao Games', 'KakaoGames': 'Kakao Games', 'KakaoPiccomaCorp': 'Kakao Piccoma', 'KakaoPiccoma': 'Kakao Piccoma', '플랫폼부문': 'Platform', '콘텐츠부문': 'Content',
    'GlobalExpanding': 'Global business', 'ForeignCountries': 'Overseas'}

def tidy_telco(name, P, segs):
    """Telco and Internet: one key per segment."""
    for d in P.values():
        for k in [k for k in d if ':' in k]:
            g, n, *op = k.split(':')
            if g in ('seg', 'prod', 'geo') and NAMES.get(n, n) != n: d.setdefault(':'.join([g, NAMES[n], *op]), d[k]); del d[k]
        for g in ('seg', 'prod'):  # a negative part = the segments were regrouped during the year
            if any(v < 0 and k.startswith(g + ':') and k.count(':') == 1 and 'Adjustment' not in k for k, v in d.items()):
                for k in [k for k in d if k.startswith(g + ':')]: del d[k]
    out = {}
    for s in segs:
        g, n = s['key'].split(':', 1); key = f'{g}:{NAMES[n]}' if g in ('seg', 'prod', 'geo') and n in NAMES else s['key']
        if any(key in d for d in P.values()): out.setdefault(key, {**s, 'key': key, 'label': NAMES[n] if key != s['key'] and NAMES[n] != 'Adjustment' else s['label']})
    return list(out.values())

def restated_parts(name, rep, P, again, first):
    """Internet: regions and cost lines of the restated quarters, from the comparison columns (since January) of the reports that restate them."""
    for y in sorted({int(p[:4]) for p in again}):
        cum = {'0': {}}
        for q in '123':
            x = again.get(f'{y}Q{q}') or (again.get(f'{y}Q4') if q == '3' else None); later = rep.get((y + 1, q))
            if x and later and x.get('rev_ytd') and x.get('op_ytd') is not None: cum[q] = docs.nine_months(DOCS.get(later['rcept_no']) or [], x['rev_ytd'], x['rev_ytd'] - x['op_ytd'])
        for q in '1234':
            p, prev = f'{y}Q{q}', str(int(q) - 1)
            if p not in again or prev not in cum or (q != '4' and q not in cum): continue
            for g in ('geo:', 'sga:'):
                now = {k: v * 1e9 for k, v in P[f'{y}FY'].items() if k.startswith(g)} if q == '4' else {k: v for k, v in cum[q].items() if k.startswith(g)}
                old = {k: v for k, v in cum[prev].items() if k.startswith(g)}
                if now and (old or q == '1'): P[p].update({k: round((now.get(k, 0) - old.get(k, 0)) / 1e9, 2) for k in {**now, **old}})
        if name == 'Kakao' and all(f'{y}Q{q}' in first for q in '1234'):  # the correction is in Kakao Mobility: Platform revenue in Korea takes the difference, the other parts stay as reported
            for g, home in (('prod:', 'Platform'), ('geo:', 'CountryOfDomicile')):
                old = [{NAMES.get(k.split(':')[1], k.split(':')[1]): v for k, v in first[f'{y}Q{q}'].items() if k.startswith(g)} for q in '123']; fy = {k[len(g):]: v for k, v in P[f'{y}FY'].items() if k.startswith(g)}
                if not fy or any(set(o) != set(fy) for o in old): continue
                old.append({k: v - sum(o[k] for o in old) for k, v in fy.items()})
                for q, o in zip('1234', old):
                    d = P[f'{y}Q{q}']; o[home] = d['rev'] - sum(v for k, v in o.items() if k != home); d.update({g + k: round(v, 2) for k, v in o.items()})

def net_parts(name, rep, facts, P, segs):
    """Internet: revenue by segment and by region, worked out again from the year-to-date figures of each year's own reports. The next year's report repeats them on
    another basis (Kakao without Kakao Games) or with other segments (Naver since 2026), and a mix of the two gives wrong or missing quarters.
    Kakao: sales of each company before internal sales are taken out, the only basis given for every year; "Adjustment" is the internal sales."""
    NEW = NAVER_NEW
    def read(fl, y, k):
        a, b = f'{y}-01-01', f"{y}-{ {'1': '03-31', '2': '06-30', '3': '09-30', 'A': '12-31'}[k]}"
        here = [x for x in fl if x[1] == 'rev' and x[4] == a and x[5] == b]; out = {}
        geo = {mem_key(x[3], 'geo'): x[6] / 1e9 for x in here if x[0] == 'geo'}
        if len(geo) > 1: out['geo'] = geo
        if name == 'Kakao':
            own = [x for x in here if x[0] == 'seg' and x[3].startswith(('Kakao', 'Sm')) and 'NetRevenue' not in x[3]]; net = [x[6] for x in here if x[0] == 'seg' and 'NetRevenue' in x[3]]
            rest = [x[6] for x in here if x[0] == 'seg' and x[3].startswith('AllOther')]
            if len(set(rest)) > 1 and net:  # "Other" comes twice, before and after internal sales: the smaller one belongs to the net table
                rest = [max(rest)]
            if len(own) >= 5 and rest: out['seg'] = {**{NAMES[mem_key(x[3])]: x[6] / 1e9 for x in own}, 'Other': rest[0] / 1e9}
        else:
            got = {}
            for x in here:
                if x[0] in ('seg', 'prod'): got[re.sub('Enterprise.*', 'Cloud', NEW.get(re.match('[A-Z][a-z]+(Platform|Expanding)?', x[3])[0], mem_key(x[3])))] = x[6] / 1e9
            for g, ks in (('seg', {'SearchPlatform', 'Commerce', 'Fintech', 'Contents', 'Cloud'}), ('new', set(NEW.values()))):
                if ks <= set(got): out[g] = {k: got[k] for k in ks}
        return out
    Y = {}
    for (y, k), e in rep.items():
        rev = (e['rev'][0] if k in 'A1' else e['rev'][1]) / 1e9
        d = read(facts.get((y, k), []), y, k); later = read(facts.get((y + 1, k), []), y, k) if name != 'Kakao' or k == 'A' or ('Kakao', f'{y}Q1') in RESTATED else {}
        d = {**{g: v for g, v in later.items() if g not in d}, **d}
        Y[(y, k)] = {g: v for g, v in d.items() if (name == 'Kakao' and g == 'seg') or abs(sum(v.values()) - rev) <= 0.002 * rev}
    for g in ('seg', 'geo', 'new'):
        grp = 'seg' if g == 'new' else g
        if g == 'seg':
            for d in P.values():
                for k in [k for k in d if k.startswith('seg:')]: del d[k]
        for y in {y for y, _ in rep}:
            for k, prev, p in (('1', None, f'{y}Q1'), ('2', '1', f'{y}Q2'), ('3', '2', f'{y}Q3'), ('A', '3', f'{y}Q4'), ('A', None, f'{y}FY')):
                a, b = Y.get((y, k), {}).get(g), Y.get((y, prev), {}).get(g) if prev else {}
                if not a or b is None or p not in P or 'rev' not in P[p] or (prev and set(a) != set(b)): continue
                d = {m: round(v - b.get(m, 0), 2) for m, v in a.items()}
                if name == 'Kakao' and g == 'seg': d['Adjustment'] = round(P[p]['rev'] - sum(d.values()), 2)
                if g != 'new':
                    for m in [m for m in P[p] if m.startswith(grp + ':')]: del P[p][m]
                P[p].update({f'{grp}:{m}': v for m, v in d.items()})
    LAB = {'SearchPlatform': 'Search Platform', 'Cloud': 'Cloud / enterprise', 'NaverPlatform': 'Naver Platform (new segments)', 'FinancialPlatform': 'Financial Platform (new segments)', 'Global business': 'Global business (new segments)', 'Adjustment': 'Consolidation adjustment'}
    old = {s['key']: s for s in segs}
    size = lambda k: (k.endswith(':Adjustment'), k.split(':')[1] in NEW.values(), k.endswith(':Other'), -max(d.get(k, 0) for d in P.values()))
    ks = sorted({k for d in P.values() for k in d if k.startswith('seg:')}, key=size)
    return [{'key': k, 'label': LAB.get(k[4:], old.get(k, {}).get('label', k[4:])), 'group': 'seg'} for k in ks] + [s for s in segs if s['group'] != 'seg']

def kt_cloud(rep, P):
    """KT: revenue of KT Cloud (data centers and cloud, a subsidiary since April 2022), from the table of subsidiaries in the notes of each report.
    Reports give the figure since January, so a quarter = this report minus the previous one."""
    kept, cum = DOCS.setdefault('_ktc', {}), {}
    for (y, q), e in sorted(rep.items()):
        if (y, q) < (2022, '2'): continue
        r = e['rcept_no']
        if r not in kept and not RAW_IN:
            x = docs.download(r, API, KEY)
            if x is None: continue
            kept[r] = None; DIRTY.append('KT cloud')
            for t in docs.tables(x):
                at = next((i for i, row in enumerate(t['g'][:4]) if any(re.sub(r'\s', '', c) in ('영업수익', '매출', '매출액') for c in row)), None)
                row = next((row for row in t['g'] if re.search(r'케이티\s*클라우드', row[0])), None)
                if at is None or row is None: continue
                j = next(j for j, c in enumerate(t['g'][at]) if re.sub(r'\s', '', c) in ('영업수익', '매출', '매출액')); v = docs.val(row[j]) if j < len(row) else None
                if v: kept[r] = v; break  # KRW mn; the first such table is the current period
        cum[(y, q)] = kept.get(r)
    for y in {y for y, _ in cum}:
        for q, prev, p in (('1', None, 'Q1'), ('2', '1', 'Q2'), ('3', '2', 'Q3'), ('A', '3', 'Q4')):
            c, b = cum.get((y, q)), 0 if prev is None or (y == 2022 and q == '2') else cum.get((y, prev))
            if c and b is not None and c > b and f'{y}{p}' in P: P[f'{y}{p}']['ktc'] = round((c - b) / 1000, 2)
        if cum.get((y, 'A')) and f'{y}FY' in P: P[f'{y}FY']['ktc'] = round(cum[(y, 'A')] / 1000, 2)
    print('KT Cloud:', {p: d['ktc'] for p, d in P.items() if 'ktc' in d}, flush=True)

def fill_owner_profit(P, full):
    """K-Game: net profit to owners from lines without a standard account id: an owners' line and a minority line that add up to net profit.
    A company that never has minorities (Shift Up) gets net profit itself."""
    lines = [l for l in full['is'] if '포괄' not in l['ko']]
    for p, d in P.items():
        if 'np' in d or 'np_all' not in d or p not in full['periods']: continue
        i = full['periods'].index(p)
        own = [l['v'][i] for l in lines if '지배' in l['ko'] and '비지배' not in l['ko'] and l['v'][i] is not None]
        oth = [l['v'][i] for l in lines if '비지배' in l['ko'] and l['v'][i] is not None]
        for o in own:
            n = next((n for n in oth if abs(o + n - d['np_all']) < 0.03), 0 if abs(o - d['np_all']) < 0.03 else None)
            if n is not None:
                d['np'] = o
                if n: d['nci'] = n
                break
    for p, d in P.items():  # a fourth quarter whose line changed its name between the two reports
        qs = [P.get(f'{p[:4]}{x}', {}) for x in ('FY', 'Q1', 'Q2', 'Q3')]
        if p.endswith('Q4') and 'np' not in d and 'np_all' in d and all('np' in q for q in qs):
            d['np'] = round(qs[0]['np'] - sum(q['np'] for q in qs[1:]), 2)
            d['nci'] = round(d['np_all'] - d['np'], 2)
    if not any(d.get('nci') or d.get('b_nci') for d in P.values()):
        for d in P.values():
            if 'np_all' in d: d.setdefault('np', d['np_all'])

FULL = {}
DOCS = docs.load_cache()
DIRTY = []
ROWS_F, NEWROWS = os.path.join(DATA, 'dart_rows.json.gz'), []  # statement rows of every report read so far: 'corp code|year-report' -> [receipt number, CFS or OFS, rows]
try: ROWS = json.loads(gzip.open(ROWS_F, 'rt', encoding='utf-8').read())
except Exception: ROWS = {}
# Development aid: DART_RAW_OUT=file saves the statement rows DART returned (gzip JSON); DART_RAW_IN=file builds from such a file instead of calling DART.
RAW_F = ('rcept_no', 'sj_div', 'account_id', 'account_nm', 'thstrm_amount', 'thstrm_add_amount', 'ord')
RAW_OUT = {} if os.environ.get('DART_RAW_OUT') else None
RAW_IN = None
if os.environ.get('DART_RAW_IN'):
    RAW_IN = json.load(gzip.open(os.environ['DART_RAW_IN'], 'rt', encoding='utf-8'))
def main():
    out = {'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'unit': 'KRW bn', 'companies': []}
    old = {}
    try: old = {c['name']: c for c in json.load(open(OUT))['companies']}
    except Exception: pass
    ndocs = len(DOCS)
    codes = {c['stock_code']: c['corp_code'] for c in old.values()}  # DART's own company list is a large, sometimes very slow download: only for a new company
    if any(c is None and k not in codes for _, c, k in COMPANIES): codes = corp_codes()
    for name, code, stock in COMPANIES:
        try:
            c = build(name, code or codes[stock], stock); print(name, len(c['periods']), 'periods', len(c['segments']), 'segments', flush=True)
        except Exception as e:
            print(name, 'FAILED:', e, '- keeping old data', flush=True); c = old.get(name)
        if c: out['companies'].append(c)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    if DIRTY or len(DOCS) != ndocs: docs.save_cache(DOCS); print('report documents cached:', len(DOCS), flush=True)
    if NEWROWS:
        with gzip.GzipFile(ROWS_F, 'wb', mtime=0) as z: z.write(json.dumps(ROWS, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode('utf-8'))
        print('statements read:', len(NEWROWS), 'new,', len(ROWS), 'kept', flush=True)
    with open(OUT, 'w', encoding='utf-8') as f: json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    if RAW_OUT is not None:
        with gzip.open(os.environ['DART_RAW_OUT'], 'wt', encoding='utf-8') as f: json.dump(RAW_OUT, f, ensure_ascii=False, separators=(',', ':'))
    # every line as filed, for the "As reported" view; a company that failed this time keeps its old lines
    full = {}
    try: full = json.load(open(OUT_FULL))['companies']
    except Exception: pass
    full.update(FULL)
    with open(OUT_FULL, 'w', encoding='utf-8') as f: json.dump({'updated': out['updated'], 'unit': 'KRW bn', 'companies': full}, f, ensure_ascii=False, separators=(',', ':'))

if __name__ == '__main__': main()
