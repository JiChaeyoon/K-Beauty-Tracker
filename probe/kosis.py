"""Structure of the KOSIS tables for the Telco and Internet divisions: the newest period of each table, saved as an artifact."""
import json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
os.environ.setdefault('INDUSTRY', 'kgame'); sys.path.insert(0, 'scripts')
import fetch_kosis as K
os.makedirs('out', exist_ok=True)
T = [('127', 'DT_127006_' + x, 'M') for x in 'B010 B011 B012 B013 B014 B015 B016 B017 B005 A001 A003 C001 C003 C004 C006'.split()] + [('127', 'DT_127006_C005', 'Q'),
     ('127', 'DT_092_115_2009_S024', 'M'), ('127', 'DT_ICT92002_01', 'M'), ('101', 'DT_1KC2020', 'M'), ('101', 'DT_1KE10071', 'M'), ('101', 'DT_1K41002', 'M'), ('101', 'DT_1K41003', 'M'),
     ('101', 'DT_1KE1009', 'Q'), ('101', 'DT_1KE10081', 'Q'), ('423', 'DT_42301N_056', 'Y'), ('423', 'DT_42301N_051', 'Y')]
def one(t):
    org, tbl, prd = t; out = {}
    try: out['itm'] = K.call('statisticsData.do', method='getMeta', type='ITM', orgId=org, tblId=tbl)
    except Exception as e: out['itm'] = str(e)[:200]
    try: out['prd'] = K.call('statisticsData.do', method='getMeta', type='PRD', orgId=org, tblId=tbl)
    except Exception as e: out['prd'] = str(e)[:200]
    n = len({r.get('OBJ_ID') for r in out['itm'] if r.get('OBJ_ID') != 'ITEM'}) if isinstance(out['itm'], list) else 1
    try: out['rows'] = K.call('Param/statisticsParameterData.do', method='getList', orgId=org, tblId=tbl, itmId='ALL', prdSe=prd, newEstPrdCnt=1, **{f'objL{i + 1}': 'ALL' for i in range(max(n, 1))})
    except Exception as e: out['rows'] = str(e)[:200]
    json.dump(out, open(f'out/{tbl}.json', 'w'), ensure_ascii=False)
    print(tbl, n, len(out['itm']), len(out['rows']) if isinstance(out['rows'], list) else out['rows'], flush=True)
with ThreadPoolExecutor(6) as ex: list(ex.map(one, T))
