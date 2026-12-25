"""Download the monthly wired and wireless subscriber / mobile data traffic statistics of the Ministry of Science and ICT (msit.go.kr)
and write data/telco/msit.json. The ministry publishes a month about the 20th of the next-but-one month, some weeks before KOSIS has it.

Run by .github/workflows/msit.yml. No key. Standard library only (an xlsx file is a zip of XML files).
The file is found on the ministry's board: the newest post whose title is about these statistics.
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


def newest():
    """(post number, title) of the newest post of this series, read from the pages themselves: the lists hold posts of other series too"""
    seen = []
    for page in range(1, 6):
        for n in dict.fromkeys(re.findall(r"(?<!\d)(3\d{6})(?!\d)", get(LIST % page).decode('utf-8', 'replace'))):
            if n in seen: continue
            seen.append(n)
            h = get(VIEW % n).decode('utf-8', 'replace')
            t = re.search(r'<h2[^>]*>([\s\S]*?)</h2>', h[h.find('view_head'):] if 'view_head' in h else h)
            title = re.sub(r'<[^>]+>|\s+', ' ', t.group(1)).strip() if t else ''
            if TITLE.search(title) or TITLE.search(' '.join(re.findall(r'title="([^"]*)"', h))): return n, title, h
    return None, '', ''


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


def main():
    n, title, h = newest()
    if not n: sys.exit('No post of this series on the first pages of the board')
    f = re.search(r'atchFileNo=(\d+)&(?:amp;)?fileOrd=(\d+)[^>]*xlsx', h)
    if not f: sys.exit(f'Post {n} has no Excel file')
    b = book(get(FILE % f.groups()))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'post': n, 'title': title, 'sheets': b}, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(n, title, {k: len(v) for k, v in b.items()}, os.path.getsize(OUT))


if __name__ == '__main__':
    main()
