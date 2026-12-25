import sys, time
sys.path.insert(0, 'scripts')
import fetch_trends as F
T = {'a': [('Coupang', '/m/0wxzbrq', '쿠팡 + coupang'), ('Naver Shopping', '/g/11jfr_gh14', '네이버쇼핑 + 네이버 쇼핑'), ('Interpark', '/m/0x1g_3y', '인터파크 + interpark'), ('Auction', '/g/11jg1qbmwx', '옥션')],
     'b': [('Gmarket', '/m/08rvrc', '지마켓 + G마켓 + gmarket'), ('11st', '/m/0bk49zc', '11번가 + 11st'), ('TMON', '/m/0v4gytf', '티몬 + tmon'), ('WeMakePrice', '/m/0x23vtd', '위메프')],
     'c': [('AliExpress', '/g/12qbh1s54', '알리익스프레스 + 알리 + aliexpress'), ('Temu', '/g/11v42qw6xn', '테무 + temu'), ('Daum', '/g/11b6hhqwv0', '다음 + daum'), ('KakaoTalk', '/m/0h3nw66', '카카오톡 + 카톡 + kakaotalk'), ('Naver', '/m/0dd0pv', '네이버 + naver')],
     'd': [('ChatGPT', '/g/11khcfz0y2', '챗GPT + 챗지피티 + 챗gpt + chatgpt'), ('Gemini', '/g/11ts49p01g', '제미나이 + gemini'), ('Claude', '/g/11kq5ghr35', '클로드 + claude')]}[sys.argv[1]]
tr = F.Trends()
for n, mid, term in T:
    try:
        d, v = tr.series([mid, term], 'KR', '2015-01-01 2026-11-30')
        for k, a in zip(('topic', 'term'), v):
            y = {}
            for x, z in zip(d, a): y.setdefault(str(x)[:4], []).append(z)
            print('%-15s %-5s' % (n, k), ' '.join('%s:%5.1f' % (q[2:], sum(l) / len(l)) for q, l in sorted(y.items())), '| zero months', sum(z == 0 for z in a), flush=True)
    except Exception as e: print(n, e, flush=True)
    time.sleep(2)
