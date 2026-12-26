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
TARGETS = [["Krafton", "2021Q4", "20220314000894", 444.04, 1425.33, ["geo"]], ["NC", "2021Q4", "20220322000959", 757.16, 2308.81, ["geo"]], ["NC", "2022Q1", "20220516001265", 790.33, 790.33, ["geo"]], ["NC", "2022Q2", "20220816002048", 629.28, 1419.61, ["geo"]], ["NC", "2022Q3", "20221114002222", 604.23, 2023.84, ["geo"]], ["NC", "2022Q4", "20230321001334", 547.95, 2571.79, ["geo"]], ["NC", "2023Q1", "20230515002067", 478.77, 478.77, ["geo"]], ["NC", "2023Q2", "20230814003003", 440.25, 919.02, ["geo"]], ["NC", "2023Q3", "20231114002915", 423.11, 1342.13, ["geo"]], ["NC", "2024Q1", "20240516001966", 397.91, 397.91, ["geo"]], ["NC", "2024Q4", "20250328002285", 409.41, 1578.13, ["geo"]], ["NC", "2025Q1", "20250515002885", 360.28, 360.28, ["geo"]], ["NC", "2025Q4", "20260318001448", 404.22, 1506.93, ["geo"]], ["NC", "2026Q1", "20260515002636", 557.38, 557.38, ["geo"]], ["Pearl Abyss", "2021Q4", "20220322001101", 117.97, 403.78, ["geo"]], ["Pearl Abyss", "2022Q4", "20230322001273", 102.95, 385.68, ["geo"]], ["Shift Up", "2024Q3", "20241113000775", 58.02, 58.02, ["geo", "seg"]], ["Neowiz", "2024Q4", "20250319000997", 89.6, 366.8, ["geo"]], ["Neowiz", "2025Q1", "20250515001591", 89.03, 89.03, ["geo"]], ["Neowiz", "2025Q2", "20250814003984", 110.01, 199.04, ["geo"]], ["Neowiz", "2025Q3", "20251114000944", 127.42, 326.46, ["geo"]], ["Neowiz", "2025Q4", "20260319001284", 106.27, 432.73, ["geo"]], ["Neowiz", "2026Q1", "20260515002026", 101.42, 101.42, ["geo"]], ["Neowiz", "2026Q2", "20260814003548", 102.07, 203.49, ["geo"]], ["Neowiz", "2026Q3", "20261113001163", 110.51, 314.0, ["geo"]], ["Naver", "2021Q4", "20220304000687", 1927.73, 6817.61, ["geo", "seg"]], ["Naver", "2022Q1", "20220513001543", 1845.22, 1845.22, ["geo", "seg"]], ["Naver", "2022Q2", "20220816002164", 2045.78, 3891.0, ["geo", "seg"]], ["Naver", "2022Q3", "20221114002234", 2057.33, 5948.33, ["geo", "seg"]], ["Naver", "2022Q4", "20230314001049", 2271.74, 8220.07, ["geo", "seg"]], ["Kakao", "2021Q4", "20240320000386", 1559.57, 5910.51, ["geo"]], ["Kakao", "2023Q1", "20230629000567", 1623.77, 1623.77, ["geo"]], ["Kakao", "2023Q2", "20230921000228", 1923.25, 3547.02, ["geo"]], ["Kakao", "2023Q3", "20231226000387", 2011.47, 5558.49, ["geo"]], ["SM Entertainment", "2021Q4", "20220331003351", 206.53, 701.56, ["geo", "seg"]], ["SM Entertainment", "2022Q1", "20220516001193", 169.44, 169.44, ["geo"]], ["SM Entertainment", "2022Q2", "20220816001106", 184.44, 353.88, ["geo"]], ["SM Entertainment", "2022Q3", "20221114000507", 238.11, 591.99, ["geo"]], ["SM Entertainment", "2022Q4", "20230331004445", 258.78, 850.77, ["geo"]], ["SM Entertainment", "2023Q1", "20230515002902", 203.91, 203.91, ["geo"]], ["SM Entertainment", "2023Q2", "20230811002201", 239.79, 443.7, ["geo"]], ["SM Entertainment", "2023Q3", "20231113000716", 266.31, 710.01, ["geo"]], ["SM Entertainment", "2023Q4", "20240322000886", 251.06, 961.07, ["geo"]], ["SKT", "2021Q4", "20220812000185", 4295.31, 18861.54, ["geo", "seg"]], ["LG U+", "2021Q4", "20220303000725", 3611.44, 13851.13, ["geo"]], ["LG U+", "2022Q1", "20220516001899", 3409.98, 3409.98, ["geo"]], ["LG U+", "2022Q2", "20220816001761", 3384.26, 6794.24, ["geo"]], ["LG U+", "2022Q3", "20221114001701", 3501.14, 10295.38, ["geo"]], ["LG U+", "2022Q4", "20230302000615", 3610.61, 13905.99, ["geo"]], ["LG U+", "2023Q1", "20230515002209", 3541.34, 3541.34, ["geo"]], ["LG U+", "2023Q2", "20230814002078", 3429.33, 6970.67, ["geo"]], ["LG U+", "2023Q3", "20231114002465", 3581.08, 10551.75, ["geo"]], ["LG U+", "2023Q4", "20240313001130", 3820.88, 14372.63, ["geo"]], ["LG U+", "2024Q1", "20240516000563", 3576.97, 3576.97, ["geo"]], ["LG U+", "2024Q2", "20240814004590", 3493.7, 7070.67, ["geo"]], ["LG U+", "2024Q3", "20241114001842", 3801.33, 10872.0, ["geo"]], ["LG U+", "2024Q4", "20250317000701", 3753.2, 14625.2, ["geo"]], ["LG U+", "2025Q1", "20250515001154", 3748.09, 3748.09, ["geo"]], ["LG U+", "2025Q2", "20250814001643", 3844.39, 7592.48, ["geo"]], ["LG U+", "2025Q3", "20251114002117", 4010.84, 11603.32, ["geo"]], ["LG U+", "2025Q4", "20260313000442", 3848.43, 15451.75, ["geo"]], ["LG U+", "2026Q1", "20260515000666", 3803.75, 3803.75, ["geo"]], ["LG U+", "2026Q2", "20260814001092", 3694.91, 7498.66, ["geo"]], ["LG U+", "2026Q3", "20261116000347", 3981.3, 11479.96, ["geo"]], ["Amorepacific", "2022Q2", "20220816001187", 945.72, 2110.75, ["geo"]], ["Amorepacific", "2022Q3", "20221114001205", 936.41, 3047.16, ["geo"]], ["Amorepacific", "2022Q4", "20230309000802", 1087.77, 4134.93, ["geo"]], ["d'Alba Global", "2024Q3", "20241125000168", 73.67, 73.67, ["geo", "seg"]], ["Cosmax", "2023Q1", "20230515001659", 403.26, 403.26, ["seg"]], ["Cosmax", "2023Q4", "20240320001628", 436.7, 1777.5, ["geo"]], ["Kolmar Korea", "2021Q4", "20220317001031", 402.29, 1586.33, ["geo"]], ["Kolmar Korea", "2022Q1", "20220516001954", 410.44, 410.44, ["geo"]], ["Kolmar Korea", "2022Q2", "20220816002498", 502.7, 913.14, ["geo"]], ["Kolmar Korea", "2022Q3", "20221114002701", 473.52, 1386.66, ["geo"]], ["Kolmar Korea", "2022Q4", "20230322001251", 479.07, 1865.73, ["geo"]], ["Kolmar Korea", "2023Q1", "20230512001394", 487.66, 487.66, ["geo"]], ["Kolmar Korea", "2023Q2", "20230814003077", 599.74, 1087.4, ["geo"]], ["Kolmar Korea", "2023Q4", "20240321001772", 551.89, 2155.67, ["geo"]], ["Hugel", "2022Q3", "20221114002416", 70.68, 202.98, ["geo", "seg"]], ["Hugel", "2022Q4", "20230322000933", 85.49, 288.47, ["seg"]], ["L&C Bio", "2021Q4", "20220321001114", 13.47, 45.67, ["geo", "seg"]], ["L&C Bio", "2022Q1", "20220513001052", 11.0, 11.0, ["geo", "seg"]], ["L&C Bio", "2022Q2", "20220812000685", 13.14, 24.14, ["geo", "seg"]], ["L&C Bio", "2022Q3", "20221114001430", 12.79, 36.93, ["geo", "seg"]], ["L&C Bio", "2022Q4", "20230321001236", 15.64, 52.57, ["geo", "seg"]], ["L&C Bio", "2023Q1", "20230515001193", 14.8, 14.8, ["geo", "seg"]], ["L&C Bio", "2023Q2", "20230814001523", 16.49, 31.29, ["geo", "seg"]], ["L&C Bio", "2023Q3", "20231114000277", 20.56, 51.85, ["geo", "seg"]], ["L&C Bio", "2023Q4", "20240320001633", 17.02, 68.87, ["geo", "seg"]], ["L&C Bio", "2024Q1", "20240516000903", 16.56, 16.56, ["geo", "seg"]], ["L&C Bio", "2024Q2", "20240814004035", 17.9, 34.46, ["geo", "seg"]], ["L&C Bio", "2024Q3", "20241114002539", 18.55, 53.01, ["geo", "seg"]], ["L&C Bio", "2024Q4", "20250321001430", 19.09, 72.1, ["geo", "seg"]], ["L&C Bio", "2025Q1", "20250515001978", 17.76, 17.76, ["geo", "seg"]], ["L&C Bio", "2025Q2", "20250814003932", 20.58, 38.34, ["geo", "seg"]], ["L&C Bio", "2025Q3", "20251114002166", 22.56, 60.9, ["geo", "seg"]], ["L&C Bio", "2025Q4", "20260324000006", 24.67, 85.57, ["seg"]], ["L&C Bio", "2026Q1", "20260515002537", 30.29, 30.29, ["geo", "seg"]], ["L&C Bio", "2026Q2", "20260814004115", 38.79, 69.08, ["geo", "seg"]], ["L&C Bio", "2026Q3", "20261113000736", 38.45, 107.53, ["geo", "seg"]]]
def main():
    import dart_docs as docs
    KEY=os.environ.get('DART_API_KEY','').strip(); API='https://opendart.fss.or.kr/api/'
    for name,per,no,rev,ytd,kinds in TARGETS:
        try:
            ts=docs.tables(docs.download(no,API,KEY))
            Ts=[rev*1e9]+([ytd*1e9] if per[-1]!='1' else [])
            got={'geo':[],'seg':[]}; words=[]
            for t in ts:
                if len(t['g'])<2 or len(t['g'])>90: continue
                for how,labs in parts(t,Ts):
                    x=[t['s'][:18],','.join(labs)[:110]]
                    if x not in got[kindof(labs)]: got[kindof(labs)].append(x)
                flat=[nz(c) for r in t['g'] for c in r]
                gw={m.group(0) for c in flat if val(c) is None for m in [GEO.search(c)] if m}
                if len(gw)>=3 and re.search('매출|수익',''.join(flat)+t['s']) and sum(val(c) is not None for c in flat)>=3: words.append([t['s'][:18],','.join(sorted(gw))[:60]])
            print('PROBE',json.dumps([name,per,kinds,len(ts),{k:got[k][:3] for k in kinds},words[:3] if 'geo' in kinds else []],ensure_ascii=False),flush=True)
        except Exception as e: print('PROBE',json.dumps([name,per,'ERROR',repr(e)[:80]]),flush=True)
try: main()
except Exception as e: print('PROBE failed',repr(e)[:200])
