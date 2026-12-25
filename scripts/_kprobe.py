import json, os, sys
sys.path.insert(0, 'scripts')
import fetch_kosis as K
for t, c1, c2, prd, per in (('DT_1K41002', 'G0', None, 'M', '202610'), ('DT_1KE10071', '000', '00', 'M', '202610'), ('DT_1KE1009', 'A0', 'B00', 'Q', '202603')):
    for ty in ('CMMT', 'PRD', 'TBL', 'NCD'):
        try: print(t, ty, json.dumps(K.call('statisticsData.do', method='getMeta', type=ty, orgId='101', tblId=t), ensure_ascii=False)[:1500], flush=True)
        except BaseException as e: print(t, ty, 'none', type(e).__name__, flush=True)
    try:
        o = {'objL1': c1, **({'objL2': c2} if c2 else {})}
        r = K.some('101', t, 'ALL', prd, per, per, **o); print(t, 'ROW', json.dumps(r[:2], ensure_ascii=False)[:1500], flush=True)
    except BaseException as e: print(t, 'row', type(e).__name__, flush=True)
