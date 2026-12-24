"""Temporary checks; prints public filing data only. Never fails."""
import json, os, sys, time
SH = os.environ['SHARD']; K = os.environ.get('DART_API_KEY', '')
try:
    if SH == '0':
        import fetch_dart as F
        codes = F.corp_codes()
        L = '090430 278470 483650 192820 161890 241710 051900 352820 041510 035900 122870 036570 259960 263750 462870 251270 078340 095660 194480 214450 214150 145020 290650'.split()
        for st in L:
            for ep in ('fricDecsn', 'pifricDecsn', 'piicDecsn', 'crDecsn', 'cmpDvDecsn', 'cmpDvmgDecsn'):
                try: d = F.get_json(ep + '.json', corp_code=codes[st], bgn_de='20190901', end_de='20261224')
                except Exception as e: print('ERR', st, ep, type(e).__name__); continue
                for x in d.get('list', []): print('EV', st, ep, json.dumps({k: v for k, v in x.items() if v not in ('-', '', None) and len(str(v)) < 90}, ensure_ascii=False))
        for st in ('290650', '145020'):
            for a, b in (('20200601', '20201130'), ('20260901', '20261224')):
                d = F.get_json('list.json', corp_code=codes[st], bgn_de=a, end_de=b, page_count=100)
                for x in d.get('list', []): print('LIST', st, x['rcept_dt'], x['rcept_no'], x['report_nm'], x['flr_nm'])
    else:
        sys.argv = ['x']; import fetch_trends as T
        tr = T.Trends()
        for t in ('Rejuran', 'リジュラン', 'Shurink', 'Ultraformer', '슈링크', 'Volnewmer', '볼뉴머', 'Botulax', '보툴렉스', 'Letybo', '레티보', 'Re2O', '리투오', 'Skin booster', '스킨부스터', 'Dermal filler', '필러', 'HIFU', 'Botox', 'Classys', 'Hugel', 'PharmaResearch', 'L&C Bio'):
            try:
                T.TOPIC_QUERIES[t] = []; print('TOPIC', t, tr.topic(t))
            except Exception as e: print('ERR', t, type(e).__name__, str(e)[:80])
            time.sleep(2)
        S = [['ultraformer + shurink + 슈링크', '/g/11_1tqwvy8', '/g/11h_6pv38g', '/g/11f1x43kn1', '/g/11srd_5l7l'], ['volnewmer + 볼뉴머', '/g/11_1tl0bj1', '/g/11y9lms9qq', '/g/11nbq6j1jd', 'botulax + 보툴렉스'],
             ['dermal filler + dermal fillers + 필러', '/g/11j317m4xq', '/m/0wx_40m', '/m/0d0930'], ['hifu + 하이푸', '/m/09phpf', '/g/11d_2bpz4h'], ['skin booster + skin boosters + 스킨부스터', '/g/11z1lmbnk1', '/g/11kc81sdfy', '/g/11p1h9cn2l']]
        for g in ('', 'KR', 'US'):
            for s in S:
                try:
                    tf, d, v = tr.longest(s, g, 'month', ['2022-01-01'])
                    print('DATA', g or 'WW', [(k, round(sum(x or 0 for x in y) / len(y), 1), y[-4:]) for k, y in zip(s, v)])
                except Exception as e: print('ERR', g, s, str(e)[:80])
                time.sleep(3)
except Exception as e: print('stopped', type(e).__name__, str(e).replace(K or '#', '***')[:200])
