"""Which segments / revenue tables the DART filings of one company carry, and any data centre lines."""
import os, re, sys
sys.path.insert(0, 'scripts')
import fetch_dart as F, dart_docs as D
s = os.environ['STOCK']; F.FIRST_YEAR = 2024
code = F.corp_codes()[s]; print(s, code)
rep, fs = F.statements(code)
last = max(rep, key=lambda k: (k[0], '4' if k[1] == 'A' else k[1])); print(last, rep[last]['rcept_no'], fs)
import io, zipfile, urllib.request
z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(f'{F.API}document.xml?crtfc_key={F.KEY}&rcept_no={rep[last]["rcept_no"]}', timeout=120).read()))
for n in z.namelist():
    b = z.read(n)
    try: t = b.decode('utf-8')
    except UnicodeDecodeError: t = b.decode('euc-kr', 'replace')
    for tb in re.findall(r'<TABLE.*?</TABLE>', t, re.S | re.I):
        if re.search(r'데이터\s*센터|IDC|AIDC|AI\s*DC|kt\s*cloud|클라우드', tb, re.I):
            rows = [' | '.join(re.sub(r'<[^>]+>|\s+', ' ', c).strip() for c in re.findall(r'<T[DHEU][^>]*>(.*?)</T[DHEU]>', r, re.S | re.I)) for r in re.findall(r'<TR.*?</TR>', tb, re.S | re.I)]
            hit = [r for r in rows if re.search(r'데이터\s*센터|IDC|AI\s*DC|cloud|클라우드', r, re.I) and re.search(r'\d{2},\d{3}', r)]
            if hit: print('TABLE', n, '|| head:', ' // '.join(rows[:3])[:400]); [print('   ', r[:300]) for r in hit[:6]]
F.FIRST_YEAR = 2025
c = F.build(s, code, s); P = c['periods']; print('segments', [(x['key'], x['label']) for x in c['segments']])
for q in sorted(P)[-3:]: print(q, {k: v for k, v in P[q].items() if ':' in k or k in ('rev', 'op', 'np', 'cogs', 'sga', 'opex')})
