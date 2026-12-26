"""Download the monthly wired and wireless subscriber / mobile data traffic statistics of the Ministry of Science and ICT (msit.go.kr)
and write data/telco/msit.json. The ministry publishes a month about the 20th of the next-but-one month, some weeks before KOSIS has it.

Run by .github/workflows/kosis.yml. No key. Standard library only (an xlsx file is a zip of XML files).
The file is found on the ministry's board: the newest post about these statistics that has the expected Excel file.
The result has the same form and codes as the KOSIS tables of the same statistics (data/telco/kosis.json), so the page puts the
months of both together: the ministry's file has the last two years or so, KOSIS the earlier months.
"""
import io, json, os, re, sys, urllib.request, zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

SITE = 'https://www.msit.go.kr'
LIST = '/bbs/list.do?sCode=user&mPid=74&mId=99&pageIndex=%d'
VIEW = '/bbs/view.do?sCode=user&mId=99&mPid=74&bbsSeqNo=79&nttSeqNo=%s'
FILE = '/ssm/file/fileDown.do?atchFileNo=%s&fileOrd=%s'
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'telco', 'msit.json')
UA = {'User-Agent': 'tmt-consumer-tracker (GitHub Actions, once a month)'}
TITLE = re.compile(r'무선\s*통신\s*서비스\s*(가입|통계)|무선데이터\s*트래픽')


def get(path):
    return urllib.request.urlopen(urllib.request.Request(SITE + path, headers=UA), timeout=60).read()


def posts():
    """(post number, page) of the posts about these statistics, newest first; the lists hold posts of other series too"""
    seen = []
    for page in range(1, 6):
        for n in dict.fromkeys(re.findall(r"(?<!\d)(3\d{6})(?!\d)", get(LIST % page).decode('utf-8', 'replace'))):
            if n in seen: continue
            seen.append(n)
            h = get(VIEW % n).decode('utf-8', 'replace')
            if TITLE.search(' '.join(re.findall(r'title="([^"]*)"', h))): yield n, h


def book(raw):
    """{sheet name: [[cell values]]}"""
    z = zipfile.ZipFile(io.BytesIO(raw)); M = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    ss = [''.join(t.text or '' for t in si.iter(M + 't')) for si in ET.fromstring(z.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml' in z.namelist() else []
    rel = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    out = {}
    for s in ET.fromstring(z.read('xl/workbook.xml')).iter(M + 'sheet'):
        path = rel[s.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')].lstrip('/')
        rows = []
        for r in ET.fromstring(z.read(path if path.startswith('xl/') else 'xl/' + path)).iter(M + 'row'):
            row = []
            for c in r.iter(M + 'c'):
                col = 0
                for ch in re.match(r'[A-Z]+', c.get('r')).group(): col = col * 26 + ord(ch) - 64
                v, t = c.find(M + 'v'), c.get('t')
                x = ''.join(e.text or '' for e in c.iter(M + 't')) if t == 'inlineStr' else None if v is None or v.text is None else ss[int(v.text)] if t == 's' else v.text
                if x is not None and t in (None, 'n'): x = float(x); x = int(x) if x == int(x) else x
                row += [None] * (col - len(row)); row[col - 1] = x
            rows += [[]] * (int(r.get('r')) - 1 - len(rows)); rows.append(row)
        out[s.get('name')] = rows
    return out


def group(kinds, subs):
    return [(k + '/' + x, lab) for k in kinds for x, lab in subs]


OPS = [('B01', 'SKT'), ('B02', 'KT'), ('B03', 'LGU+'), ('B04', 'MVNO'), ('B05', '계')]
DEV = [('B02', 'SKT'), ('B03', 'KT'), ('B04', 'LGU+'), ('B01', '계')]
PLAN = [('01', 'SKT'), ('02', 'KT'), ('03', 'LGU+'), ('0401', 'SKT망'), ('0402', 'KT망'), ('0403', 'LGU+망'), ('05', '계')]
W, F, T = '무선통신서비스', '유선통신서비스', '트래픽통계'
# (sheet, title of the block, KOSIS table, [(KOSIS codes, what the row's own label ends with)] in the order of the file)
BLOCKS = [
    (W, '1.무선통신서비스회선현황', 'DT_127006_B010', [('A01', '이동통신'), ('A02', '주파수공용통신'), ('A03', '무선호출'), ('A04', '무선데이터통신'), ('A05', '위성휴대통신')]),
    (W, '1-1.이동통신회선현황', 'DT_127006_B011', group(['A01', 'A02', 'A03'], OPS)),
    (W, '가.휴대폰용도별', 'DT_127006_B012', group(['A01', 'A02', 'A03'], OPS)),
    (W, '나.휴대폰기술방식별', 'DT_127006_B013', group(['A01'], [o for o in OPS if o[1] != 'LGU+']) + group(['A02', 'A03', 'A04'], OPS)),
    (W, '다.휴대폰단말기유형별', 'DT_127006_B005', group(['A02', 'A03', 'A01'], DEV)),
    (W, '라.휴대폰요금제별', 'DT_127006_B014', [(k + c, lab) for k in ('A01', 'A02') for c, lab in PLAN] + [('A03', '기타회선')] + [('A040' + str(i + 1), o[1]) for i, o in enumerate(OPS)]),
    (W, '마.휴대폰가입유형별', 'DT_127006_B015', group(['A01', 'A02', 'A03', 'A04'], OPS)),
    (W, '가.가입자단말용도별', 'DT_127006_B016', group(['A01', 'A02', 'A03', 'A04'], OPS)),
    (W, '가.사물지능통신(IoT)용도별', 'DT_127006_B017', group(['A01', 'A02', 'A03', 'A04', 'A05', 'A06'], OPS)),
    (F, '2.유선통신서비스회선현황', 'DT_127006_A001', [('A02', '초고속인터넷'), ('A03', '인터넷전화'), ('A01', '시내전화')]),
    (F, '가.초고속인터넷사업자별', 'DT_127006_A003', [('A02', 'KT'), ('A03', 'SK브로드밴드'), ('A04', 'SKT(재판매)'), ('A05', 'LGU+'), ('A06', '종합유선'), ('A07', '기타'), ('A01', '계')]),
    (T, '1.이동통신기술방식별트래픽현황', 'DT_127006_C001', [('A02', '2G'), ('A03', '3G'), ('A04', '4G'), ('A05', '5G'), ('A07', 'WiFi'), ('A01', '계')]),
    (T, '2.휴대폰단말기별트래픽현황', 'DT_127006_C006', [(f'A0{i}/{k}', lab) for i in range(1, 6) for k, lab in (('t', '전체트래픽(TB)'), ('u', '1가입자당트래픽(MB)'))])]


def tables(b):
    """{KOSIS table: {periods, rows: [{c: codes, v: values}]}}; stops when the layout is not the expected one"""
    sq, out = (lambda x: re.sub(r'\s', '', str(x if x is not None else ''))), {}
    for sheet, title, tbl, want in BLOCKS:
        R = b[sheet]
        at = next((i for i, r in enumerate(R) if any(isinstance(x, str) and sq(x).startswith(title) for x in r)), None)
        if at is None: raise ValueError(f'{title}: not in the file')
        cols = [(j, m.group(1) + m.group(2).zfill(2)) for j, x in enumerate(R[at + 1]) for m in [re.fullmatch(r'(\d{4})\.(\d{1,2})월', sq(x))] if m]
        rows = []
        for i, (c, lab) in enumerate(want):
            r = R[at + 2 + i]
            labs = [sq(x) for x in r[:cols[0][0]] if sq(x)]
            if not labs or not labs[-1].endswith(lab): raise ValueError(f'{title}: row {at + 3 + i} is {labs}, expected {lab}')
            rows.append({'c': c.split('/'), 'v': [round(r[j], 3) if j < len(r) and isinstance(r[j], (int, float)) else None for j, _ in cols]})
        out[tbl] = {'periods': [m for _, m in cols], 'rows': rows}
    return out


def main():
    for n, h in posts():
        f = re.search(r'atchFileNo=(\d+)&(?:amp;)?fileOrd=(\d+)[^>]*xlsx', h)
        if not f: continue
        b = book(get(FILE % f.groups()))
        if W in b: break
    else: sys.exit('No post of this series on the first pages of the board')
    t = tables(b)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as o:
        json.dump({'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'post': SITE + VIEW % n, 'tables': t}, o, ensure_ascii=False, separators=(',', ':'))
    print('Post', n, 'to', t['DT_127006_B010']['periods'][-1], os.path.getsize(OUT), 'bytes')


if __name__ == '__main__':
    main()
