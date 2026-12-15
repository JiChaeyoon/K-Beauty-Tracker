"""Download Google Trends for the site and save them in data/trends.json.

Runs when the Update button on the site (or "Run workflow" on the Actions tab) starts
.github/workflows/trends.yml.
Python 3.9+, standard library only. It asks the same JSON endpoints the trends.google.com page
uses (unofficial: Google may refuse with HTTP 429, more often from cloud servers).

Each request is one comparison of at most 5 search terms, so the 8 brands go in two requests that
both include Medicube; the page joins them through Medicube. The page also turns weekly data into
monthly averages, joins downloads and works out every chart, so this file only stores what Google
returned ("raw panels").

A request that fails keeps the panel from the previous run, so a partly blocked run still
updates what it could. Once every request of a region and time range has worked, panels that came
from the first CSV downloads for that region and range are dropped (the new download replaces them).

    python scripts/fetch_trends.py              # all regions
    python scripts/fetch_trends.py --geos US,JP # some regions ("" or WW = Worldwide)
    python scripts/fetch_trends.py --dry-run    # list the requests only
"""
import argparse
import http.cookiejar
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "trends.json")

# ---------------------------------------------------------------- what to track
# region code for Google ("" = Worldwide) -> name shown on the page
GEOS = {"": "Worldwide", "US": "US", "GB": "UK", "DE": "Germany", "FR": "France", "JP": "Japan", "KR": "Korea"}
# requests: (id, search terms, regions to skip). At most 5 terms per request.
REQUESTS = [
    ("brands1", ["Medicube", "COSRX", "Laneige", "Anua", "Beauty of Joseon"], []),
    ("brands2", ["Medicube", "Dr.Melaxin", "AESTURA", "d'Alba"], []),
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
    "K-beauty": None,  # no topic picked yet: Google's only exact match is an unrelated page named "KBEAUTY"
}
# extra spellings to search for a term's topic (Google's suggestions depend on the exact text typed)
TOPIC_QUERIES = {"d'Alba": ["dalba", "d alba", "Dalba", "D'ALBA", "d'Alba cosmetics", "d'Alba Piedmont", "달바"],
                 "K-beauty": ["kbeauty", "k beauty", "Korean beauty"]}
# time ranges: Google gives weekly points for 5 years and daily points for 3 months
RANGES = [("week", "today 5-y"), ("day", "today 3-m")]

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
        exact = [t for t in seen.values() if norm(t.get("title", "")) == want]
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--geos", default=None, help="comma list of region codes; WW or empty = Worldwide")
    ap.add_argument("--sleep", type=float, default=8.0, help="seconds between requests")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    geos = list(GEOS) if a.geos is None else ["" if g.strip().upper() in ("", "WW") else g.strip().upper()
                                                 for g in a.geos.split(",")]
    jobs = [(g, gran, tf, rid, terms) for gran, tf in RANGES for g in geos
            for rid, terms, skip in REQUESTS if g not in skip]
    print("%d requests" % len(jobs))
    if a.dry_run:
        for j in jobs:
            print("  %-9s %-4s %s" % (GEOS.get(j[0], j[0]), j[1], j[4]))
        return

    old = {"panels": []}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    panels = {p["id"]: p for p in old.get("panels", [])}
    now = datetime.now(timezone.utc)
    tr, ok, failed = Trends(), 0, set()
    # look up each search term's Google topic once (kept from the last run if the lookup fails)
    topics = dict(old.get("topics", {}))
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
    key = lambda t: (topics.get(t) or {}).get("mid") or t
    kind = lambda t: (topics.get(t) or {}).get("type") if (topics.get(t) or {}).get("mid") else "term"
    for n, (g, gran, tf, rid, terms) in enumerate(jobs):
        name = GEOS.get(g, g)
        print("[%d/%d] %s %s %s" % (n + 1, len(jobs), name, gran, terms), flush=True)
        try:
            dates, vals = tr.series([key(t) for t in terms], g, tf)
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
        time.sleep(a.sleep + random.random() * 4)

    # a full new download of a region replaces the CSV panels of that region (weekly also covers monthly)
    done = {(GEOS.get(g, g), gran) for g in geos for gran, _ in RANGES if (g, gran) not in failed}
    covers = {"week": ("week", "month"), "day": ("day",)}
    for pid in [k for k, p in panels.items() if p.get("src") == "csv"]:
        p = panels[pid]
        if any((p["geo"], gran) in done and p["gran"] in covers[gran] for gran, _ in RANGES):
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
