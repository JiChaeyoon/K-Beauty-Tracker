import os, sys, time
sys.path.insert(0, 'scripts')
import fetch_trends as F
T = {'a': {'Naver Shopping': ['네이버쇼핑', '네이버 쇼핑'], 'Naver Plus Store': ['네이버플러스 스토어', '네이버플러스스토어', '네이버 플러스 스토어'], '11st': ['11번가', '11street'], 'TMON': ['티몬', 'Ticket Monster'],
           'WeMakePrice': ['위메프', 'wemakeprice'], 'Auction': ['옥션', 'Auction Co.', 'auction.co.kr'], 'Interpark': ['인터파크']},
     'b': {'Lotte ON': ['롯데온', 'LotteON'], 'Kurly': ['마켓컬리', '컬리', 'Market Kurly'], 'SSG.COM': ['SSG닷컴', 'SSG', '쓱닷컴'], 'Oasis Market': ['오아시스마켓', '오아시스 마켓'], 'Musinsa': ['무신사'], 'Hello Nature': ['헬로네이처'], 'G Market': ['지마켓', 'G마켓']},
     'c': {'ChatGPT': ['챗GPT', '챗지피티'], 'Gemini': ['제미나이', 'Google Gemini', '구글 제미나이'], 'Claude': ['클로드', 'Claude AI', '클로드 AI'], 'CLOVA X': ['클로바X', '클로바 X', 'HyperCLOVA X'],
           'AI탭': ['네이버 AI탭', '네이버 AI', '네이버 ai 탭'], 'Kanana': ['카나나', '카카오 카나나'], 'ChatGPT for Kakao': ['챗GPT 포 카카오', '카카오톡 챗GPT']}}[sys.argv[1]]
tr = F.Trends()
for t, qs in T.items():
    seen = {}
    for q in [t] + qs:
        try:
            for x in tr.get('/trends/api/autocomplete/' + F.urllib.parse.quote(q), {'hl': 'en-US', 'tz': '0'}).get('default', {}).get('topics', []): seen.setdefault(x['mid'], x)
        except Exception as e: print('lookup', q, e, flush=True)
        time.sleep(1.2)
    keys = [(m, '%s (%s)' % (x.get('title'), x.get('type'))) for m, x in seen.items()][:8] + [(q, 'TERM') for q in ([t] + qs)[:4]]
    keys = keys[:12]; print('##', t, flush=True)
    ref = '지마켓' if sys.argv[1] != 'c' else 'claude'
    for i in range(0, len(keys), 4):
        part = keys[i:i + 4]
        try:
            d, v = tr.series([ref] + [k for k, _ in part], 'KR', '2021-01-01 2026-12-24')
            m = lambda a: round(sum(a) / max(1, len(a)), 1)
            for (k, n), a in zip([(ref, 'REF')] + part, v): print('  %-14s %-46s mean %s  last12 %s  max %s' % (k, n, m(a), m(a[-12:]), max(a)), flush=True)
        except Exception as e: print('  series', [k for k, _ in part], e, flush=True)
        time.sleep(2)
