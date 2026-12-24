import os, sys, json
sys.path.insert(0, os.path.dirname(__file__))
os.environ['INDUSTRY'] = 'kgame'
import fetch_kosis as k
for org, tbl in (('101', 'DT_1KC2020'), ('301', 'DT_304Y105')):
    try:
        m = k.call('statisticsData.do', method='getMeta', type='ITM', orgId=org, tblId=tbl)
        print(tbl, len(m), 'meta rows')
        for r in m:
            nm = r.get('ITM_NM', '')
            if tbl == 'DT_304Y105' or r.get('OBJ_ID') == 'ITEM' or any(w in nm for w in ('게임', '소프트웨어', '정보통신', '총지수')):
                print('  ', r.get('OBJ_ID'), r.get('OBJ_NM'), '|', r.get('ITM_ID'), '|', nm, '|', r.get('UP_ITM_ID'), '|', r.get('UNIT_NM'))
    except Exception as e:
        print(tbl, 'META FAILED', e)
    for prd in ('M', 'Q', 'Y'):
        try:
            p = k.call('statisticsData.do', method='getMeta', type='PRD', orgId=org, tblId=tbl)
            print(tbl, 'PRD', json.dumps(p, ensure_ascii=False)[:600]); break
        except Exception as e:
            print(tbl, 'PRD FAILED', e); break
