"""Download Google Trends for the site and save them in data/trends.json.

Runs when the Update button on the site (or "Run workflow" on the Actions tab) starts
.github/workflows/trends.yml.
Python 3.9+, standard library only. It asks the same JSON endpoints the trends.google.com page
uses (unofficial: Google may refuse with HTTP 429, more often from cloud servers).

Each request is one comparison of at most 5 search terms, so the 9 brands go in two requests that
both include Medicube; the page joins them through Medicube. The page works out every chart, so this
file only stores what Google returned ("raw panels").

Google picks the interval from the length of the period asked for: up to about 9 months comes back
daily, up to a little over 5 years weekly, anything longer monthly. Each interval is one request over the longest
period that still gives it; nothing is stitched together.

Weekly and monthly panels that already hold the last finished week or month are left as they are, so
most runs only ask for the daily ones (--all asks for everything).

A request that fails keeps the panel from the previous run, so a partly blocked run still
updates what it could. Once every request of a region and time range has worked, panels that came
from the first CSV downloads for that region and range are dropped (the new download replaces them).

    python scripts/fetch_trends.py              # all regions
    python scripts/fetch_trends.py --geos US,JP # some regions ("" or WW = Worldwide)
    python scripts/fetch_trends.py --all        # also weekly / monthly panels that have nothing new
    python scripts/fetch_trends.py --dry-run    # list the requests only
"""
import argparse
import http.cookiejar
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# INDUSTRY picks what to track: "" = K-Beauty (data/trends.json), "kpop" = K-Pop (data/kpop/trends.json), "kgame" = K-Game (data/kgame/trends.json), "kmed" = K-Medical Aesthetics (data/kmed/trends.json), "telco" = Telco, "net" = Internet
SPELLINGS = {}  # search term -> what to ask Google for instead
INDUSTRY = os.environ.get("INDUSTRY", "").strip().replace("beauty", "")
if INDUSTRY not in ("", "kpop", "kgame", "kmed", "telco", "net"):
    sys.exit("Unknown INDUSTRY %r" % INDUSTRY)
OUT = os.path.join(ROOT, "data", INDUSTRY, "trends.json")

# ---------------------------------------------------------------- what to track
# region code for Google ("" = Worldwide) -> name shown on the page
GEOS = {"": "Worldwide", "US": "US", "GB": "UK", "DE": "Germany", "FR": "France", "JP": "Japan", "KR": "Korea"}
# requests: (id, search terms, regions to skip). At most 5 terms per request.
REQUESTS = [
    ("brands1", ["Medicube", "COSRX", "Laneige", "Anua", "Beauty of Joseon"], []),
    ("brands2", ["Medicube", "Dr.Melaxin", "AESTURA", "d'Alba", "Biodance"], []),
    ("kbeauty", ["K-beauty"], ["KR"]),
    ("kculture", ["Korean drama", "K-pop", "Korean cuisine"], ["KR"]),
]
# Search terms are looked up as Google topics (e.g. "Medicube" -> the brand), which count every
# spelling and language. A term with no matching topic is fetched as a plain search term. To force
# a topic, put its id here (the "mid", e.g. "/g/11xyz" from the trends.google.com address bar);
# None keeps the plain search term.
TOPIC_IDS = {
    # brands: as chosen on trends.google.com (2026-12-15)
    "Medicube": "/g/11ql5hxwx3", "COSRX": "/g/11ddyshmdw", "Laneige": "/m/0y69q7l", "Anua": "/g/11x_37chh3",
    "Beauty of Joseon": "/g/11rqgp6dlj", "Dr.Melaxin": "/g/11rqfrm2rc", "AESTURA": "/g/11yn12_sjn", "d'Alba": "/g/11x_bjh9vw",
    # K-culture
    "Korean drama": "/m/0740gt", "K-pop": "/m/02yh8l", "Korean cuisine": "/m/048vr",
    "K-beauty": "/g/11c55341bp",
}
# extra spellings to search for a term's topic (Google's suggestions depend on the exact text typed)
TOPIC_QUERIES = {"d'Alba": ["dalba", "d alba", "Dalba", "D'ALBA", "d'Alba cosmetics", "d'Alba Piedmont", "달바"],
                 "K-beauty": ["kbeauty", "k beauty", "Korean beauty"],
                 "Biodance": ["biodance skincare", "biodance mask", "Biodance cosmetics", "바이오던스"]}
TOPIC_TYPE = None  # when set, only a topic whose type matches is accepted
if INDUSTRY == "kpop":
    # groups of the four listed agencies: HYBE, SM, JYP, YG
    REQUESTS = [
        ("boygroups", ["BTS", "SEVENTEEN", "ENHYPEN", "Stray Kids", "RIIZE"], []),
        ("girlgroups", ["BLACKPINK", "TWICE", "aespa", "LE SSERAFIM", "BABYMONSTER"], []),
        # more groups: each request repeats the first group of its panel, which the page uses to put them on one scale
        ("boygroups2", ["BTS", "TOMORROW X TOGETHER", "NCT", "TREASURE", "BOYNEXTDOOR"], []),
        ("girlgroups2", ["BLACKPINK", "NewJeans", "KATSEYE", "ITZY", "ILLIT"], []),
        ("kpop", ["K-pop"], []),
    ]
    TOPIC_IDS = {  # the groups Google's lookup found (2026-12-23)
        "BTS": "/m/0w68qx3", "SEVENTEEN": "/m/0_h1p_y", "ENHYPEN": "/g/11kl2t6slb",
        "Stray Kids": "/g/11f3f_dy9l", "RIIZE": "/g/11v5_bpt49", "BLACKPINK": "/g/11byzf3gtr", "TWICE": "/g/11btzyw8k4",
        "aespa": "/g/11lg3x4cpk", "LE SSERAFIM": "/g/11rv3m50dz", "BABYMONSTER": "/g/11sdr2mt4h", "K-pop": "/m/02yh8l",
        # added 2026-12-24, ids from the lookup in the run log (types: Boy band, Group, Band, Girl group x3)
        "TOMORROW X TOGETHER": "/g/11fjmf0r7c", "NCT": "/g/11f2wps8nk", "TREASURE": "/g/11fjzc4cj1",
        "NewJeans": "/g/11s54cf6vn", "KATSEYE": "/g/11vj6xh7_6", "ITZY": "/g/11fjq_k7ts"}
    TOPIC_QUERIES = {"SEVENTEEN": ["Seventeen K-pop", "Seventeen group", "세븐틴"], "TWICE": ["Twice K-pop", "Twice group", "트와이스"],
                     "TOMORROW X TOGETHER": ["TXT", "TXT K-pop", "투모로우바이투게더"], "NCT": ["NCT group", "엔시티"], "TREASURE": ["Treasure YG", "Treasure K-pop", "트레저"],
                     "NewJeans": ["New Jeans", "뉴진스"], "KATSEYE": ["Kats eye", "캣츠아이"], "ITZY": ["있지"],
                     "BOYNEXTDOOR": ["BOY NEXT DOOR", "보이넥스트도어"], "ILLIT": ["ILLIT K-pop", "아일릿"],
                     "BTS": ["방탄소년단"], "RIIZE": ["라이즈"], "ENHYPEN": ["엔하이픈"], "aespa": ["에스파"], "BABYMONSTER": ["baby monster", "베이비몬스터"]}
    TOPIC_TYPE = re.compile(r"group|band|music|duo|artist", re.I)  # "Seventeen" is also a magazine
if INDUSTRY == "kgame":
    # games of NC, Krafton, Pearl Abyss and Shift Up only (2026-12-25). The site joins the panels into two groups, PC & console and Mobile
    # (2026-12-25), so every panel shares a game with another one of its group: Black Desert Online, or the larger games next to PUBG.
    REQUESTS = [
        ("pc", ["Black Desert Online", "Crimson Desert", "AION 2", "Stellar Blade", "inZOI"], []),
        ("pc2", ["Black Desert Online", "Throne and Liberty", "Subnautica 2", "Guild Wars 2"], []),
        ("pc3", ["Black Desert Online", "Subnautica", "Eternal Return", "Last Epoch", "Dinkum"], []),
        ("pc4", ["Black Desert Online", "MIMESIS", "Subnautica: Below Zero"], []),  # Guild Wars Reforged: Google has no topic with data and almost no searches for the name
        ("pc5", ["PUBG: Battlegrounds", "Crimson Desert", "AION 2", "Stellar Blade"], []),  # PUBG would round the small games down to 0, so it sits with the big ones
        ("mobile", ["Goddess of Victory: Nikke", "Lineage M", "Lineage W", "Lineage 2M", "Black Desert Mobile"], []),
        ("mobile2", ["PUBG Mobile", "Goddess of Victory: Nikke", "Lineage M"], []),
    ]
    TOPIC_IDS = {  # the game topics Google's lookup found (2026-12-24, run log)
        "Black Desert Online": "/m/0y66zll", "Crimson Desert": "/g/11j4dtvsml", "AION 2": "/g/11ypgd1sdq", "Stellar Blade": "/g/11rxtwsnd7",
        "inZOI": "/g/11vqk_cdyp", "Throne and Liberty": "/m/02qymt2", "Subnautica 2": "/g/11lvvpb915",
        "Goddess of Victory: Nikke": "/g/11tfg54zxj", "Lineage M": "/g/11hcz1rd_y",
        "PUBG: Battlegrounds": "/g/11dxbkyrq3", "PUBG Mobile": "/g/11h75tcpjl",
        # added 2026-12-25. Where Google has several topics of one name, they were compared 2010-2026 and the one with the game's history was taken:
        "Guild Wars 2": "/m/02q25c_",  # listed as "Guild Wars 2: Heart of Thorns" but peaks at the 2012 launch; the topic called "Guild Wars 2" is empty
        "Lineage 2M": "/g/11fq8qv2zx",  # listed as "리니지2M"; the topic called "Lineage2M" has nothing in Korea
        "Eternal Return": "/g/11rfbcgz8g",  # Google only counts this topic from 2022
        "Subnautica": "/g/11c3jbpyz1", "Subnautica: Below Zero": "/g/11gr6vztx1", "Last Epoch": "/g/11h1hqzyhl", "Dinkum": "/g/11fm6k38hl", "MIMESIS": "/g/11x0qbqz5_",
        "Lineage W": "/g/11qg57h3pw", "Black Desert Mobile": "/g/11gh052fgd"}
    TOPIC_QUERIES = {"Black Desert Online": ["Black Desert", "검은사막"], "Crimson Desert": ["붉은사막"], "AION 2": ["Aion 2", "아이온2", "아이온 2"],
                     "Stellar Blade": ["스텔라 블레이드"], "inZOI": ["인조이"], "Throne and Liberty": ["쓰론 앤 리버티"], "Subnautica 2": ["서브노티카 2"],
                     "Goddess of Victory: Nikke": ["Nikke", "승리의 여신: 니케", "勝利の女神 NIKKE"], "Lineage M": ["리니지M"],
                     "PUBG: Battlegrounds": ["PUBG", "PlayerUnknown's Battlegrounds", "배틀그라운드"], "PUBG Mobile": ["배틀그라운드 모바일"], "Lineage W": ["리니지W", "리니지 W"], "Lineage 2M": ["리니지2M", "리니지2 M", "Lineage2M"], "Black Desert Mobile": ["검은사막 모바일"],
                     "Guild Wars 2": ["길드워 2", "길드워2"], "Eternal Return": ["Eternal Return: Black Survival", "이터널 리턴", "Black Survival"], "Subnautica": ["서브노티카"], "Last Epoch": ["라스트 에포크"],
                     "Dinkum": ["딩컴", "Dinkum game"], "Subnautica: Below Zero": ["Subnautica Below Zero", "서브노티카 빌로우 제로"],
                     "MIMESIS": ["Mimesis game", "미메시스", "미메시스 게임"], "Guild Wars Reforged": ["Guild Wars", "길드워", "길드워 리포지드"]}
    TOPIC_TYPE = re.compile(r"game", re.I)
if INDUSTRY == "kmed":
    # the four companies' main brands: PharmaResearch (Rejuran), Classys (Ultraformer, Volnewmer), Hugel (Botulax, Letybo), L&C Bio (Re2O)
    REQUESTS = [
        ("brands", ["Rejuran", "Ultraformer", "Volnewmer", "Botulax", "Letybo"], []),
        ("brands2", ["Rejuran", "Re2O"], []),
        ("treat", ["Skin booster", "Botulinum toxin", "Dermal filler", "Focused ultrasound"], []),
    ]
    # Google has topics with data for only these four (2026-12-25, run log); the ones for Ultraformer, Volnewmer and Botulax are empty, the others have none
    TOPIC_IDS = {"Rejuran": "/g/11kc81sdfy", "Botulinum toxin": "/g/120zt_4k", "Dermal filler": "/m/0wx_40m", "Focused ultrasound": "/m/09phpf", **{t: None for t in ("Ultraformer", "Volnewmer", "Botulax", "Letybo", "Re2O", "Skin booster")}}
    TOPIC_QUERIES = {}
    # terms without a topic: count the Korean spelling (and the Korean brand name) too; "a + b" = searches for a or b
    SPELLINGS = {"Ultraformer": "ultraformer + shurink + 슈링크", "Volnewmer": "volnewmer + 볼뉴머", "Botulax": "botulax + 보툴렉스", "Letybo": "letybo + 레티보",
                 "Re2O": "re2o + 리투오", "Skin booster": "skin booster + skin boosters + 스킨부스터"}
if INDUSTRY in ("telco", "net"):
    NOT_KR = ["US", "GB", "DE", "FR", "JP"]  # Korean services: Korea and Worldwide only
    TOPIC_IDS = {}
if INDUSTRY == "telco":
    REQUESTS = [("carriers", ["SK Telecom", "KT", "LG U+"], NOT_KR)]
    TOPIC_IDS = {"SK Telecom": "/m/02fz1t", "KT": "/m/03p2j86", "LG U+": "/m/08rznv"}  # the companies, from the lookup in the run log (2026-12-25)
    TOPIC_QUERIES = {"SK Telecom": ["SKT", "SK텔레콤"], "KT": ["KT Corporation", "케이티", "KT 통신"], "LG U+": ["LG Uplus", "LG유플러스", "유플러스"]}
    TOPIC_TYPE = re.compile(r"compan|corporation|telecom|provider|carrier|business|operator", re.I)  # KT is also a baseball club
if INDUSTRY == "net":
    # the page joins the requests of one group through a shared name; the small ones sit with a small shared name (Lotte ON, Naver AI), because Google rounds to whole numbers
    REQUESTS = [
        ("platforms", ["Naver", "KakaoTalk", "Coupang", "Daum"], NOT_KR),
        ("shopping", ["Coupang", "Gmarket", "11st", "AliExpress", "Temu"], NOT_KR),
        ("shopping2", ["Gmarket", "Naver Shopping", "Auction", "Musinsa", "Interpark"], NOT_KR),
        ("shopping3", ["Gmarket", "Kurly", "TMON", "WeMakePrice", "Lotte ON"], NOT_KR),
        ("shopping4", ["Lotte ON", "SSG.COM", "Oasis Market", "Hello Nature", "Naver Plus Store"], NOT_KR),
        ("ai", ["ChatGPT", "Gemini", "Claude"], NOT_KR),
        ("ai2", ["Claude", "Naver AI"], NOT_KR),
        ("ai3", ["Naver AI", "CLOVA X", "Kanana", "ChatGPT for Kakao"], NOT_KR),
    ]
    # ids compared with the plain Korean search terms in Korea, 2021-2026 (2026-12-25). None = no topic, or one with years that Google filled only in part (Coupang 2017 and 2020, Daum to 2016, 11st to 2016, Interpark to 2021, Auction, Naver Shopping to 2019, Kurly, Musinsa), which would show jumps that are not there; from then on topic and term give the same line
    TOPIC_IDS = {"Naver": "/m/0dd0pv", "KakaoTalk": "/m/0h3nw66", "Gmarket": "/m/08rvrc", "AliExpress": "/g/12qbh1s54", "Temu": "/g/11v42qw6xn",
                 "TMON": "/m/0v4gytf", "WeMakePrice": "/m/0x23vtd",
                 "ChatGPT": "/g/11khcfz0y2", "Gemini": "/g/11ts49p01g", "Claude": "/g/11kq5ghr35",
                 **{t: None for t in ("Coupang", "Daum", "11st", "Naver Shopping", "Auction", "Interpark", "Musinsa", "Kurly", "Lotte ON", "SSG.COM", "Oasis Market", "Hello Nature", "Naver Plus Store", "Naver AI", "CLOVA X", "Kanana", "ChatGPT for Kakao")}}
    TOPIC_QUERIES = {}
    SPELLINGS = {"Coupang": "쿠팡 + coupang", "Daum": "다음 + daum", "11st": "11번가 + 11st", "Naver Shopping": "네이버쇼핑 + 네이버 쇼핑", "Auction": "옥션", "Interpark": "인터파크 + interpark", "Musinsa": "무신사 + musinsa", "Kurly": "컬리 + 마켓컬리 + kurly", "Lotte ON": "롯데온 + 롯데ON", "SSG.COM": "SSG닷컴 + 쓱닷컴 + ssg.com", "Oasis Market": "오아시스마켓 + 오아시스 마켓", "Hello Nature": "헬로네이처",
                 "Naver Plus Store": "네이버플러스 스토어 + 네이버플러스스토어", "Naver AI": "네이버 AI + AI탭 + AI 탭", "CLOVA X": "클로바X + 클로바 X + clova x", "Kanana": "카나나", "ChatGPT for Kakao": "챗GPT 포 카카오 + 챗지피티 포 카카오 + chatgpt for kakao"}
# interval -> periods to ask for, longest first (a date = from then to today; a number = that many days up to today).
# If Google answers with a coarser interval than wanted, the next period is tried. Limits checked 2026-12-22: 269 days is still daily (270 weekly), 1889 still weekly (1900 monthly).
MONTH_FROM = "2015-01-01"  # first month to show; Google has data since 2004
RANGES = [("month", [MONTH_FROM]), ("week", [1889, "today 5-y"]), ("day", [269, 240, "today 3-m"])]
MAX_STEP = {"month": 31, "week": 7, "day": 1}  # largest gap in days between two points of each interval

BASE = "https://trends.google.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


class Trends:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.op.addheaders = [("User-Agent", UA), ("Accept-Language", "en-US,en;q=0.9")]
        self.cookie()

    def cookie(self):
        try:  # Google sets the NID cookie here; /api/explore refuses without it
            self.op.open(BASE + "/trends/explore?geo=US&hl=en-US", timeout=30).read()
        except Exception as e:
            print("  cookie page: %s" % e, file=sys.stderr)

    def get(self, path, params, tries=4):
        url = BASE + path + "?" + urllib.parse.urlencode(params)
        for k in range(tries):
            try:
                text = self.op.open(url, timeout=40).read().decode("utf-8")
                return json.loads(text[text.find("{"):])  # Google puts )]}' in front of the JSON
            except urllib.error.HTTPError as e:
                if e.code != 429 or k == tries - 1:
                    raise
                wait = 60 * (k + 1) + random.random() * 20
                print("  429 (too many requests), waiting %ds" % wait, file=sys.stderr)
                time.sleep(wait)
                self.cookie()

    def topic(self, term):
        """-> (mid, topic type) of the Google topic for the term, or (None, None). Tries a few spellings
        ("Dr.Melaxin", "Dr. Melaxin", "dr melaxin") and logs every topic Google suggests."""
        norm = lambda x: "".join(ch for ch in x.lower() if ch.isalnum())
        want, seen, ok = norm(term), {}, 0
        for q in dict.fromkeys([term, term.replace(".", ". ").replace("  ", " "), term.lower(), term.replace(".", " ").replace("'", "")] + TOPIC_QUERIES.get(term, [])):
            try:
                data = self.get("/trends/api/autocomplete/" + urllib.parse.quote(q), {"hl": "en-US", "tz": "0"})
            except Exception as e:
                print("    lookup %r: %s" % (q, e))
                continue
            ok += 1
            for t in data.get("default", {}).get("topics", []):
                seen.setdefault(t["mid"], t)
            time.sleep(1)
        if not ok:
            raise RuntimeError("every lookup failed")
        for t in seen.values():
            print("    candidate: %s | %s | %s" % (t.get("title"), t.get("type"), t["mid"]))
        exact = [t for t in seen.values() if norm(t.get("title", "")) == want and (not TOPIC_TYPE or TOPIC_TYPE.search(t.get("type") or ""))]
        for t in exact:  # only a topic with the same name; otherwise the plain search term
            return t["mid"], t.get("type") or "Topic"
        return None, None

    def series(self, keys, geo, timeframe):
        """keys: search terms or topic ids -> (dates, [values per key]); points Google marks as still counting are left out."""
        terms = keys
        req = {"comparisonItem": [{"keyword": t, "geo": geo, "time": timeframe} for t in terms],
               "category": 0, "property": ""}
        ex = self.get("/trends/api/explore", {"hl": "en-US", "tz": "0", "req": json.dumps(req)})
        w = next(w for w in ex["widgets"] if w["id"] == "TIMESERIES")
        data = self.get("/trends/api/widgetdata/multiline",
                        {"hl": "en-US", "tz": "0", "token": w["token"], "req": json.dumps(w["request"])})
        dates, vals = [], [[] for _ in terms]
        for pt in data["default"]["timelineData"]:
            if pt.get("isPartial"):
                continue
            dates.append(datetime.fromtimestamp(int(pt["time"]), timezone.utc).strftime("%Y-%m-%d"))
            for i, v in enumerate(pt["value"][:len(terms)]):
                vals[i].append(v)
        if len(dates) < 2:
            raise RuntimeError("no data returned")
        return dates, vals

    def longest(self, keys, geo, gran, periods):
        """Ask for the periods in turn until Google answers with the wanted interval -> (timeframe, dates, values)."""
        for k, period in enumerate(periods):
            if k:
                time.sleep(8 + random.random() * 4)
            tf = timeframe(period)
            dates, vals = self.series(keys, geo, tf)
            if step(dates) <= MAX_STEP[gran]:
                return tf, [d[:7] for d in dates] if gran == "month" else dates, vals  # the page uses YYYY-MM for months
            print("  %s came back every %d days, not by %s" % (tf, step(dates), gran), flush=True)
        raise RuntimeError("no period gave %s data" % gran)


def timeframe(period):
    today = datetime.now(timezone.utc).date()
    if period == MONTH_FROM:
        return "%s %s" % (period, today)
    if isinstance(period, str):
        return period
    return "%s %s" % (today - timedelta(days=period), today)


def current(panel, gran, terms, today):
    """True when the saved panel already holds the last finished week or month, so Google has nothing new."""
    if not panel or [s["name"] for s in panel["series"]] != terms:
        return False
    last = panel["dates"][-1]
    if gran == "month":
        return panel["dates"][0] == MONTH_FROM[:7] and last >= (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    if gran == "week":  # weeks are named by their first day: the one after `last` ends 13 days later
        return today < datetime.strptime(last, "%Y-%m-%d").date() + timedelta(days=14)
    return False


def step(dates):
    """Days between the first two points."""
    a, b = (datetime.strptime(d, "%Y-%m-%d") for d in dates[:2])
    return (b - a).days


def probe():
    tr = Trends()
    for q in ("Biodance", "biodance", "BIODANCE", "biodance us", "biodance korea", "biodance brand", "바이오던스", "바이오던스 콜라겐", "バイオダンス", "biodance collagen", "bio dance"):
        try:
            for t in tr.get("/trends/api/autocomplete/" + urllib.parse.quote(q), {"hl": "en-US", "tz": "0"}).get("default", {}).get("topics", []):
                if len(t.get("title", "")) < 45: print("CAND", q, "|", t.get("title"), "|", t.get("type"), "|", t["mid"])
        except Exception as e: print("CAND", q, e)
        time.sleep(1.5)
    for g in ("", "US", "KR", "JP"):
        for tf in ("today 5-y",):
            try:
                ks = ["Biodance", "/g/11x_9x6vwy", "/g/11p7kchz61", "biodance + 바이오던스 + バイオダンス"]
                d, v = tr.series(ks, g, tf)
                print("SER", g or "WW", d[0], d[-1])
                for k, x in zip(ks, v): print("SER   ", k, [round(sum(x[i:i+13]) / len(x[i:i+13]), 1) for i in range(0, len(x), 13)], "max", max(x))
            except Exception as e: print("SER", g, e)
            time.sleep(4)


def main():
    if INDUSTRY == "":
        return probe()
    ap = argparse.ArgumentParser()
    ap.add_argument("--geos", default=None, help="comma list of region codes; WW or empty = Worldwide")
    ap.add_argument("--sleep", type=float, default=1.5, help="seconds between requests")
    ap.add_argument("--all", action="store_true", help="also ask for weekly / monthly panels that have nothing new")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    geos = list(GEOS) if a.geos is None else ["" if g.strip().upper() in ("", "WW") else g.strip().upper()
                                                 for g in a.geos.split(",")]
    jobs = [(g, gran, periods, rid, terms) for gran, periods in RANGES for g in geos
            for rid, terms, skip in REQUESTS if g not in skip]
    old = {"panels": []}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    panels = {p["id"]: p for p in old.get("panels", [])}
    if INDUSTRY == "kgame":  # requests taken off the list
        panels = {k: p for k, p in panels.items() if k.split("|")[-1] in {r[0] for r in REQUESTS}}
    now = datetime.now(timezone.utc)
    if not a.all:
        # a term whose topic id was changed has to be asked for again
        same = lambda t: (old.get("topics", {}).get(t) or {}).get("mid") == TOPIC_IDS.get(t, (old.get("topics", {}).get(t) or {}).get("mid"))
        n = len(jobs)
        jobs = [j for j in jobs if not (all(map(same, j[4])) and current(panels.get("auto|%s|%s|%s" % (j[0] or "WW", j[1], j[3])), j[1], j[4], now.date()))]
        print("%d weekly / monthly panels are up to date" % (n - len(jobs)))
    print("%d requests" % len(jobs))
    if a.dry_run:
        for j in jobs:
            print("  %-9s %-5s %s" % (GEOS.get(j[0], j[0]), j[1], j[4]))
        return
    tr, ok, failed = Trends(), 0, set()
    # look up each search term's Google topic once (kept from the last run if the lookup fails)
    topics = {t: v for t, v in old.get("topics", {}).items() if INDUSTRY != "kgame" or any(t in r[1] for r in REQUESTS)}
    for t in dict.fromkeys(t for _, terms, _ in REQUESTS for t in terms):
        if t in TOPIC_IDS:
            topics[t] = {"mid": TOPIC_IDS[t], "type": "Topic"} if TOPIC_IDS[t] else {"mid": None, "type": "term"}
            continue
        try:
            mid, typ = tr.topic(t)
            topics[t] = {"mid": mid, "type": typ} if mid else {"mid": None, "type": "term"}
        except Exception as e:
            print("  topic lookup %s: %s" % (t, e), file=sys.stderr)
        print("  %s -> %s" % (t, topics.get(t, {}).get("mid") and "%s (%s)" % (topics[t]["mid"], topics[t]["type"]) or "search term"))
        time.sleep(2 + random.random() * 2)
    key = lambda t: (topics.get(t) or {}).get("mid") or SPELLINGS.get(t, t)
    kind = lambda t: (topics.get(t) or {}).get("type") if (topics.get(t) or {}).get("mid") else "term"
    for n, (g, gran, periods, rid, terms) in enumerate(jobs):
        name = GEOS.get(g, g)
        print("[%d/%d] %s %s %s" % (n + 1, len(jobs), name, gran, terms), flush=True)
        try:
            tf, dates, vals = tr.longest([key(t) for t in terms], g, gran, periods)
        except Exception as e:  # keep going; the previous panel stays
            print("  FAILED: %s" % e, file=sys.stderr)
            failed.add((g, gran))
        else:
            pid = "auto|%s|%s|%s" % (g or "WW", gran, rid)
            panels[pid] = {"id": pid, "src": "auto", "file": "Google Trends %s %s (%s)" % (name, rid, tf),
                           "geo": name, "code": g or "Worldwide", "gran": gran,
                           "asof": now.strftime("%Y-%m-%d"), "stamp": now.strftime("%Y%m%d%H%M%S"),
                           "partial": False, "dates": dates,
                           "series": [{"name": t, "kind": kind(t), "v": v} for t, v in zip(terms, vals)]}
            ok += 1
        time.sleep(a.sleep + random.random())

    # a full new download of a region replaces the CSV panels of that region
    done = {(GEOS.get(g, g), gran) for g in geos for gran, _ in RANGES if (g, gran) not in failed}
    for pid in [k for k, p in panels.items() if p.get("src") == "csv"]:
        p = panels[pid]
        if (p["geo"], p["gran"]) in done:
            del panels[pid]

    print("%d of %d requests worked" % (ok, len(jobs)))
    if not ok:
        sys.exit("Google Trends refused every request; data/trends.json is unchanged")
    out = {"updated": now.strftime("%Y-%m-%d %H:%M UTC"), "topics": topics, "panels": sorted(panels.values(), key=lambda p: p["id"])}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print("saved %s (%d panels)" % (OUT, len(out["panels"])))


if __name__ == "__main__":
    main()
