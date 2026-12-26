"""Download Coupang's quarterly results from the SEC (EDGAR, free, no key) and write data/net/sec.json, in the form of data/net/dart.json but in US$ mn.

Run by .github/workflows/dart.yml. The SEC asks every automated client to name a contact address with each request; it is read from
the environment variable SEC_CONTACT (repository secret) and must never be printed or saved. Standard library only.
  companyfacts      every figure of the statements by standard account (no segments)
  filing documents  revenue and adjusted EBITDA by segment, from the XBRL file of each 10-Q and 10-K
"""
import json, os, re, sys, time, urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone

CONTACT = os.environ.get('SEC_CONTACT', '').strip()
if not CONTACT: sys.exit('SEC_CONTACT is not set')
CIK = '0001834584'
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'net', 'sec.json')
FLOW = {  # key: us-gaap accounts, the first that has the period
    'rev': ['Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax'], 'cogs': ['CostOfRevenue', 'CostOfGoodsAndServicesSold'], 'gp': ['GrossProfit'], 
    'op': ['OperatingIncomeLoss'], 'pbt': ['IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest', 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments'], 'tax': ['IncomeTaxExpenseBenefit'],
    'np_all': ['ProfitLoss', 'NetIncomeLoss'], 'np': ['NetIncomeLoss'],
    'c_da': ['DepreciationDepletionAndAmortization', 'DepreciationAndAmortization'],
    'c_cfo': ['NetCashProvidedByUsedInOperatingActivities'], 'c_cfi': ['NetCashProvidedByUsedInInvestingActivities'], 'c_cff': ['NetCashProvidedByUsedInFinancingActivities'], 'c_capex': ['PaymentsToAcquirePropertyPlantAndEquipment']}
STOCK = {'b_assets': ['Assets'], 'b_liab': ['Liabilities'], 'b_eq': ['StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest', 'StockholdersEquity'], 'b_eqown': ['StockholdersEquity'], 'b_cash': ['CashAndCashEquivalentsAtCarryingValue'],
    'b_nci': ['MinorityInterest'], 'b_inv': ['InventoryNet'], 'b_ca': ['AssetsCurrent'], 'b_cl': ['LiabilitiesCurrent'], 'b_ppe': ['PropertyPlantAndEquipmentNet'], 'b_recv': ['AccountsReceivableNetCurrent'], 'b_pay': ['AccountsPayableCurrent'],
    'b_intang': ['Goodwill']}  # no borrowings: the accounts for them changed over time, so a total would be wrong


def get(url):
    for i in range(4):
        try:
            time.sleep(0.3)  # the SEC allows 10 requests a second
            return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'TMT consumer tracker ' + CONTACT}), timeout=60).read()
        except Exception as e:
            code = getattr(e, 'code', '')
            print(f'  try {i + 1}: {type(e).__name__} {code} {url.split("/")[-1]}', flush=True)
            if code in (403, 404): break
            time.sleep(5 * (i + 1))
    raise RuntimeError('SEC did not answer')


def days(a, b): return (date.fromisoformat(b) - date.fromisoformat(a)).days
def quarter(end): return f'{end[:4]}Q{(int(end[5:7]) + 2) // 3}'


def periods(spans):
    """{(start, end): value} -> {'2026Q3' | '2026FY': value}: a quarter as reported, else from the figures since January"""
    out, ytd = {}, {}
    for (a, b), v in spans.items():
        n = days(a, b)
        if 80 <= n <= 100: out[quarter(b)] = v
        if a[5:] == '01-01': ytd[quarter(b)] = v
    for q, v in ytd.items():
        prev = f'{q[:4]}Q{int(q[-1]) - 1}'
        if q not in out and (q[-1] == '1' or prev in ytd): out[q] = v if q[-1] == '1' else v - ytd[prev]
        if q[-1] == '4': out[q[:4] + 'FY'] = v
    return out


def segments(url):
    """{(member, account): {(start, end): value}} of one filing: figures split by one business segment"""
    X, D = '{http://www.xbrl.org/2003/instance}', '{http://xbrl.org/2006/xbrldi}'
    ctx, res, root = {}, {}, ET.fromstring(get(url))
    for c in root.iter(X + 'context'):
        dims = {m.get('dimension').split(':')[-1]: (m.text or '').split(':')[-1] for m in c.iter(D + 'explicitMember')}
        a, b = c.find(f'{X}period/{X}startDate'), c.find(f'{X}period/{X}endDate')
        if a is not None and 'StatementBusinessSegmentsAxis' in dims and set(dims) <= {'StatementBusinessSegmentsAxis', 'ConsolidationItemsAxis'} and dims.get('ConsolidationItemsAxis', 'OperatingSegmentsMember') == 'OperatingSegmentsMember':
            ctx[c.get('id')] = (dims['StatementBusinessSegmentsAxis'], a.text.strip(), b.text.strip())
    for e in root:
        if e.get('contextRef') in ctx and re.fullmatch(r'-?\d+(\.\d+)?', (e.text or '').strip()):
            m, a, b = ctx[e.get('contextRef')]
            res.setdefault((m, e.tag.split('}')[-1]), {})[(a, b)] = float(e.text)
    return res


def main():
    facts = json.loads(get(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK}.json'))['facts']['us-gaap']
    P = {}
    def rows(name): return sorted((x for u in facts.get(name, {}).get('units', {}).items() if u[0] == 'USD' for x in u[1]), key=lambda x: x['filed'])  # newer filings win
    for k, names in FLOW.items():
        for n in reversed(names):
            for p, v in periods({(x['start'], x['end']): x['val'] for x in rows(n) if 'start' in x}).items(): P.setdefault(p, {})[k] = v
    for k, names in STOCK.items():
        for n in reversed(names):
            for x in rows(n):
                q = quarter(x['end'])
                for p in (q, q[:4] + 'FY') if q[-1] == '4' else (q,): P.setdefault(p, {})[k] = x['val']
    sub = json.loads(get(f'https://data.sec.gov/submissions/CIK{CIK}.json'))['filings']['recent']
    seg = {}
    for i in reversed(range(len(sub['form']))):
        if sub['form'][i] not in ('10-Q', '10-K'): continue
        doc = sub['primaryDocument'][i]
        try: got = segments(f"https://www.sec.gov/Archives/edgar/data/{int(CIK)}/{sub['accessionNumber'][i].replace('-', '')}/{doc.rsplit('.', 1)[0]}_htm.xml")
        except Exception as e: print('  segments of', sub['reportDate'][i], 'not read:', type(e).__name__); continue
        for k, v in got.items(): seg.setdefault(k, {}).update(v)
    for (m, acc), spans in seg.items():
        kind = 'seg:' if acc in FLOW['rev'] else 'eb:' if acc.startswith('AdjustedEarnings') else None
        if kind is None: continue
        for p, v in periods(spans).items(): P.setdefault(p, {})[kind + re.sub('(Segment)?(Member)?$', '', m)] = v
    for d in P.values():
        if 'rev' in d and 'cogs' in d:
            d['gp'] = d['rev'] - d['cogs']
            if 'op' in d: d['sga'] = d['gp'] - d['op']  # "operating, general and administrative": all costs other than cost of sales
        # Since 2024 only total equity is tagged. Farfetch's minority shareholders were "redeemable" and stand outside equity (assets - liabilities - equity), so equity is the owners' unless a minority line inside equity exists.
        if 'b_eqown' not in d and 'b_eq' in d: d['b_eqown'] = d['b_eq'] - d.get('b_nci', 0)
        if 'c_capex' in d: d['c_capex'] = -d['c_capex']  # outflows are negative, as in dart.json
    print('Equity tags:', {n: [(x['end'], round(x['val'] / 1e6)) for x in rows(n)][-3:] for n in facts if re.search('MinorityInterest|RedeemableNoncontrolling|^StockholdersEquity', n)}, flush=True)
    P = {p: {k: round(v / 1e6, 1) for k, v in d.items()} for p, d in sorted(P.items()) if 'rev' in d}
    names = sorted({k for d in P.values() for k in d if ':' in k}, reverse=True)
    out = {'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'unit': 'US$ mn', 'companies': [{'name': 'Coupang', 'cik': CIK, 'stock_code': 'CPNG', 'basis': 'consolidated',
        'segments': [{'key': n, 'label': re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', n.split(':')[1]), 'group': n.split(':')[0]} for n in names], 'periods': P}]}
    if len(P) < 8: sys.exit('Too few periods; keeping the old file')
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f: json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print('Wrote', len(P), 'periods to', list(P)[-1])


if __name__ == '__main__':
    main()
