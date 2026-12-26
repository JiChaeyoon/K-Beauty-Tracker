"""One-off check: the full report documents of the quarters whose revenue breakdowns are blank. Prints which tables add up to revenue. Never fails the run."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import json,gzip,re,sys,collections
GEO=re.compile('한국|국내|대한민국|내수|수출|해외|국외|외국|아시아|중국|미국|북미|미주|유럽|일본|아메리카|동남아|대만|기타국가|기타지역|본사소재지')
TOT=re.compile('합계|소계|총계|^계$|누계|비율|비중|%')
def val(x):
    x=x.replace(',','').replace(' ','').strip()
    if x in('-','–','—'): return 0.0
    if not re.fullmatch(r'\(?-?[\d.]+\)?',x) or not re.search(r'\d',x): return None
    try: v=float(x.strip('()').lstrip('-'))
    except: return None
    return -v if x[0] in '(-' else v
nz=lambda s: re.sub(r'\s','',s)
def parts(t,Ts):
    g=t['g']; out=[]
    W=max(len(r) for r in g)
    for u in (1,1e3,1e6):
        V=[[val(x) for x in r] for r in g]
        # columns
        for j in range(1,W):
            rows=[i for i,r in enumerate(V) if j<len(r) and r[j] is not None and not any(TOT.search(nz(x)) for x in g[i][:j] if val(x) is None)]
            # label = text cells of the row
            rows=[i for i in rows if any(val(x) is None and nz(x) for x in g[i][:j])]
            if len(rows)>=2:
                s=sum(V[i][j] for i in rows)*u
                for T in Ts:
                    if abs(s-T)<=max(abs(T)*0.002,2e6) and sum(1 for i in rows if V[i][j]) >=2:
                        out.append(('col',[ '/'.join(dict.fromkeys(nz(x)[:10] for x in g[i][:j] if val(x) is None and nz(x))) for i in rows]))
        for i,r in enumerate(V):
            cols=[j for j in range(1,len(r)) if r[j] is not None]
            heads={j:[nz(g[h][j]) for h in range(i) if j<len(g[h]) and val(g[h][j]) is None and nz(g[h][j])] for j in cols}
            for span in (None,'3개월','누적'):
                cc=[j for j in cols if heads[j] and not any(TOT.search(x) for x in heads[j]) and (span is None or heads[j][-1]==span)]
                if len(cc)>=2:
                    s=sum(r[j] for j in cc)*u
                    for T in Ts:
                        if abs(s-T)<=max(abs(T)*0.002,2e6) and sum(1 for j in cc if r[j])>=2:
                            out.append(('row',['/'.join(dict.fromkeys(x[:10] for x in heads[j][-2:])) for j in cc]))
    return out

kindof=lambda labs: 'geo' if sum(bool(GEO.search(l)) for l in labs)>=max(2,len(labs)-2) else 'seg'
TARGETS = [["NC", "2021Q4", "20220322000959", 757.16, 2308.81, ["geo"]], ["NC", "2022Q1", "20220516001265", 790.33, 790.33, ["geo"]], ["NC", "2022Q2", "20220816002048", 629.28, 1419.61, ["geo"]], ["NC", "2022Q3", "20221114002222", 604.23, 2023.84, ["geo"]], ["NC", "2022Q4", "20230321001334", 547.95, 2571.79, ["geo"]], ["NC", "2023Q1", "20230515002067", 478.77, 478.77, ["geo"]], ["NC", "2023Q2", "20230814003003", 440.25, 919.02, ["geo"]], ["NC", "2023Q3", "20231114002915", 423.11, 1342.13, ["geo"]], ["NC", "2024Q1", "20240516001966", 397.91, 397.91, ["geo"]], ["NC", "2024Q4", "20250328002285", 409.41, 1578.13, ["geo"]], ["NC", "2025Q1", "20250515002885", 360.28, 360.28, ["geo"]], ["NC", "2025Q4", "20260318001448", 404.22, 1506.93, ["geo"]], ["NC", "2026Q1", "20260515002636", 557.38, 557.38, ["geo"]], ["Shift Up", "2024Q3", "20241113000775", 58.02, 58.02, ["seg"]], ["Naver", "2021Q4", "20220304000687", 1927.73, 6817.61, ["seg"]], ["Naver", "2022Q1", "20220513001543", 1845.22, 1845.22, ["geo", "seg"]], ["Naver", "2022Q2", "20220816002164", 2045.78, 3891.0, ["geo", "seg"]], ["Naver", "2022Q3", "20221114002234", 2057.33, 5948.33, ["geo", "seg"]], ["Naver", "2022Q4", "20230314001049", 2271.74, 8220.07, ["geo", "seg"]], ["SM Entertainment", "2021Q4", "20220331003351", 206.53, 701.56, ["geo", "seg"]], ["SM Entertainment", "2022Q1", "20220516001193", 169.44, 169.44, ["geo"]], ["SM Entertainment", "2022Q2", "20220816001106", 184.44, 353.88, ["geo"]], ["SM Entertainment", "2022Q3", "20221114000507", 238.11, 591.99, ["geo"]], ["SM Entertainment", "2022Q4", "20230331004445", 258.78, 850.77, ["geo"]], ["SM Entertainment", "2023Q1", "20230515002902", 203.91, 203.91, ["geo"]], ["SM Entertainment", "2023Q2", "20230811002201", 239.79, 443.7, ["geo"]], ["SM Entertainment", "2023Q3", "20231113000716", 266.31, 710.01, ["geo"]], ["SM Entertainment", "2023Q4", "20240322000886", 251.06, 961.07, ["geo"]], ["Amorepacific", "2022Q2", "20220816001187", 945.72, 2110.75, ["geo"]], ["Amorepacific", "2022Q3", "20221114001205", 936.41, 3047.16, ["geo"]], ["Amorepacific", "2022Q4", "20230309000802", 1087.77, 4134.93, ["geo"]], ["Cosmax", "2023Q1", "20230515001659", 403.26, 403.26, ["seg"]], ["Cosmax", "2023Q4", "20240320001628", 436.7, 1777.5, ["geo"]], ["Kolmar Korea", "2021Q4", "20220317001031", 402.29, 1586.33, ["geo"]], ["Kolmar Korea", "2022Q1", "20220516001954", 410.44, 410.44, ["geo"]], ["Kolmar Korea", "2022Q2", "20220816002498", 502.7, 913.14, ["geo"]], ["Kolmar Korea", "2022Q3", "20221114002701", 473.52, 1386.66, ["geo"]], ["Kolmar Korea", "2022Q4", "20230322001251", 479.07, 1865.73, ["geo"]], ["Kolmar Korea", "2023Q1", "20230512001394", 487.66, 487.66, ["geo"]], ["Kolmar Korea", "2023Q2", "20230814003077", 599.74, 1087.4, ["geo"]], ["Kolmar Korea", "2023Q4", "20240321001772", 551.89, 2155.67, ["geo"]], ["L&C Bio", "2022Q4", "20230321001236", 15.64, 52.57, ["geo"]], ["L&C Bio", "2023Q4", "20240320001633", 17.02, 68.87, ["geo"]], ["L&C Bio", "2024Q4", "20250321001430", 19.09, 72.1, ["geo"]]]
def main():
    import dart_docs as docs
    KEY=os.environ.get('DART_API_KEY','').strip(); API='https://opendart.fss.or.kr/api/'
    for name,per,no,rev,ytd,kinds in TARGETS:
        try:
            ts=docs.tables(docs.download(no,API,KEY))
            Ts=[rev*1e9]+([ytd*1e9] if per[-1]!='1' else [])
            got={'geo':[],'seg':[]}; words=[]; shown=0
            for t in ts:
                if len(t['g'])<2 or len(t['g'])>90: continue
                hit=[labs for how,labs in parts(t,Ts) if kindof(labs) in kinds and not re.search('공정가치|장부금액|법인세|[0-9]{4}[.][0-9]{2}|기말|기초|현금흐름',','.join(labs))]
                if hit and shown<4:
                    shown+=1
                    print('PROBE2',json.dumps([name,per,kindof(hit[0]),t['s'][:30],t['c'][-120:],[x['k'] for x in docs.pick([t])],[[c[:16] for c in r[:12]] for r in t['g'][:26]]],ensure_ascii=False),flush=True)
                flat=[nz(c) for r in t['g'] for c in r]
                gw={m.group(0) for c in flat if val(c) is None for m in [GEO.search(c)] if m}
                if len(gw)>=3 and re.search('매출|수익',''.join(flat)+t['s']) and sum(val(c) is not None for c in flat)>=3: words.append([t['s'][:18],','.join(sorted(gw))[:60]])
            print('PROBE',json.dumps([name,per,kinds,len(ts),{k:got[k][:3] for k in kinds},words[:3] if 'geo' in kinds else []],ensure_ascii=False),flush=True)
        except Exception as e: print('PROBE',json.dumps([name,per,'ERROR',repr(e)[:80]]),flush=True)
try: main()
except Exception as e: print('PROBE failed',repr(e)[:200])
