"""SG&A detail and revenue breakdowns (product, domestic / export, channel) read from the tables of the
report documents themselves (DART document.xml). The statements API does not carry these.

A table is used only when it proves itself: its total has to equal the SG&A / revenue figure of the same
report, and its parts have to add up to that total. Anything else is left blank rather than guessed.

Documents are slow to download (2-8 MB each), so the tables that may matter are cached by report number in
data/dart_docs.json.gz; an update only downloads reports that are not in the cache yet."""
import collections, gzip, io, json, os, re, time, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor

CACHE_F = os.path.join(os.path.dirname(__file__), '..', 'data', os.environ.get('INDUSTRY', '').strip().replace('beauty', ''), 'dart_docs.json.gz')
TAG = re.compile(r'<[^>]+>')
def clean(x): return re.sub(r'\s+', ' ', TAG.sub('', x).replace('&cr;', ' ').replace('&nbsp;', ' ').replace('&amp;', '&').replace('\u3000', ' ')).strip()

def tables(x):
    """Every table of a document as a grid of cell text (merged cells repeated), with its section title and the text just before it."""
    out, pos, section, mi = [], 0, '', 0
    marks = [(m.start(), clean(m.group(0))) for m in re.finditer(r'<TITLE[^>]*>.*?</TITLE>', x, re.S)]
    for m in re.finditer(r'<TABLE[^>]*>(.*?)</TABLE>', x, re.S):
        while mi < len(marks) and marks[mi][0] < m.start(): section = marks[mi][1]; mi += 1
        grid, span = [], {}
        for tr in re.finditer(r'<TR[^>]*>(.*?)</TR>', m.group(1), re.S):
            row, c = [], 0
            for _, attr, body in re.findall(r'<(T[DHEU])([^>]*)>(.*?)</\1>', tr.group(1), re.S):
                while (len(grid), c) in span: row.append(span[(len(grid), c)]); c += 1
                rs = int((re.search(r'ROWSPAN="?(\d+)', attr, re.I) or [0, 1])[1]); cs = int((re.search(r'COLSPAN="?(\d+)', attr, re.I) or [0, 1])[1])
                txt = clean(body)
                for dc in range(cs):
                    row.append(txt)
                    for dr in range(1, rs): span[(len(grid) + dr, c)] = txt
                    c += 1
            while (len(grid), c) in span: row.append(span[(len(grid), c)]); c += 1
            if row: grid.append(row)
        ctx = clean(x[max(pos, m.start() - 600):m.start()])[-160:]
        pos = m.end()
        if grid: out.append({'s': section[:60], 'c': ctx, 'g': grid})
    return out

R_GEO = re.compile(r'^(한국|국내|대한민국|본사소재지|외국|해외|국외|일본|중국|대만|미국|북미|유럽|아시아)')
NUM = re.compile(r'^\(?-?[\d,]{4,}\)?$')
def pick(ts):
    """Keep SG&A-like tables (flag g) and the tables of the business section (flag b)."""
    keep, at = [], {}
    for n, t in enumerate(ts):
        g = t['g']; flat = ' '.join(sum(g, []))
        geo = {m.group(0) for r in g for c in r for m in [R_GEO.match(c.replace(' ', ''))] if m}  # region names among the labels
        if len(g) < (2 if len(geo) >= 3 else 3) or len(g) > 90 or not any(NUM.match(c.replace(' ', '')) for r in g for c in r): continue
        sga = re.search(r'급여', flat) and re.search(r'지급수수료|광고선전비|감가상각비', flat) and len(g) >= 8
        biz = re.search(r'사업의 내용|사업의 개요|주요 제품|매출 및 수주|매출실적', t['s'])
        da = len(g) <= 120 and any(re.search(r'상각', c) and '대손' not in c for r in g for c in r[:3] if val(c) is None)  # depreciation / amortisation lines (notes)
        # segment / region notes: a note table that names segments or regions and carries revenue
        seg = (len(g) <= 40 and re.search(r'주석|부문', t['s']) and re.search(r'매출|영업수익|수익\(', flat)
               and re.search(r'부문|지역|국내|한국|대한민국|중국|아시아|북미|미국|본사 소재지', t['c'] + ' ' + flat + (' 부문' if '영업수익' in flat and '비율' in flat else '')))  # also revenue with shares by line (Naver)
        # revenue by region in the revenue note ("revenue from contracts with customers" by region: NC, L&C Bio), whatever the note is called
        reg = (not seg and len(g) <= 40 and re.search(r'생기는\s*수익|영업수익|매출', flat) and not re.search(r'지분율|결산월|장부금액|소유주식', flat)
               and len(geo) >= 2)
        # region tables of the notes that do not say "revenue" in the table itself (NC, SM, Amorepacific, Kolmar, Naver), and the revenue note's own breakdown (Shift Up)
        if not seg and not reg and len(g) <= 40 and re.search(r'주석|부문|수익', t['s']) and not re.search(r'지분율|결산월|장부금액|소유주식|채권|차입|리스', flat):
            reg = len(geo) >= 2 or bool(re.search(r'(매출액?|영업수익|생기는\s*수익)의?\s*(내용|내역|상세|구성|구분)|범주별\s*수익|지역별', t['c'][-80:]))
        if sga or biz or da or seg or reg: keep.append({'s': t['s'], 'c': t['c'], 'g': g, 'k': ('g' if sga else '') + ('b' if biz else '') + ('d' if da else '') + ('s' if seg else '') + ('r' if reg else '')})
        if (seg or reg) and len(geo) >= 2: at[n] = 1
        elif sga or biz or da or seg or reg: at[n] = 0
    for n in sorted({m for n, v in at.items() if v for m in range(max(0, n - 6), n) if m not in at}):  # a small table shortly before a region table of the notes can be the segment table (SM: no caption, no word for revenue)
        t = ts[n]; g = t['g']
        if '주석' in t['s'] and any(v and t['s'] == ts[m]['s'] for m, v in at.items() if n < m <= n + 6) and 3 <= len(g) <= 14 and any(re.match(r'합\s*계|계$', r[0].replace(' ', '')) for r in g) and any(NUM.match(c.replace(' ', '')) for r in g for c in r) and not re.search(r'지분율|장부금액|채권|차입|리스|상각', ' '.join(sum(g, []))):
            keep.append({'s': t['s'], 'c': t['c'], 'g': g, 'k': 's'})
    return keep

def load_cache():
    try:
        with gzip.open(CACHE_F, 'rt', encoding='utf-8') as f: return json.load(f)
    except Exception: return {}

def save_cache(c):
    with gzip.GzipFile(CACHE_F, 'wb', mtime=0) as z: z.write(json.dumps(c, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode('utf-8'))

def download(rcept, api, key):
    err = None
    for i in range(5):
        try:
            b = urllib.request.urlopen(f'{api}document.xml?crtfc_key={key}&rcept_no={rcept}', timeout=240).read()
            z = zipfile.ZipFile(io.BytesIO(b)); x = z.read(max(z.infolist(), key=lambda i: i.file_size).filename)
            try: return x.decode('utf-8')
            except UnicodeDecodeError: return x.decode('euc-kr', 'replace')
        except zipfile.BadZipFile: return ''  # DART has no document file for this report: remember that, do not retry on every update
        except Exception as e: err = e; time.sleep(4 * (i + 1))
    print('  document failed', rcept, type(err).__name__, flush=True); return None

def ensure(cache, rcepts, api, key):
    """Download the documents that are not cached yet. Returns how many were added."""
    seen = set(cache.setdefault('_d2', []))  # reports already read with the depreciation tables kept (older cache entries lack them)
    seen &= set(cache.setdefault('_s1', []))  # ... and with the segment / region note tables kept
    seen &= set(cache.setdefault('_r1', []))  # ... and with the revenue-by-region tables of the revenue note kept
    seen &= set(cache.setdefault('_r4', []))  # ... or up to six tables before it
    seen &= set(cache.setdefault('_r3', []))  # ... and with the segment table next to a region table
    seen &= set(cache.setdefault('_r2', []))  # ... and with region tables that do not name revenue in the table
    todo = [r for r in rcepts if r not in cache or r not in seen]
    def one(r):
        x = download(r, api, key)
        return r, (pick(tables(x)) if x is not None else None)
    with ThreadPoolExecutor(3) as ex:
        for r, t in ex.map(one, todo):
            if t is not None: cache[r] = t; cache['_d2'].append(r); cache['_s1'].append(r); cache['_r1'].append(r); cache['_r2'].append(r); cache['_r3'].append(r); cache['_r4'].append(r)
    cache.pop('_d', None); cache['_d2'] = sorted(set(cache['_d2'])); cache['_s1'] = sorted(set(cache['_s1'])); cache['_r1'] = sorted(set(cache['_r1'])); cache['_r2'] = sorted(set(cache['_r2'])); cache['_r3'] = sorted(set(cache['_r3'])); cache['_r4'] = sorted(set(cache['_r4']))
    return len(todo)

# ---------- reading the tables ----------
def val(c):
    c = c.replace(' ', '').replace(',', '')
    if c in ('-', '–', '—'): return 0
    m = re.match(r'^\(?(-?\d+)\)?$', c)
    if not m: return None
    return -int(m.group(1)) if c.startswith('(') else int(m.group(1))

S_TOT = re.compile(r'(합계|총계|소계)$|^계$|^판매비(와|및)(일반)?관리비|^합계')
NET = os.environ.get('INDUSTRY', '').strip() == 'net'  # Internet: the operating expenses are one line, split in the notes; the notes leave out small items, so the total may differ by up to 0.6% (it goes to "other")
if NET or os.environ.get('INDUSTRY', '').strip() == 'kgame': S_TOT = re.compile(S_TOT.pattern + '|^영업비용(합계)?$|^비용$')
def s_lab(s): return re.sub(r'(,판관비|\(판관비\)|\(\*\d*\)|\(주\d*\))$', '', re.sub(r'\s', '', s))
# English names of the SG&A lines as the companies file them (the lines themselves are not changed); a line not listed keeps its Korean name
S_EN = {
'간이공사비':'Minor construction','감가상각비':'Depreciation','감가상각비,무형자산상각비':'Depreciation and amortization','감가상각비,무형자산상각비(투자부동산및사용권자산상각비포함)':'Depreciation and amortization (incl. investment property and right-of-use assets)','감가상각비,사용권자산':'Depreciation, right-of-use assets','감가상각비,투자부동산':'Depreciation, investment property','감가상각비-투자부동산':'Depreciation, investment property','감가상각비및무형자산상각비':'Depreciation and amortization','감가상각비및무형자산상각비(투자부동산및사용권자산상각비포함)':'Depreciation and amortization (incl. investment property and right-of-use assets)','감가상각비와무형자산상각비':'Depreciation and amortization','감가상각비와상각비':'Depreciation and amortization',
'건물관리비':'Building management','건물유지비':'Building maintenance','견본비':'Samples','견본품비':'Samples','경상개발비':'Development expenses','경상연구개발비':'Research and development','관리비':'Management fees','광고대행수수료':'Advertising agency fees','광고대행원가':'Advertising agency costs','광고비':'Advertising','광고선전비':'Advertising','광고선전비,판매촉진비':'Advertising and sales promotion','광고선전비및판매촉진비':'Advertising and sales promotion','광고제작원가':'Advertising production costs','교육비':'Training','교육훈련비':'Training',
'급여':'Salaries','급여등':'Salaries and others','급여및상여':'Salaries and bonuses','급여및상여금':'Salaries and bonuses','급여및퇴직급여':'Salaries and retirement benefits','기부금':'Donations','기타':'Other','기타(교육훈련비등)':'Other (training etc.)','기타매출원가':'Other cost of sales','기타비용':'Other expenses','기타비용및연결조정':'Other expenses and consolidation adjustments','기타수수료비용':'Other commissions','기타영업비용':'Other operating expenses','기타원가':'Other costs','기타일반관리비':'Other general and administrative expenses','기타판매비와관리비':'Other selling and administrative expenses',
'당기손익-공정가치측정금융상품처분손실':'Loss on disposal of financial instruments at FVTPL','당기손익-공정가치측정금융상품평가손실':'Loss on valuation of financial instruments at FVTPL','당기손익-공정가치측정금융자산처분손실':'Loss on disposal of financial assets at FVTPL','당기손익-공정가치측정금융자산평가손실':'Loss on valuation of financial assets at FVTPL','당기손익에포함되는퇴직급여비용':'Retirement benefits','당기에인식된주식보상비용':'Share-based compensation',
'대손상각비':'Bad debt expense','대손상각비(대손상각비환입)':'Bad debt expense (reversal)','대손상각비(대손충당금환입)':'Bad debt expense (reversal)','대손상각비(대손충당금환입액)':'Bad debt expense (reversal)','대손상각비(손실충당금환입)':'Bad debt expense (reversal)','대손상각비(환입)':'Bad debt expense (reversal)','대손상각비환입':'Reversal of bad debt expense','대손충당금환입':'Reversal of allowance for bad debts','대외업무활동비':'External affairs expenses','도서인쇄비':'Books and printing','로열티비용':'Royalties','리스감가상각비':'Depreciation, leases','리스료':'Lease payments','마케팅비':'Marketing','매출연동비':'Revenue-linked costs','매출채권손상차손':'Impairment of trade receivables','매출채권손상차손(환입)':'Impairment of trade receivables (reversal)','무형고정자산상각':'Amortization','무형자산상각비':'Amortization','뮤직비디오제작비':'Music video production','변동리스료':'Variable lease payments','보관료':'Storage','보험료':'Insurance',
'복구충당부채(환입)':'Restoration provision (reversal)','복구충당부채의환입':'Reversal of restoration provision','복구충당부채전입액':'Restoration provision','복구충당부채환입액':'Reversal of restoration provision','복구충당비용(환입)':'Restoration provision (reversal)','복리후생비':'Employee benefits','사무관리비':'Office administration','사무용품비':'Office supplies','사업결합':'Business combination','사용권자산감가상각비':'Depreciation, right-of-use assets','사용권자산상각비':'Depreciation, right-of-use assets','상여':'Bonuses','상여금':'Bonuses','상품매입액':'Purchases of merchandise','상품매출원가':'Cost of merchandise sold','상품및제품원가':'Cost of merchandise and finished goods','상품원가':'Cost of merchandise','상품판매원가':'Cost of merchandise sold','성과보상인센티브':'Performance incentives','세금과공과':'Taxes and dues','세금과공과금':'Taxes and dues','소모품비':'Supplies','수도광열비':'Utilities','수선비':'Repairs','수선유지비':'Repairs and maintenance','수출경비':'Export expenses','수출부대비':'Export expenses','수출비':'Export expenses','수출입제비용':'Import and export expenses','수출제비용':'Export expenses','시설사용료':'Facility usage fees','신곡개발비':'New song development','신인개발비':'New artist development','앱수수료/매출원가':'App store fees / cost of sales',
'여비':'Travel','여비교통비':'Travel','연결범위변동':'Change in scope of consolidation','연구개발비':'Research and development','연구와개발비용':'Research and development','영업양수도':'Business transfer','외주가공비':'Outsourced processing','외주가공비등':'Outsourced processing and others','외주비':'Outsourcing','외주용역비':'Outsourced services','운반및보관비':'Freight and storage','운반보관료':'Freight and storage','운반비':'Freight','유통수수료':'Distribution fees','유형자산감가상각비':'Depreciation','유형자산상각비':'Depreciation','의상비':'Costumes','인지대':'Stamp duties','임금':'Wages','임원급여':'Executive pay','임차관리비':'Rent and management fees','임차료':'Rent','잡급':'Temporary staff wages','잡비':'Miscellaneous','재고자산평가손실':'Inventory write-down','재고자산평가손실(환입)':'Inventory write-down (reversal)','재고자산평가손실환입':'Reversal of inventory write-down','전력비':'Electricity','접대비':'Entertainment','정보료':'Information fees','제품/상품매출원가':'Cost of goods and merchandise sold','제품과재공품의변동':'Changes in finished goods and work in progress','제품원가':'Cost of finished goods','조사연구비':'Research expenses','종업원급여':'Employee benefits expense','종업원급여등':'Employee benefits expense and others','종업원급여비용':'Employee benefits expense','종업원주식기준보상거래로부터의비용':'Share-based compensation','주식기준보상':'Share-based compensation','주식보상비':'Share-based compensation','주식보상비용':'Share-based compensation','주식보상비용(환입)':'Share-based compensation (reversal)',
'지급수수료':'Commissions and fees','지급수수료및지급임차료':'Commissions, fees and rent','지급인세':'Royalties paid','지급임차료':'Rent','지급임차료및관리비':'Rent and management fees','직원급여':'Staff salaries','차량유지비':'Vehicle maintenance','창고보관료':'Warehouse storage','충당부채전입액':'Provisions','충당부채환입액':'Reversal of provisions','콘텐츠수수료':'Content fees','타계정대체및기타비용':'Transfers to other accounts and other expenses','통신비':'Communications','퇴직급여':'Retirement benefits','퇴직급여제도와관련된비용':'Retirement benefits','투자부동산감가상각비':'Depreciation, investment property','투자부동산상각비':'Depreciation, investment property','판매대행료':'Sales agency fees','판매보증비':'Warranty expense','판매보증비(환입)':'Warranty expense (reversal)','판매보증비용':'Warranty expense','판매보증비용(환입)':'Warranty expense (reversal)','판매수수료':'Sales commissions','판매촉진비':'Sales promotion','포장비':'Packaging','품질보증비':'Warranty expense','프로젝트손실충당부채전입액':'Provision for project losses','하자보수비':'Defect repairs','해고급여':'Termination benefits','해외시장개척비':'Overseas market development','행사비':'Events','협회비':'Membership fees','홍보촉진비':'Promotion','홍보판촉비':'Promotion','확정급여제도와관련된비용':'Defined benefit plan expense','환경유지비':'Environmental maintenance','회선비':'Line charges','회의비':'Meetings',
}
def s_en(l): return S_EN.get(re.sub(r'\(주석\d+참조\)', '', l), l)
# SG&A lines grouped into the same few items for every company, first match wins
SGA_CATS = [('bad', 'Bad debt expense', r'대손'), ('sbc', 'Share-based compensation', r'주식보상|주식기준보상'),
    ('pay', 'Salaries & retirement benefits', r'급여|상여|잡급|인건비|^임금'), ('ben', 'Employee benefits', r'복리후생'),
    ('adv', 'Advertising & promotion', r'광고선전|판매촉진'), ('scom', 'Sales & distribution commissions', r'판매수수료|유통수수료'),
    ('fee', 'Commissions & service fees', r'지급수수료|외주용역'), ('frt', 'Freight, storage & packaging', r'운반|보관|포장비'),
    ('exp', 'Export expenses', r'수출|해외시장개척'), ('rnd', 'R&D', r'연구|개발비'), ('da', 'Depreciation & amortisation', r'상각비'),
    ('rent', 'Rent', r'임차료|리스료'), ('smp', 'Samples', r'견본'), ('tax', 'Taxes & dues', r'세금과공과')]
if NET:  # other wordings; bad debts are listed only now and then, so they stay in "other"
    SGA_CATS = [(k, n, {'adv': r'광고선전|광고비|판매촉진', 'sbc': r'주식보상|주식기준보상', 'pay': r'급여(?!채무)|상여|잡급'}.get(k, rx)) for k, n, rx in SGA_CATS if k != 'bad']
def s_cat(label):
    for k, _, rx in SGA_CATS:
        if re.search(rx, label): return k
    return 'other'

def sga_match(ts, target):
    """SG&A lines {label: KRW} from the first SG&A-like table with a column whose total equals target."""
    if not target: return None
    for t in ts:
        g = t['g']
        if 'g' not in t['k'] or (NET and '연결' not in t['s']) or re.search(r'재고자산의\s*변동|원재료', ' '.join(r[0] + ' ' + (r[1] if len(r) > 1 else '') for r in g)): continue
        for c in range(1, max(len(r) for r in g)):
            rows = []
            for r in g:
                if re.match(r'\d\.(관리비|판매비)$', s_lab(r[0])): continue  # sub-totals (NC)
                v = val(r[c]) if len(r) > c else None
                names = [x for x in r[:c] if x.strip() and val(x) is None]
                if v is not None and names: rows.append((s_lab(names[-1]), v))
            if len(rows) < 6: continue
            head = next((i for i, (l, _) in enumerate(rows) if l == '영업비용'), None)
            if head and head < len(rows) - 6 and any(near(rows[head][1] * u, target) for u in (1, 1000, 1000000)):  # one table from revenue to operating profit (Devsisters): the lines below "operating expenses"
                rows = [rows[head]] + [r for r in rows[head + 1:] if not re.match('영업(손익|이익|손실)', r[0])]
            tot = [v for l, v in rows if S_TOT.search(l)]; items = [(l, v) for l, v in rows if not S_TOT.search(l)]
            if not tot and len(items) > 6 and items[-1][1] and abs(sum(v for _, v in items[:-1]) - items[-1][1]) <= abs(items[-1][1]) * 0.0005: tot = [items.pop()[1]]  # a total under a misspelt name (SM 2024: 판배비와관리비)
            for u in (1, 1000, 1000000):
                if any(abs(x - target) <= max(abs(target) * (0.006 if NET else 0.001), 2 * u) for x in [x * u for x in tot] + [sum(v for _, v in items) * u]):
                    out = collections.OrderedDict()
                    for l, v in items: out[l] = out.get(l, 0) + v * u
                    if abs(sum(out.values()) - target) <= abs(target) * 0.02: return out
    return None

nz = lambda s: re.sub(r'[\s·ㆍ]|\(주\d*\)|\(\*\d*\)|주\d\)', '', s)
R_TOT = re.compile(r'^(총?합계|총계|계|소계|누계|매출(액)?(합계|총계|계)|합계\(.*\))$')
DOM = {'내수': 'dom', '국내': 'dom', '수출': 'exp', '해외': 'exp'}
CHAN = re.compile(r'온라인|오프라인|홈쇼핑|자사몰|백화점|면세점|B2B|B2C')

KMED = os.environ.get('INDUSTRY', '').strip() == 'kmed'
def rev_tables(ts, T):
    """Tables of the business section whose rows add up to revenue T: a list of [(label path, KRW)]."""
    out = []
    if not T: return out
    for t in ts:
        g = t['g']
        if 'b' not in t['k'] or not re.search(r'매출|수익|제품|판매', (t['s'] + t['c'] + ''.join(''.join(r) for r in g[:3 if KMED else 1])).replace(' ', '') if KMED else t['s'] + t['c'] + ' '.join(g[0])): continue  # K-Medical: also "판 매 구 분", and a first row that only names the periods
        g = [[re.sub(r'(?<=\d)\s*\(\$.*$', '', x) for x in r] for r in g]  # "1,226,214 ($1,145...)": the amount in dollars beside the won figure (PharmaResearch to 2018)
        for c in range(1, max(len(r) for r in g)):
            done = False
            for u in (1, 1000, 1000000):
                rows = []
                for r in g:
                    v = val(r[c]) if len(r) > c else None
                    if v is None: continue
                    fn = next((i for i, x in enumerate(r) if val(x) is not None and all(val(z) is not None for z in r[i:c])), c)  # a "-" standing among the labels is not a figure (Classys 2025: rental income | - | domestic)
                    labs = []
                    for x in r[:min(fn, c)]:
                        x = nz(x)
                        if x and x not in ('-', '–', '—') and (not labs or labs[-1] != x): labs.append(x)
                    nums = tuple(r[min(fn, c):])
                    if rows and rows[-1][2] == nums and v != 0 and rows[-1][0][:1] == labs[:1]: continue  # one merged cell repeated on several rows
                    rows.append((labs, v * u, nums))
                for l, v, _ in rows:  # a segment's own total, named after the segment (LG U+: ㈜LG유플러스 부문 합계): marked as a total
                    if len(l) > 1 and l[-1].startswith(l[0]) and re.search('(합계|소계)$', l[-1]): l.append('소계')
                tot = [v for l, v, _ in rows if l and R_TOT.match(l[0])]  # no grand total, only a total for domestic and one for export (APR 2022)
                if not any(abs(v - T) <= max(abs(T) * 0.0005, 1.5 * u) for _, v, _ in rows) and not (len(tot) >= 2 and abs(sum(tot) - T) <= max(abs(T) * 0.0005, 1.5 * u)): continue
                leaf = [(l, v) for l, v, _ in rows if l and not any(R_TOT.match(x) or KMED and x.endswith('소계') for x in l)]  # "제품 소계" (PharmaResearch to 2018)
                if len(leaf) >= 2 and abs(sum(v for _, v in leaf) - T) <= abs(T) * 0.005: out.append(leaf); done = True
                break
            if done: break
    return out

ADJ = re.compile(r'연결조정|내부거래|조정')
SEG_ALIAS = [(r'LG유플러스', 'LG U+'), (r'헬로비전', 'LG HelloVision'), (r'^단말기판매', '단말기판매'), (r'MC\(MassCosmetic\)|DB\(DailyBeauty\)|헤어앤뷰티|Hair&Beauty', '데일리뷰티'), (r'^화장품사업(부문)?$', '화장품'), (r'^(전문의약품|제약)$', '제약'),
    (r'^(식품|H&B)$', '식품·H&B'), (r'^(기초|기초화장품)$', '기초'), (r'^(색조|색조화장품)$', '색조'), (r'^etc$', '기타'), (r'^Beauty$', '뷰티'), (r'^화장품/뷰티$', '화장품·뷰티'), (r'^패션$', 'Fashion'), (r'^HB&B$', '식품·H&B'), (r'^임대(/기타)?$', '임대·기타'), (r'연결조정.*', '연결조정')]
def alias(x):
    for rx, a in SEG_ALIAS:
        m = re.search(rx, x)
        if m: return a(m) if callable(a) else a
    return x
EN = {'화장품': 'Cosmetics', '뷰티': 'Beauty', '뷰티디바이스': 'Beauty devices', '기타': 'Other', 'Fashion': 'Fashion', '기초': 'Skincare', '색조': 'Makeup',
    '패키징': 'Packaging', '제약': 'Pharma', '식품·H&B': 'Food / H&B', '임대·기타': 'Rental / other', '화장품·뷰티': 'Cosmetics / Beauty', '연결조정': 'Consolidation adjustment', '제품': 'Products', '상품': 'Merchandise',
    '용역': 'Services', '제품매출': 'Product sales', '기타매출': 'Other sales', '미스트': 'Mist', '선케어': 'Sun care', '크림': 'Cream', '마스크팩': 'Mask pack',
    '이너뷰티': 'Inner beauty', '홈뷰티기기': 'Home beauty devices', '데일리뷰티': 'Daily Beauty (hair, body, oral)', '자사몰': 'Own online mall', '기타온라인': 'Other online',
    'H&B스토어': 'H&B stores', '백화점': 'Department stores', '면세점': 'Duty free', '홈쇼핑': 'Home shopping', '해외B2B': 'Overseas B2B', '온라인': 'Online', '오프라인': 'Offline',
    'H&B등': 'H&B stores etc.', '벤더등': 'Vendors etc.', '내수': 'Domestic', '수출': 'Export', '국내': 'Domestic', '해외': 'Overseas', '건강기능식품': 'Health supplements'}
KPOP = os.environ.get('INDUSTRY', '').strip() == 'kpop'
if KPOP:  # K-Pop agencies. HYBE, YG and JYP renamed lines; without one name, Q4 (full year minus nine months) would come out wrong
    SEG_ALIAS = [(r'^(상제품|기타사업|공연|음악서비스)매출$', lambda m: m.group(1)), (r'^앨범$', '음반/음원'), (r'^광고,출연료,매니지먼트$', '광고,출연료'), (r'^매니지먼트사업및기타$', '매니지먼트사업')]
    EN = {**EN, '음반/음원': 'Recorded music (albums, streaming)', '음반': 'Albums', '음원': 'Streaming', '음반사업': 'Recorded music', '공연': 'Concerts', 'MD및라이선싱': 'Merchandise & licensing',
        '콘텐츠': 'Content', '광고,출연료': 'Ads & appearances', '팬클럽등기타': 'Fan club & other', '엔터테인먼트': 'Entertainment',
        '매니지먼트': 'Artist management', '매니지먼트사업': 'Artist management', '콘서트': 'Concerts', '출연료': 'Appearance fees', '광고': 'Advertising', '광고사업': 'Advertising', '여행': 'Travel',
        '상제품': 'Goods (albums, merchandise)', '기타사업': 'Other', '음악서비스': 'Music services', '방송제작': 'TV production', 'MD': 'Merchandise'}
EN.update({'LG U+': 'LG U+', 'LG HelloVision': 'LG HelloVision', '통신및기타매출': 'Telecom and other revenue', '단말기판매': 'Handset sales', '상제품매출액': 'Merchandise and product sales', '용역매출액': 'Service revenue', '음악서비스매출액': 'Music service revenue', '방송제작매출액': 'Broadcast production revenue', '공연매출액': 'Concert revenue', '광고사업매출액': 'Advertising revenue', '펌프형용기': 'Pump containers', '튜브형용기': 'Tube containers', '견본품': 'Samples', '미용의료기기': 'Aesthetic medical devices', '장비': 'Equipment', '구이루다품목(피흡수합병법인)': 'Former Iruda products (merged company)', '의료기기(해외)': 'Medical devices (overseas)', '의료기기(국내)': 'Medical devices (Korea)', '대리점등': 'Distributors and others', '대리점등(대리점,딜러)': 'Distributors and others (agents, dealers)', '직판(자사몰,장비직영)': 'Direct sales (own online store, equipment)', '직판(일본및브라질)': 'Direct sales (Japan and Brazil)', '직판(일본및남미)': 'Direct sales (Japan and South America)', '홈케어': 'Home care', '국내외온오프라인': 'Online and offline, Korea and overseas', '임대': 'Rental', '국내외': 'Korea and overseas', '상품매출': 'Merchandise sales', 'PDRN군': 'PDRN group', '기타매출': 'Other sales', '의료기기': 'Medical devices', '의약품': 'Pharmaceuticals', '소모품': 'Consumables', '클래시스(CLASSYS)': 'Classys', '클래시스(CLASSYS)브랜드': 'Classys brand', '클루덤(Cluederm)': 'Cluederm', '클루덤(Cluederm)브랜드': 'Cluederm brand', '화장품및개인용미용기기': 'Cosmetics and personal beauty devices'})
en = lambda parts: ': '.join(EN.get(p, p) for p in parts)

KGAME = os.environ.get('INDUSTRY', '').strip() == 'kgame'
# K-Game: companies list revenue by game, by platform or both, and change the layout every few years. Each row gets one label, first match wins.
GAME_CATS = [(r'^게임/쿠키런', 'Games'), (r'중단영업|내부거래|조정', 'Adjustment'), (r'^광고', 'Advertising'), (r'미디어|콘텐츠서비스|방송|공연', 'Media & content'), (r'임대', 'Rental'), (r'로열티', 'Royalties'),
    (r'인터넷/기타$', 'Other'), (r'레볼루션', 'Mobile'), (r'모바일캐주얼', 'Mobile casual'), (r'리니지2M', 'Lineage 2M'), (r'리니지M', 'Lineage M'), (r'리니지W', 'Lineage W'), (r'리니지(II|2)', 'Lineage 2'), (r'리니지', 'Lineage'),
    (r'아이온2', 'AION 2'), (r'아이온', 'AION'), (r'길드워', 'Guild Wars 2'), (r'블레이드(앤|&)소울(2|II)', 'Other'), (r'블레이드(앤|&)소울', 'Blade & Soul'), (r'와일드스타', 'WildStar'), (r'기타PC', 'Other PC games'),
    (r'니케', 'Goddess of Victory: Nikke'), (r'스텔라블레이드', 'Stellar Blade'), (r'데스티니차일드', 'Destiny Child'), (r'검은사막', 'Black Desert IP'), (r'EVE', 'EVE IP'),
    (r'^게임사업(부문)?/온라인게임등', 'Games'), (r'PC/콘솔', 'PC & console'), (r'콘솔', 'Console'), (r'^모바일|/모바일', 'Mobile'), (r'PC|온라인|인터넷', 'PC / online'),
    (r'^IP|라이[센선]스|^상품', 'IP & merchandise'), (r'^게임(매출)?$', 'Games')]
PC_TITLES = {'Lineage', 'Lineage 2', 'AION', 'Blade & Soul', 'Guild Wars 2', 'WildStar'}
GAME_GEO = [(r'^(대한민국|한국)$', 'CountryOfDomicile'), (r'^아시아$', 'Asia'), (r'^아메리카/유럽$', 'AmericaEurope'), (r'^아메리카$|^북미$', 'Americas'), (r'^유럽$', 'Europe'), (r'^기타(지역)?$', 'AllOtherGeographicalAreas')]
GAME_DOM = {**DOM, '국외': 'exp'}
def game_groups(ts, T):
    """rev_groups for K-Game: prod = game or platform (the table with the most lines), dx = domestic / export, geo = region."""
    res = {}
    for leaf in rev_tables(ts, T):
        geo = [next((k for rx, k in GAME_GEO if re.search(rx, l[-1])), None) for l, _ in leaf]
        if sum(g not in (None, 'AllOtherGeographicalAreas') for g in geo) >= 2:
            if 'geo' not in res and None not in geo:
                d = res['geo'] = collections.OrderedDict()
                for g, (_, v) in zip(geo, leaf): d[(g,)] = d.get((g,), 0) + v
            continue
        dom = [next((GAME_DOM[x] for x in l if x in GAME_DOM), None) for l, _ in leaf]
        if None not in dom and 'dx' not in res:
            d = res['dx'] = collections.OrderedDict()
            for k, (_, v) in zip(dom, leaf): d[('내수',) if k == 'dom' else ('수출',)] = d.get(('내수',) if k == 'dom' else ('수출',), 0) + v
        d = collections.OrderedDict(); shared = set(leaf[0][0]).intersection(*(l for l, _ in leaf))
        for l, v in leaf:
            path = '/'.join(x for x in l if x not in GAME_DOM); own = '/'.join(x for x in l if x not in GAME_DOM and x not in shared)  # a cell that stands on every line ("mobile games etc.", NC) says nothing about the line
            k = (next((n for rx, n in GAME_CATS if re.search(rx, path if '게임/' in rx or not own else own)), 'Other'),)
            d[k] = d.get(k, 0) + v
        if len(d) >= 2 and len(d) > len(res.get('prod', ())): res['prod'] = d
    return res

REGION = re.compile(r'^(국내|한국|대한민국|아시아|북미|미주|미국|일본|중국|유럽|동남아|온라인|기타(국가|지역)?)')
def rev_groups(ts, T):
    """{group: {label tuple: KRW}} for prod (product / business), dx (domestic / export) and ch (channel)."""
    if KGAME: return game_groups(ts, T)
    res = {}
    for leaf in rev_tables(ts, T):
        where = [REGION.match(l[-1]) for l, _ in leaf]
        if all(where) and len({m.group(0) for m in where}) >= 3:  # sales by region (HYBE): one line per region, whatever kind of revenue it stands under
            if 'geo' not in res:
                d = res['geo'] = collections.OrderedDict()
                for l, v in leaf: k = (n_key('geo', l[-1], ()),); d[k] = d.get(k, 0) + v
            continue
        dom = [next((DOM[x] for x in l if x in DOM), None) for l, _ in leaf]
        if sum(d is not None for d in dom) >= 2:
            if any(CHAN.search(x) for l, _ in leaf for x in l):
                if 'ch' not in res: res['ch'] = {tuple(l): v for l, v in leaf}
            elif 'dx' not in res:
                d = collections.OrderedDict()
                for (l, v), k in zip(leaf, dom):
                    key = ('내수',) if k == 'dom' else ('수출',) if k == 'exp' else ('연결조정',) if any(ADJ.search(x) for x in l) else ('기타',)
                    d[key] = d.get(key, 0) + v
                res['dx'] = d
            continue
        if sum(any(CHAN.search(x) for x in l) for l, _ in leaf) >= 2:  # one line that happens to hold such a word is not a channel table (SKT: 온라인정보제공업)
            if 'ch' not in res: res['ch'] = {tuple(l): v for l, v in leaf}
            continue
        if 'prod' in res: continue
        paths = [[alias(x) for x in l] for l, _ in leaf]; d = collections.OrderedDict()
        for p, (_, v) in zip(paths, leaf):
            same = [q for q in paths if q[0] == p[0]]
            key = (p[0],)
            if len(same) > 1:
                i = next((i for i in range(1, len(p)) if len({tuple(q[i:i + 1]) for q in same}) > 1), None)
                if i is not None: key = (p[0], p[i])
            d[key] = d.get(key, 0) + v
        if len(d) >= 2: res['prod'] = d
    return res

def parent_exports(rep, cache):
    """{period: KRW} export revenue of the parent company alone, for reports whose sales table (in KRW mn) covers only the parent and so
    does not add up to consolidated revenue (L&C Bio). Reads the row "total / export"; the table gives the year to date."""
    cum = {}
    for yk, e in rep.items():
        for t in cache.get(e['rcept_no']) or []:
            if 'b' not in t['k']: continue
            v = next((next((val(x) for x in r if val(x) is not None), None) for r in t['g'] if nz(r[0]) == '합계' and '수출' in map(nz, r[1:3])), None)
            if v is not None: cum[yk] = v * 1e6; break
    out = {}
    for (y, k), v in cum.items():
        if k == 'A': out[f'{y}FY'] = v
        if k == '1': out[f'{y}Q1'] = v
        elif (y, {'2': '1', '3': '2', 'A': '3'}[k]) in cum: out[f'{y}Q{4 if k == "A" else k}'] = v - cum[(y, {'2': '1', '3': '2', 'A': '3'}[k])]
    return out

# ---------- depreciation & amortisation (for EBITDA) ----------
# Some companies show D&A only in the notes, not on the face of the cash flow statement. Two kinds of note table
# are read, consolidated notes only: (1) a cash flow / nature-of-expense table listing PPE depreciation and
# intangible amortisation (+ right-of-use, investment property) on their own rows; (2) failing that, the
# roll-forward tables of PPE, intangibles, investment property and right-of-use assets (the first table of each
# is the current period). D&A = PPE + intangibles + right-of-use assets. Units vary by table, so the unit is the one that puts D&A between 0.2% and 30% of revenue.
DA_PPE = re.compile(r'^(유형자산)?감가상각비(에대한조정|조정|,유형자산)?$|^감가상각비\(유형자산\)$')
DA_INT = re.compile(r'^(무형자산|기타)?상각비(에대한조정|조정|,영업권.*)?$|^무형자산상각비')
DA_ROU = re.compile(r'사용권자산.*상각비|^리스감가상각비|감가상각비,사용권자산')
DA_IVP = re.compile(r'투자부동산.*감가상각비|감가상각비,투자부동산')
def _rlab(r):
    """a row's own label: the last text cell before its first number (nested tables repeat the parent in column 0)"""
    lab = ''
    for x in r:
        if val(x) is not None and x.strip(): break
        if x.strip(): lab = x
    return lab
def _dlab(x): return re.sub(r'\s|\(\*\d*\)|\(주\d*\)', '', x)
def _dkind(l):
    if '대손' in l or '누계' in l or '상각후' in l or '판관' in l: return None
    if re.match(r'^감가상각비(와|및)(무형자산)?상각비', l): return 'all'
    return 'rou' if DA_ROU.search(l) else 'ivp' if DA_IVP.search(l) else 'ppe' if DA_PPE.match(l) else 'int' if DA_INT.match(l) else None
def _dcol(g, roll):
    w = max(len(r) for r in g)
    hdr = [' '.join(r[i] if len(r) > i else '' for r in g[:3]) for i in range(w)]
    nums = [i for i in range(1, w) if any(len(r) > i and val(r[i]) not in (None, 0) for r in g)]
    if not nums: return None
    if roll:
        tot = [i for i in nums if re.search(r'합계|계$|총계', hdr[i])]
        return tot[-1] if tot else nums[-1]
    cum = [i for i in nums if re.search(r'누적', hdr[i])]  # quarterly tables: 3 months / year to date, current period first
    return cum[0] if cum else nums[0]
def _dunit(x, rev):
    for u in (1, 1000, 1000000):
        if 0.002 * abs(rev) <= x * u <= 0.3 * abs(rev): return x * u
    return None
def consolidated(ts): return [t for t in ts if '연결' in t['s']] or ts  # a company without subsidiaries has separate statements only
def da_cum(ts, rev, year=9999, before=None, opex=None):
    """(year-to-date D&A in KRW, 'flow' or 'roll') from the consolidated notes, or None. Of several flow tables the
    first one close to the largest total wins: SG&A-only or cost-of-sales-only tables list just part of D&A, and a
    comparative-period table comes after the current one. Roll-forwards count only when
    PPE, intangibles and (from 2019, IFRS 16) right-of-use assets are all found."""
    if not ts or not rev: return None
    flows, spare, roll = [], [], {}
    for t in consolidated(ts):
        g = t['g']; cost = False
        if not re.search('[dg]', t['k']): continue
        if re.search(r'판매비|판관비|부문', t['s'] + ' '.join(g[0]) + t['c'][-50:]): continue
        labs = [_dlab(_rlab(r)) for r in g]
        kinds = [_dkind(l) for l in labs]
        is_roll = any(re.search(r'기초|기말', l) for l in labs)
        if is_roll:
            where = t['s'] if re.search(r'자산|리스', t['s']) else t['c'][-80:]  # older reports: one title for all notes, the note heading is in the text before the table
            kk = 'ivp' if '투자부동산' in where else 'rou' if re.search('사용권|리스', where) else 'int' if '무형자산' in where else 'ppe' if '유형자산' in where else None
            if not kk or kk in roll or re.search(r'전기|전분기|전반기', where[-40:]): continue
        elif not ('ppe' in kinds and 'int' in kinds or 'all' in kinds): continue
        elif (cost := bool(opex) and any(re.search('급여', l) for l in labs) and any(val(c) and near(val(c) * u, opex) for r in g[-3:] + [r for r in g if _dlab(_rlab(r)) == '영업비용'] for c in r[1:] for u in (1, 1000))): pass
        elif any(re.search(r'급여', l) for l in labs) and not any(re.search(r'원재료|재고자산|매입|순이익|조정|창출|이자비용|외화환산|^법인세비용', l) for l in labs): continue  # an SG&A table without a heading
        i = _dcol(g, is_roll)
        if i is None: continue
        got = {}
        for r, k in zip(g, kinds):
            v = val(r[i]) if len(r) > i else None
            if is_roll and k: k = kk
            if k and k != 'ivp' and v is not None and k not in got and not (is_roll and k == 'all'): got[k] = abs(v)  # investment property left out: not part of operations
        if is_roll:
            if kk in got: roll[kk] = got[kk]
        elif got:
            if 'all' in got: got = {k: v for k, v in got.items() if k in ('all', 'rou')}
            x = _dunit(sum(got.values()), rev)
            if x: (spare if cost else flows).append(x)
    flows = flows or spare
    if before and any(abs(x - before) > 1e-4 * before for x in flows): flows = [x for x in flows if abs(x - before) > 1e-4 * before]  # last year's figure, given for comparison
    if flows: return next(x for x in flows if x >= max(flows) * 0.75), 'flow'  # the current period comes before the comparative one
    if 'ppe' in roll and 'int' in roll and ('rou' in roll or year < 2019):
        x = _dunit(sum(roll.values()), rev)
        if x: return x, 'roll'
    return None

T_AM = re.compile(r'^(유형자산|무형자산|사용권자산)?의?(감가)?상각(비|액)?(\(.*\))?$')
T_ROU = re.compile(r'(?=.*사용권자산)(?=.*상각비)(?!.*(누계|전대|투자부동산))')
def da_ties(ts, bs):
    """Year-to-date D&A in KRW from the notes on tangible, intangible and right-of-use assets, or None. A table counts only when its closing balance is the balance sheet figure of the same report, so no heading is needed to know what it is."""
    want = {k: bs[k] for k in ('b_ppe', 'b_intang', 'b_rou') if bs.get(k)}
    if not ts or not {'b_ppe', 'b_intang'} <= set(want): return None
    own, got, weak = consolidated(ts), {}, False
    cell = lambda r, c: val(r[c]) if len(r) > c and r[c].strip() else None
    for t in own:
        g = t['g']; labs = [_dlab(_rlab(r)) for r in g]
        am = [r for r, l in zip(g, labs) if T_AM.match(l)]
        end = [r for r, l in zip(g, labs) if re.search('기말|분기말|반기말', l) and not re.search('기초|전기말', l)]
        if not am or not end: continue
        for c in range(1, max(len(r) for r in g)):
            hit = next(((k, u) for r in end for u in (1, 1000, 1000000) for k, x in want.items() if k not in got and cell(r, c) and abs(cell(r, c) * u - x) <= max(2 * u, abs(x) * 2e-5)), None)
            if hit: got[hit[0]] = sum(abs(cell(r, c) or 0) for r in am) * hit[1]; break
    if 'b_rou' in want and 'b_rou' not in got:  # leases often come without a roll-forward: the depreciation line of the lease note
        def fits(v): return next((v * u for u in (1, 1000, 1000000) if v and 0.01 <= v * u / want['b_rou'] <= 1.2), None)
        for t in own:
            g = t['g']; w = max(len(r) for r in g); x = None
            cum = [i for i in range(1, w) if any('누적' in (r[i] if len(r) > i else '') for r in g[:4])]
            first = lambda r: next((cell(r, i) for i in (cum or range(1, w)) if cell(r, i)), None)
            for n, r in enumerate(g):
                if T_ROU.search(_dlab(_rlab(r))) and '기초' not in ''.join(x[0] for x in g):
                    x = first(r)
                    if x is None:  # a heading with one line per kind of asset below it and their total
                        tot = next((q for q in g[n + 1:n + 12] if R_TOT.match(_dlab(_rlab(q)))), None)
                        x = first(tot) if tot else None
                    break
            if x is None and any(T_ROU.search(_dlab(c)) for c in g[0]):
                i = next(i for i, c in enumerate(g[0]) if T_ROU.search(_dlab(c))); tot = next((r for r in g if re.search('합계$', _dlab(_rlab(r)))), None)
                x = cell(tot, i) if tot else None
            if x and fits(abs(x)): got['b_rou'] = fits(abs(x)); weak = True; break
    return (sum(got.values()), weak) if set(got) == set(want) else None

def da(rep, cache):
    """{(year, report key): (year-to-date D&A in KRW, source)} read from the notes of each report."""
    out = {}
    for (y, k), e in sorted(rep.items()):
        if 'rev' not in e: continue
        v3, vc = e['rev']; i = 0 if k in 'A1' else 1
        whole = e['rev'][i] - e['op'][i] if 'op' in e and None not in (e['rev'][i], e['op'][i]) else None  # all operating expenses: a list that adds up to them holds all D&A
        v = da_cum(cache.get(e['rcept_no']), v3 if k in 'A1' else vc, y, out.get((y - 1, k), (None,))[0], whole)
        x = da_ties(cache.get(e['rcept_no']), e['bs'])
        x, weak = x or (None, False)
        lo, hi = (0.25, 4) if weak else (0.9, 1.25)
        if x and (not v or v[1] != 'flow' or not lo < v[0] / x < hi): v = (x, 'flow' if weak else 'tied')
        elif x and not weak and abs(x - v[0]) <= 0.02 * x: v = (v[0], 'tied')
        if v: out[(y, k)] = v
    return out

TOTW = re.compile(r'^(총?합계|지역합계|총계|계|소계|누계|연결(후)?(금액|합계)?|연결재무제표|합계\(.*\)|부문합계|부문계|단순합계|조정전(합계)?|조정후(금액|합계)?|보고부문(합계|계)|총부문.*|전체)$')
ADJW = re.compile(r'조정|제거|내부거래|내부매출')
REVW = re.compile(r'^(총?매출액?|영업수익|수익\(매출액\)|외부고객(으로부터의|에대한)?(매출|수익)(액)?|순매출액?|매출액\(외부\)|외부매출액?|총부문수익|부문수익)')
OPW = re.compile(r'^(영업이익|영업손익|영업손실|부문영업|보고부문영업)')
GEOW = re.compile(r'^(한국|국내|대한민국|본사소재지국가|국외|해외|외국|아시아|중국|미국|북미|미주|유럽|일본|기타(국가|지역|아시아)?|프랑스|캐나다|러시아|베트남|인도네시아|태국|동남아|호주|홍콩|대만|싱가포르|말레이시아)')
near = lambda v, T, u=1: abs(v - T) <= max(abs(T) * 0.0005, 1.5 * u)
def n_lab(x): return re.sub(r'(사업)?부문$|매출액?$|\(주\d*\)|\(\*\d*\)', '', nz(x)) or nz(x)
def notes(ts, T, OP):
    """Segment / region note tables whose parts add up to revenue T: [(kind, {label: KRW}, {label: op KRW} or None)]"""
    out = []
    if not T: return out
    for t in ts:
        only = 'r' in t['k'] and 's' not in t['k']  # a table kept for its regions: nothing else is read from it
        if not only and ('s' not in t['k'] or '연결' not in t['s']): continue
        g = t['g']; res = also = None; flat = ' '.join(sum(g, []))
        loose = t['k'] == 's' and not (re.search(r'매출|영업수익|수익\(', flat) and re.search(r'부문|지역|국내|한국|대한민국|중국|아시아|북미|미국|본사 소재지', t['c'] + ' ' + flat + (' 부문' if '영업수익' in flat and '비율' in flat else '')))
        body = [r for r in g if any(val(x) is not None and re.search(r'\d', x) for x in r)]
        if len(body) >= 3 and len({nz(r[0]).replace('합계', '') for r in body}) == 1 and all(len(r) > 2 and val(r[1]) is None for r in body):  # the first column says the same on every line (Pearl Abyss: 지역): the label is the last text cell
            n = min(next((i for i, x in enumerate(r) if val(x) is not None and re.search(r'\d', x)), len(r)) for r in body)  # label columns
            short = min((nz(r[0]) for r in body), key=len)  # the total line says the same plus 합계 (KT 2026: 부문의 합계 / 부문의 합계 합계)
            g = [[('합계' if nz(r[0]) != short else next((x for x in r[:n][::-1] if ADJW.search(x)), r[n - 1]))] + r[n:] if r in body else r[n - 1:] for r in g]  # an elimination line is named in an earlier cell (KT 2026: 부문간 제거한 금액 | 부문 합계)
        elif len(body) >= 4 and all(len(r) > 2 and val(r[1]) is None and nz(r[0]) for r in body) and len({nz(r[0]) for r in body}) < len(body) and all(nz(r[1]) in ('국내', '해외', '국외', nz(r[0])) for r in body):  # two label columns, the first repeated (Neowiz: 게임사업 | 국내, 게임사업 | 해외): the segment is the first, lines of one segment are added up
            g = [[r[0]] + r[2:] if r in body else r[:1] + r[2:] for r in g]; seen = {}
            for r in [r for r in g if any(val(x) is not None and re.search(r'\d', x) for x in r)]:
                if nz(r[0]) in seen:
                    o = seen[nz(r[0])]; o[1:] = [x if val(x) is None or val(y) is None else str(val(x) + val(y)) for x, y in zip(o[1:], r[1:])]; g.remove(r)
                else: seen[nz(r[0])] = r
        for u in (1, 1000, 1000000):
            V = [[(val(x) * u if val(x) is not None and re.search(r'\d', x) or val(x) == 0 and x.strip() in '-–—' else None) if val(x) is not None else None for x in r] for r in g]
            cells = [(i, c) for i, r in enumerate(V) for c, v in enumerate(r) if v is not None and v != 0 and near(v, T, u)]
            for i, c in cells:
                # A: segments across the columns of row i
                head = lambda cc: [nz(g[h][cc]) for h in range(i) if cc < len(g[h]) and val(g[h][cc]) is None and nz(g[h][cc])]
                rowlab = nz(g[i][0])
                if REVW.match(rowlab) or '매출' in rowlab or '수익' in rowlab or TOTW.match(rowlab) and i > 1:  # also the total line of a table with kinds of revenue down and regions across (Kolmar)
                    head0 = head; span = lambda cc: head0(cc)[-1] if head0(cc) and head0(cc)[-1] in ('3개월', '누적') else None  # each part has a three-month and a year-to-date column (KT)
                    if span(c): head = lambda cc: head0(cc)[:-1] if span(cc) == span(c) else []
                    head1 = head; head = lambda cc: head1(cc)[:1 + max(j for j, x in enumerate(head1(cc)) if re.search('제거|조정', x))] if any(re.search('제거|조정', x) for x in head1(cc)) else head1(cc)  # an elimination column is named higher up in the heading (APR: 부문간 제거한 금액 above 부문 합계)
                    for lo in range(c - 1, 0, -1):
                        cols = [cc for cc in range(lo, c) if V[i][cc] is not None and head(cc) and not TOTW.match(head(cc)[-1])]
                        if len(cols) >= 2 and near(sum(V[i][cc] for cc in cols), T, 2 * u):
                            d = collections.OrderedDict((n_lab(head(cc)[-1]), V[i][cc]) for cc in cols)
                            op = None
                            for j in range(i + 1, len(g)):
                                if OPW.match(nz(g[j][0])) and all(cc < len(V[j]) and V[j][cc] is not None for cc in cols):
                                    op = collections.OrderedDict((n_lab(head(cc)[-1]), V[j][cc]) for cc in cols); break
                            if len(d) == len(cols): res = (d, op)
                            break
                # B: segments down the rows of column c
                if TOTW.match(nz(g[i][0])) or re.search('(매출액?|수익)합계$|^계속영업소계$', nz(g[i][0])):  # also when the columns were read: a table can give regions across and kinds of revenue down (PharmaResearch)
                    rows = [j for j in range(i) if c < len(V[j]) and V[j][c] is not None and nz(g[j][0]) and val(g[j][0]) is None and not TOTW.match(nz(g[j][0]))]
                    # keep only the rows after the last header row
                    if len(rows) >= 2 and near(sum(V[j][c] for j in rows), T, 2 * u):
                        d = collections.OrderedDict((n_lab(g[j][0]), V[j][c]) for j in rows); op = None
                        hd = ' '.join(nz(g[h][c + 1]) for h in range(rows[0]) if c + 1 < len(g[h])) if c + 1 < len(g[i]) else ''
                        if '영업' in hd and all(c + 1 < len(V[j]) and V[j][c + 1] is not None for j in rows):
                            op = collections.OrderedDict((n_lab(g[j][0]), V[j][c + 1]) for j in rows)
                        if len(d) == len(rows): res, also = (res, (d, op)) if res else ((d, op), None)
                if res: break
            if res: break
        if not res and only:  # regions repeated under two headings (L&C Bio: at a point in time / over time): the same region added up
            for u in (1, 1000, 1000000):
                for i, r in enumerate(g):
                    d = collections.OrderedDict()
                    for cc, x in enumerate(r):
                        h = [nz(g[j][cc]) for j in range(i) if cc < len(g[j]) and nz(g[j][cc])]
                        if cc and val(x) is not None and re.search(r'\d', x) and h and '합계' not in h[-1]: d[n_lab(h[-1])] = d.get(n_lab(h[-1]), 0) + val(x) * u
                    if len(d) >= 2 and near(sum(d.values()), T, 2 * u): res = (d, None); break
                if res: break
        for res in (res, also):
            if not res: continue
            d, op = res
            if op is not None and (not OP or abs(sum(op.values()) - OP) > max(abs(OP) * 0.01, 2e6)): op = None
            real = [k for k in d if not ADJW.search(k)]
            if set(real) <= {'국내', '수출', '내수', '해외', '국외'} and set(real) & {'수출', '내수'} or any(re.search('외부고객|내부고객', k) for k in real): continue  # domestic / export is read from the business section; sales to outside and inside customers are not segments (LG U+)
            kind = 'geo' if '지역' in t['c'] or sum(bool(GEOW.match(k)) for k in real) >= max(2, len(real) - 1) else 'seg'
            if kind == 'geo' and any(re.search('^(상품|제품)', k) for k in d): continue  # goods / products, not regions
            if loose and (kind != 'seg' or len(real) < 2 or any(re.search('수익|매출|로열티|보수|이전|인식|상품|제품|용역|광고$', k) for k in real)): continue  # a table kept only for standing next to a region table: segments, not kinds of revenue (goods, services, royalties, timing)
            if only and (kind != 'geo' or sum(bool(GEOW.match(k)) for k in real) < len(real)): continue
            out.append((kind, d, op))
    return out

# note labels -> keys shared with the XBRL segments (so old and new periods land on the same row) and English names
N_KEYS = {'seg': [(r'조정|제거|내부거래|합계$', ['Adjustment']), (r'^화장품', ['Cosmetics', 'Cosmetic']), (r'DailyBeauty|MassCosmetic|데일리뷰티|헤어', ['HairAndBeauty']),
                  (r'^(의약품|제약|전문의약품)', ['MedicalItem']), (r'^(식품|H&B)', ['FoodService']), (r'^패키징', ['Packaging']), (r'^(의류)?패션', ['Fashion']),
                  (r'^육아', ['BabyCare']), (r'^포토', ['PhotoBooth']), (r'^기타', ['Other'])],
          'geo': [(r'조정|제거|내부거래|합계$|^중단영업', ['Adjustment']), (r'^(미주|북미|아메리카).*유럽', ['AmericaEurope']), (r'^온라인', ['OnlineSales']), (r'^(한국|국내|대한민국|본사소재지)', ['CountryOfDomicile']), (r'^(국외|해외|외국|수출)', ['ForeignCountries']), (r'^아시아', ['Asia']),
                  (r'^북미', ['NorthAmerica']), (r'^중국', ['CN']), (r'^(미국|미주)', ['US']), (r'^유럽', ['Europe']), (r'^일본', ['JP']), (r'^러시아', ['RU']), (r'^홍콩', ['HK']),
                  (r'^싱가', ['SG']), (r'^대만', ['TW']), (r'^캐나다', ['Canada']), (r'^프랑스', ['France']), (r'^기타', ['AllOtherGeographicalAreas'])]}
N_EN = {'독일': 'Germany', '동남아시아': 'Southeast Asia', '음반및음원사업': 'Records and music', '음반및음원': 'Records and music', '매니지먼트': 'Management', '매니지먼트사업': 'Management', '임대사업': 'Rental', '영화,드라마등의VFX및VR,AR등특수영상제작': 'VFX and special video production for films and dramas', '방송드라마,영화및예능프로그램등의제작,방영및유통': 'Production and distribution of dramas, films and shows', '베트남': 'Vietnam', '상품': 'Merchandise', '제품': 'Finished goods', '금융': 'Finance', 'AmericaEurope': 'Americas & Europe', 'NotByRegion': 'Other revenue (not split by region)', 'OnlineSales': 'Online (not split by region)', 'Adjustment': 'Consolidation adjustment', 'Cosmetics': 'Cosmetics', 'Cosmetic': 'Cosmetic', 'HairAndBeauty': 'Hair & Beauty', 'MedicalItem': 'Medical Item', 'FoodService': 'Food Service',
        'Packaging': 'Packaging', 'Fashion': 'Fashion', 'BabyCare': 'Baby care', 'PhotoBooth': 'Photo booths', 'Other': 'Other', 'CountryOfDomicile': 'Korea', 'ForeignCountries': 'Foreign Countries',
        'Asia': 'Asia', 'NorthAmerica': 'North America', 'CN': 'China', 'US': 'US', 'Europe': 'Europe', 'JP': 'Japan', 'RU': 'Russia', 'HK': 'Hong Kong', 'SG': 'Singapore', 'TW': 'Taiwan',
        'Canada': 'Canada', 'France': 'France', 'AllOtherGeographicalAreas': 'Other'}
if KPOP:
    N_KEYS['seg'] = [(r'조정|제거|내부거래|합계$', ['Adjustment']), (r'^엔터테인먼트', ['EntertainmentSector', 'Entertainment']), (r'^유통판매', ['DistributionAndSalesSector']), (r'^음악출판', ['MusicPublishingSector']),
                     (r'^음악', ['Music']), (r'^플랫폼', ['Platform']), (r'^테크', ['TechGrowth']), (r'^광고', ['AdvertisingAgent']), (r'^기타', ['Others'])]
    N_EN.update({'Music': 'Music', 'Platform': 'Platform', 'TechGrowth': 'Tech-based future growth'})
if KGAME:
    N_KEYS['seg'] = [(r'조정|제거|내부거래|합계$', ['Adjustment']), (r'온라인|PC', ['Online']), (r'모바일', ['Mobile']), (r'콘솔', ['Console']), (r'^게임', ['Game']), (r'^기타', ['AllOther'])]
    N_EN.update({'Online': 'PC / online', 'Mobile': 'Mobile', 'Console': 'Console', 'Game': 'Games', 'AllOther': 'Other', 'Americas': 'Americas', 'AmericaEurope': 'Americas & Europe'})
def by_span(ts, v3, vc, have):
    """Revenue by region where each region has a three-month and a year-to-date column (NC, Hugel): ({key: KRW} of the quarter, {key: KRW} year to date) or None. Each has to add up to the revenue of the report."""
    for t in ts:
        g = t['g']; h = next((i for i, r in enumerate(g) if '3개월' in r and '누적' in r), None)
        if 'r' not in t['k'] or not h: continue
        for r in g[h + 1:]:
            for u in (1, 1000, 1000000):
                out = []
                for span, T in (('3개월', v3), ('누적', vc)):
                    d = collections.OrderedDict()
                    for cc, x in enumerate(r):
                        if cc and cc < len(g[h]) and g[h][cc] == span and val(x) is not None and '합계' not in g[h - 1][cc]: k = n_key('geo', n_lab(g[h - 1][cc]), have); d[k] = d.get(k, 0) + val(x) * u
                    if len(d) < 2 or T is None or not near(sum(d.values()), T, 2 * u): break
                    out.append(d)
                if len(out) == 2: return out
    return None

def n_key(grp, label, have):
    for g in (grp, 'geo'):  # a company whose segments are its regional units gets the region keys
        for rx, ks in N_KEYS[g]:
            if re.search(rx, label): return next((k for k in ks if f'{grp}:{k}' in have), ks[0])
    return label

def note_groups(ts, T, OP, have):
    """{'seg' | 'geo': ({key: KRW}, {key: op KRW} or None)} from the notes; the table with the most parts wins."""
    res = {}; found = notes(ts, T, OP)
    if not any(kind == 'seg' for kind, _, _ in found):  # the segment table of the business overview, where the note leaves out the elimination column (Cosmax first half 2023)
        found = found + [x for x in notes([{**t, 'k': 's', 's': '연결 ' + t['s']} for t in ts if 'b' in t['k'] and 's' not in t['k'] and '사업의 개요' in t['s']], T, OP) if x[0] == 'seg' and any(ADJW.search(l) for l in x[1])]
    for kind, d, op in found:
        if KPOP and any(l.startswith('부문') for l in d): continue  # HYBE to 2023: segment total and inter-segment sales, not segments
        if KGAME and sum(bool(re.search(r'온라인|모바일|콘솔', l)) for l in d) >= 2: kind = 'seg'  # Pearl Abyss: platforms
        if op and kind == 'geo': kind = 'seg'   # operating segments that happen to be regions (they carry operating profit)
        nd, no = collections.OrderedDict(), (collections.OrderedDict() if op else None)
        for l, v in d.items():
            k = n_key(kind, l, have); nd[k] = nd.get(k, 0) + v
            if op: no[k] = no.get(k, 0) + op[l]
        if kind not in res or (len(nd), bool(no)) > (len(res[kind][0]), bool(res[kind][1])): res[kind] = (nd, no)
    rest = res.get('seg', ({},))[0].get('AllOther')
    if KGAME and 'geo' not in res and rest and abs(rest) < 0.05 * abs(T):  # regions given for game revenue only (Pearl Abyss): the other revenue stands on a line of its own
        for kind, d, _ in notes(ts, T - rest, None):
            if kind != 'geo' or sum(bool(GEOW.match(l)) for l in d) < 3: continue
            nd = collections.OrderedDict()
            for l, v in d.items(): k = n_key('geo', l, have); nd[k] = nd.get(k, 0) + v
            nd['NotByRegion'] = rest; res['geo'] = (nd, None); break
        for leaf in rev_tables(ts, T - rest) if 'geo' not in res else ():  # the same in the business section (Pearl Abyss to 2024)
            if sum(bool(GEOW.match(l[-1])) for l, _ in leaf) < 3 or len(leaf) > 8: continue
            nd = collections.OrderedDict()
            for l, v in leaf: k = n_key('geo', l[-1], have); nd[k] = nd.get(k, 0) + v
            nd['NotByRegion'] = rest; res['geo'] = (nd, None); break
    return res

def nine_months(ts, rev, opex):
    """Internet: {key: KRW} regions and operating expenses since January in the comparison columns of the next year's third-quarter report."""
    out = {f'geo:{k}': v for k, v in note_groups(ts, rev, None, ()).get('geo', ({},))[0].items()}
    m = sga_match(ts, opex) or {}
    for l, v in m.items(): out[f'sga:{s_cat(l)}'] = out.get(f'sga:{s_cat(l)}', 0) + v
    for l, v in m.items(): out[f'sgaf:{s_lab(l)}'] = out.get(f'sgaf:{s_lab(l)}', 0) + v  # the same lines under the names as filed
    return out

LESS = re.compile(r'조정|제거|내부|Adjustment|Eliminat')  # lines that are deductions by nature
def falls(d, share=0.01):
    """Lines of a quarter that are clearly negative: sales cannot be, so the two reports it comes from do not agree."""
    size = abs(sum(d.values())) or 1
    return [k for k, v in d.items() if v < -share * size and not LESS.search(k if isinstance(k, str) else '/'.join(k))]
def settle(c):
    """Year-to-date breakdowns {report: {line: KRW}} of one year without the reports that contradict the annual one: a line cannot be larger after six months than after the full year (Cosmax first half 2019 and Hugel third quarter 2025 give two lines the wrong way round). Nothing is corrected: those quarters stay blank."""
    c = {k: d for k, d in c.items() if d}
    for k in [k for k in '123' if k in c and 'A' in c and set(c[k]) == set(c['A'])]:
        if falls({x: c['A'][x] - c[k][x] for x in c[k]}, 0.02): del c[k]
    return c

GROUPS = [('prod', 'prod'), ('dx', 'dx'), ('ch', 'ch')]
def add(P, rep, cache, have=()):
    """Add sga:* and prod:/dx:/ch: values (KRW) to the periods P. Returns the segment entries for the site."""
    labels, years, ndone, nper = {}, sorted({y for y, _ in rep}), set(), []
    xprod = {p: {k: d.pop(k) for k in list(d) if k.startswith('prod:')} for p, d in P.items()} if KGAME else {}  # XBRL products: only used when the reports give none
    entries, have = have, {e['key'] for e in have}
    def put(p, grp, d, total, tol):
        if p not in P or not d or total is None or abs(sum(d.values()) - total) > tol * abs(total) + 2e6: return
        for k, v in d.items(): P[p][f'{grp}:{k}'] = v
    diff = lambda a, b: None if a is None or b is None else collections.OrderedDict((k, a.get(k, 0) - b.get(k, 0)) for k in list(a) + [k for k in b if k not in a])
    def sga_diff(a, b, fold=True):
        """This report minus the previous one, unless items were moved between lines in between (a line gone or turned negative). Grouped items: a small move goes to "other"; lines as filed: none is tolerated."""
        d = diff(a, b)
        if not d: return d
        size = abs(sum(d.values())) or 1
        moved = [k for k, v in d.items() if k not in ('bad', 'sbc', 'other') and not re.search('대손|주식보상|주식기준보상|환입', k) and (k not in a and abs(v) > 0.002 * size or v < -0.01 * size)]
        if not fold: return collections.OrderedDict((k, v) for k, v in d.items() if k in a and k in b and (v >= 0 or re.search('대손|주식보상|주식기준보상|환입|충당|평가손실', k)))  # lines as filed: the ones named the same in both reports; a line that only one report has, or that comes out negative, stays blank
        if sum(abs(d[k]) for k in moved) > 0.05 * size: return None
        for k in moved: d['other'] = d.get('other', 0) + d.pop(k)  # a small one goes to "other"
        return d
    for y in years:
        T = {k: cache.get(rep[(y, k)]['rcept_no']) for k in '123A' if (y, k) in rep}
        # SG&A detail: the lines as the company files them (sgaf, shown) and grouped into common items (sga, used for the ratios)
        for kind in ('sgaf', 'sga'):
            q, cum = {}, {}
            for k, ts in T.items():
                if not ts or 'sga' not in rep[(y, k)]: continue
                v3, vc = rep[(y, k)]['sga']
                def cats(target):
                    m = sga_match(ts, target)
                    if m is None: return None
                    d = collections.OrderedDict()
                    for l, v in m.items(): c = s_cat(l) if kind == 'sga' else s_lab(l); d[c] = d.get(c, 0) + v
                    return d
                if k == 'A': cum['A'] = cats(v3)
                else:
                    q[k] = cats(v3); cum[k] = q[k] if k == '1' else cats(vc)
            for k, prev in (('2', '1'), ('3', '2')):
                if q.get(k) is None: q[k] = sga_diff(cum.get(k), cum.get(prev), kind == 'sga')
                if cum.get(k) is None and q.get(k) and cum.get(prev):
                    cum[k] = collections.OrderedDict((c, q[k].get(c, 0) + cum[prev].get(c, 0)) for c in list(cum[prev]) + [c for c in q[k] if c not in cum[prev]])
            q['4'] = sga_diff(cum.get('A'), cum.get('3'), kind == 'sga')
            for k in '1234':
                if kind == 'sgaf' and k != '1' and q.get(k) and f'{y}Q{k}' in P and cum.get('A' if k == '4' else k) and cum.get(str(int(k) - 1)):  # both reports' tables add up to SG&A, so each line's difference stands by itself
                    for x, v in q[k].items(): P[f'{y}Q{k}'][f'sgaf:{x}'] = v
                else: put(f'{y}Q{k}', kind, q.get(k), P.get(f'{y}Q{k}', {}).get('sga'), 0.002)
            put(f'{y}FY', kind, cum.get('A'), P.get(f'{y}FY', {}).get('sga'), 0.002)
        # revenue breakdowns: the business section gives the year to date, so a quarter = this report minus the previous one
        G, GQ = {}, {}  # GQ: domestic / export of the three months alone, where the half-year or nine-month report gives the quarter and not the year to date (PharmaResearch 2Q23, Hugel 2Q18)
        for k, ts in T.items():
            if not ts or 'rev' not in rep[(y, k)]: continue
            v3, vc = rep[(y, k)]['rev']
            G[k] = rev_groups(ts, v3 if k in 'A1' else vc)
            if k in '23' and 'dx' not in G[k] and v3 and v3 != vc: GQ[k] = rev_groups(ts, v3).get('dx')
        for grp, _ in GROUPS + [('geo', 'geo')]:
            if KPOP and grp == 'ch': continue  # HYBE's regional table reads like channels but is not
            c = {k: G[k].get(grp) for k in G}
            if KGAME and grp == 'prod' and c.get('1') and c.get('2') and set(c['1']) != set(c['2']) and (y + 1, '1') in rep:  # lines split after the first quarter (NC 2Q17: mobile taken out of other): the first quarter as the next year's report repeats it
                d = game_groups(cache.get(rep[(y + 1, '1')]['rcept_no']) or [], rep[(y, '1')]['rev'][0]).get('prod')
                if d and set(d) == set(c['2']): c['1'] = d
            if KGAME and grp == 'prod' and c.get('A') and c.get('3') and not set(c['3']) <= set(c['A']):  # the annual report lists fewer lines than the nine months: next year's reports repeat the year in their own lines
                nxt = [game_groups(cache.get(rep[(y + 1, k)]['rcept_no']) or [], rep[(y, 'A')]['rev'][0]).get('prod') for k in '123A' if (y + 1, k) in rep]
                c['A'] = next((d for d in nxt if d and set(c['3']) <= set(d)), c['A'])
            own = {k: d for k, d in GQ.items() if d} if grp == 'dx' else {}
            for k, prev in (('2', '1'), ('3', '2')):
                if k in own and c.get(prev): c[k] = collections.OrderedDict((x, c[prev].get(x, 0) + own[k].get(x, 0)) for x in list(c[prev]) + [x for x in own[k] if x not in c[prev]])  # year to date, for the next report's quarter
            c = settle(c)
            for k, prev, p in (('1', None, f'{y}Q1'), ('2', '1', f'{y}Q2'), ('3', '2', f'{y}Q3'), ('A', '3', f'{y}Q4'), ('A', None, f'{y}FY')):
                before = c.get(prev) if prev else None
                if KGAME and before and c.get(k) and ('PC / online',) in c[k] and not PC_TITLES & {x[0] for x in c[k]}:  # titles no longer listed one by one (NC since the 2021 annual report): the earlier months put together the same way
                    before = collections.OrderedDict(before); before[('PC / online',)] = before.get(('PC / online',), 0) + sum(before.pop((x,), 0) for x in PC_TITLES)
                d = c.get(k) if prev is None else own[k] if k in own and p[-2] == 'Q' else diff(c.get(k), before)
                if KGAME and prev and d and before and c.get(k) and not set(before) <= set(c[k]): continue  # the layout changed since the previous report: no comparable quarter
                if grp == 'geo' and any(x.startswith('geo:') for x in P.get(p, ())): continue  # XBRL has it
                if d and prev and falls(d, 0.03): continue  # a clearly negative line: the two reports do not split revenue the same way
                if d:
                    for key in d: labels[f'{grp}:{"/".join(key)}'] = en(key)
                    put(p, grp, {'/'.join(key): v for key, v in d.items()}, P.get(p, {}).get('rev'), 0.015)
        # segments (revenue + operating profit) and regions from the notes, for the periods XBRL does not cover
        N, Q = {}, {}  # Q: a quarter the report gives by itself
        for k, ts in T.items():
            if not ts or 'rev' not in rep[(y, k)]: continue
            (v3, vc), (o3, oc) = rep[(y, k)]['rev'], rep[(y, k)].get('op', (None, None))
            N[k] = note_groups(ts, v3 if k in 'A1' else vc, o3 if k in 'A1' else oc, have)
            if k in '23' and by_span(ts, v3, vc, have): Q[k], cum = by_span(ts, v3, vc, have); N[k]['geo'] = (cum, None)
        for grp in ('seg', 'geo'):
            for k, prev, p in (('1', None, f'{y}Q1'), ('2', '1', f'{y}Q2'), ('3', '2', f'{y}Q3'), ('A', '3', f'{y}Q4'), ('A', None, f'{y}FY')):
                cur, pv = N.get(k, {}).get(grp), N.get(prev, {}).get(grp) if prev else None
                if not cur or (prev and not pv and not (grp == 'geo' and k in Q and p[-1] == k)) or p not in P or any(x.startswith(grp + ':') for x in P[p]): continue
                if KPOP and prev and set(cur[0]) != set(pv[0]): continue  # segments regrouped since the previous report: no comparable quarter
                if prev and pv and os.environ.get('INDUSTRY', '').strip() != 'telco' and ('Adjustment' in cur[0]) != ('Adjustment' in pv[0]): continue  # one report before internal sales with an elimination line, the other after: no quarter can be read (Cosmax 2Q23, 4Q22)
                now = cur[0]
                if grp == 'geo' and prev and pv and 'ForeignCountries' in pv[0] and 'ForeignCountries' not in now and 'CountryOfDomicile' in now:  # abroad in one line until the previous report (Devsisters)
                    now = collections.OrderedDict([('CountryOfDomicile', now['CountryOfDomicile']), ('ForeignCountries', sum(v for x, v in now.items() if x != 'CountryOfDomicile'))])
                d = Q[k] if grp == 'geo' and k in Q and p[-2] == 'Q' and p[-1] == k else now if not prev else diff(now, pv[0]); rev = P[p].get('rev')
                if rev is None or abs(sum(d.values()) - rev) > 0.015 * abs(rev) + 2e6: continue
                if os.environ.get('INDUSTRY', '').strip() != 'telco' and prev and any(v < -0.01 * abs(rev) for key, v in d.items() if key != 'Adjustment'): continue  # a line smaller after nine months than after six: the company moved revenue between lines, no quarter can be read (telecoms: fetch_dart mends or drops these)
                for key, v in d.items(): P[p][f'{grp}:{key}'] = v
                nper.append((p, grp))
                o = cur[1] if not prev else diff(cur[1], pv[1]) if pv else None; op = P[p].get('op')
                if o and op is not None and abs(sum(o.values()) - op) <= 0.02 * abs(op) + 2e6:
                    for key, v in o.items(): P[p][f'{grp}:{key}:op'] = v
    # a line seen in fewer than 4 periods is a one-off layout: drop that breakdown for those periods so the rows stay comparable
    # (K-Pop: a line in both of the newest two quarters is a new layout, not a one-off; JYP shows merchandise on its own since 2026)
    newest = sorted(p for p in P if 'Q' in p)[-2:]; recent = str(int(max(P)[:4]) - 5)  # the last five years are shown line by line as filed, so nothing is dropped there (Hugel 2026 and Classys 2025 changed their product lines for three quarters)
    for grp, _ in GROUPS:
        n = collections.Counter(k for d in P.values() for k in d if k.startswith(grp + ':'))
        kept = {k for k in n if (KPOP or KGAME) and all(k in P[p] for p in newest)}
        for p, d in P.items():
            if p < recent and any(n[k] < 4 and k not in kept for k in d if k.startswith(grp + ':')):
                for k in [k for k in d if k.startswith(grp + ':')]: del d[k]
    if KGAME:
        if any(k.startswith('prod:') for d in P.values() for k in d): entries[:] = [e for e in entries if e['group'] != 'prod']
        else:
            for p, d in xprod.items(): P[p].update(d)
        # segments and products can both be the platforms (mobile, PC, console): keep the one with the longer history
        plat = lambda g: [p for p, d in P.items() if f'{g}:Mobile' in d]
        less = min(('seg', 'prod'), key=lambda g: len(plat(g)))
        for p in plat(less) if set(plat('seg')) & set(plat('prod')) else ():
            for k in [k for k in P[p] if k.startswith(less + ':')]: del P[p][k]
    for grp in ('seg', 'geo'):  # same for the note tables (XBRL periods are left alone)
        base = lambda k: k[:-3] if k.endswith(':op') else k
        n = collections.Counter(k for d in P.values() for k in d if k.startswith(grp + ':') and not k.endswith(':op'))
        for p, g in nper:
            if g != grp: continue
            ks = [k for k in P[p] if k.startswith(grp + ':')]
            if p < recent and any(n[base(k)] < 3 and not all(base(k) in P[q] for q in newest) for k in ks):
                for k in ks: del P[p][k]
            else: ndone.update(base(k) for k in ks)
    if KGAME: entries[:] = [e for e in entries if any(e['key'] in d for d in P.values())]
    ndone |= {k for d in P.values() for k in d if k.startswith('geo:') and not k.endswith(':op')}
    used = {k for d in P.values() for k in d if k.split(':')[0] in ('sga', 'prod', 'dx', 'ch')}
    size = lambda k: -max(abs(d.get(k, 0)) for d in P.values())
    out = []
    for grp in ('prod', 'dx', 'ch'):
        ks = sorted((k for k in used if k.startswith(grp + ':')), key=lambda k: (bool(re.search(r'기타$|연결조정', k)), size(k)))
        out += [{'key': k, 'label': labels.get(k, k.split(':', 1)[1]), 'group': grp} for k in ks]
    lines = collections.Counter(); recent = sorted(p for p in P if 'Q' in p)[-1:]
    for p in sorted(P):
        for k in P[p]:
            if k.startswith('sgaf:'): lines[k] = max(lines[k], abs(P[p][k])) if p not in recent else lines[k]; lines[k] += 0
    order = [k for p in recent + sorted(P, reverse=True) for k in P[p] if k.startswith('sgaf:')]  # in the order of the newest report, older lines after them
    out += [{'key': k, 'label': s_en(k.split(':', 1)[1]), 'group': 'sga'} for k in dict.fromkeys(order)]
    last = lambda k: (k.endswith(':Adjustment'), bool(re.search(r'Other', k)))
    out += [{'key': k, 'label': N_EN.get(k.split(':', 1)[1], k.split(':', 1)[1]), 'group': k.split(':')[0]} for k in sorted(ndone - have, key=lambda k: (k.split(':')[0] != 'seg', last(k)))]
    return out
