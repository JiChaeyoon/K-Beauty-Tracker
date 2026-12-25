"""Public pages only, no key: MSIT statistics board + its Excel file, SEC EDGAR for Coupang."""
import html, json, os, re, urllib.request
os.makedirs('out', exist_ok=True)
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36'}
def get(u, h=UA, t=40):
    for i in range(3):
        try:
            r = urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=t); return r.status, r.read()
        except Exception as e: err = e
    return 0, repr(err).encode()
L = 'https://www.msit.go.kr/bbs/list.do?sCode=user&mPid=74&mId=99'
posts = []
for pg in range(1, 4):
    s, b = get(L + f'&pageIndex={pg}'); t = b.decode('utf-8', 'replace'); print('MSIT list', pg, s, len(b), b[:80] if not s else '')
    if pg == 1: open('out/list.html', 'w').write(t)
    for m in re.finditer(r'fn_detail\((\d+)\)(.{0,1500}?)무선데이터 트래픽', t, re.S):
        n = m.group(1); posts.append(n)
print('posts', posts)
for n in list(dict.fromkeys(['3173730'] + posts))[:3]:
    s, b = get(f'https://www.msit.go.kr/bbs/view.do?sCode=user&mId=99&mPid=74&bbsSeqNo=79&nttSeqNo={n}'); t = b.decode('utf-8', 'replace'); print('view', n, s, len(b))
    open(f'out/view_{n}.html', 'w').write(t)
    print(sorted(set(re.findall(r'(?:fn_download|fileDown)[^<>]{0,120}', t)))[:6])
for a in ('56005',):
    s, b = get(f'https://www.msit.go.kr/ssm/file/fileDown.do?atchFileNo={a}&fileOrd=1'); print('file', a, s, len(b), b[:4]); open(f'out/msit_{a}.xlsx', 'wb').write(b)
S = {'User-Agent': 'tmt-consumer-tracker github-actions'}
for name, u in (('facts', 'https://data.sec.gov/api/xbrl/companyfacts/CIK0001834584.json'), ('subs', 'https://data.sec.gov/submissions/CIK0001834584.json')):
    s, b = get(u, S); print('SEC', name, s, len(b), b[:120]); open(f'out/{name}.json', 'wb').write(b)
try:
    r = json.load(open('out/subs.json'))['filings']['recent']; k = 0
    for fo, ac, dt, doc, it in zip(r['form'], r['accessionNumber'], r['filingDate'], r['primaryDocument'], r['items']):
        if fo in ('10-Q', '10-K') or (fo == '8-K' and '2.02' in it):
            base = f"https://www.sec.gov/Archives/edgar/data/1834584/{ac.replace('-', '')}/"
            print(fo, dt, base + doc)
            if k < 3:
                s, b = get(base + 'index.json', S); print('  index', s, b[:1500])
            if fo == '10-Q' and k < 3: s, b = get(base + doc, S); open('out/10q.htm', 'wb').write(b)
            k += 1
            if k > 8: break
except Exception as e: print(repr(e))
