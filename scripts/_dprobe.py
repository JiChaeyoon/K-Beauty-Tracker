import json, os, time, urllib.request
K = os.environ['DART_API_KEY']
J = [('SKT', '00159023', y, r) for y, r in ((2021, '11014'), (2021, '11011'), (2022, '11014'), (2022, '11011'))] + [('Kakao', '00258801', y, r) for y, r in ((2022, '11014'), (2022, '11011'), (2023, '11014'), (2023, '11011'), (2024, '11014'), (2024, '11011'))]
out = {}
for n, c, y, r in J:
    for i in range(4):
        try:
            d = json.load(urllib.request.urlopen(f'https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json?crtfc_key={K}&corp_code={c}&bsns_year={y}&reprt_code={r}&fs_div=CFS', timeout=60)); break
        except Exception as e: print(type(e).__name__); time.sleep(3); d = {}
    out[f'{n}|{y}|{r}'] = [{k: v for k, v in x.items() if k in ('rcept_no', 'sj_div', 'account_id', 'account_nm', 'thstrm_amount', 'thstrm_add_amount', 'frmtrm_amount', 'frmtrm_q_amount', 'frmtrm_add_amount', 'bfefrmtrm_amount')} for x in d.get('list', []) if x['sj_div'] in ('IS', 'CIS', 'CF')]
    print(n, y, r, d.get('status'), len(out[f'{n}|{y}|{r}']))
for k, L in out.items():
    print('@@', k)
    for x in L:
        if x['sj_div'] != 'CF': print('@', x['sj_div'], x['account_id'][:50], '|', x['account_nm'], '|', *[x.get(f, '') for f in ('thstrm_amount', 'thstrm_add_amount', 'frmtrm_amount', 'frmtrm_q_amount', 'frmtrm_add_amount')], sep=' ~ ')
