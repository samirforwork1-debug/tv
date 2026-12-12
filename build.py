#!/usr/bin/env python3
"""Builds channels.json: only working Russian-language channels, Russian names, categories.
A channel is kept only if it plays straight in a browser from an https page:
https manifest + https segments + CORS headers. Run daily by GitHub Actions.
"""
import json, re, ssl, sys, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor

SOURCES = ["https://iptv-org.github.io/iptv/countries/ru.m3u",
           "https://iptv-org.github.io/iptv/languages/rus.m3u"]
API = "https://iptv-org.github.io/api/channels.json"
STREAMS = "https://iptv-org.github.io/api/streams.json"
# free legal kids channels (FAST services), English
KIDS_EN = "Мультики на английском"
LEGIT_FAST = r"jmp2\.uk/plu-|pbskids\.org|amagi\.tv|brightcove|mjh\.nz|getpublica|moonbug|wurl|samsung|rakuten"
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
ORIGIN = "https://samirforwork1-debug.github.io"
CTX = ssl.create_default_context()
import os
PROXY = "https://tv-proxy.samirforwork1.workers.dev/p"
_kf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker", "check_key.txt")
CHECK_KEY = os.environ.get("CHECK_KEY") or (open(_kf).read().strip() if os.path.exists(_kf) else "")


def via_proxy(url):
    return PROXY + "?k=" + CHECK_KEY + "&u=" + urllib.parse.quote(url, safe="")


def check(url):
    """0 = dead, 1 = plays directly, 2 = plays through the proxy"""
    if playable(url):
        return 1
    if CHECK_KEY and playable(via_proxy(url)):
        return 2
    return 0

CATS = [  # (Russian name, iptv-org categories) in display order
    ("Основные", ["general"]),
    ("Новости", ["news", "business", "weather", "legislative"]),
    ("Мультики", ["kids", "animation", "family"]),
    (KIDS_EN, []),
    ("Кино", ["movies", "classic"]),
    ("Сериалы", ["series"]),
    ("Спорт", ["sports", "outdoor", "auto"]),
    ("Музыка", ["music"]),
    ("Развлечения", ["entertainment", "comedy", "culture"]),
    ("Познавательные", ["documentary", "education", "science", "travel", "lifestyle", "cooking", "relax"]),
    ("Религия", ["religious"]),
    ("Магазины", ["shop"]),
]
CAT_OF = {k: name for name, ks in CATS for k in ks}
GROUP_OF = {"Kids": "Мультики", "Animation": "Мультики", "News": "Новости", "Movies": "Кино", "Series": "Сериалы",
            "Sports": "Спорт", "Music": "Музыка", "Entertainment": "Развлечения", "General": "Основные",
            "Documentary": "Познавательные", "Education": "Познавательные", "Religious": "Религия"}


def get(url, n=4096, origin=True):
    h = {"User-Agent": UA}
    if origin:
        h["Origin"] = ORIGIN
    r = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=8, context=CTX)
    body = r.read(n)
    ok_cors = r.headers.get("Access-Control-Allow-Origin") in ("*", ORIGIN)
    final = r.geturl()
    r.close()
    return body, ok_cors, final


def first_uri(text, base):
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            return urllib.parse.urljoin(base, s)


def playable(url):
    """True if a browser on an https page can play it with hls.js."""
    try:
        if not url.startswith("https://"):
            return False
        for _ in range(3):  # master -> media -> segment
            body, cors, final = get(url, 300_000)
            if not cors or not final.startswith("https://"):
                return False
            text = body.decode("utf-8", "replace")
            if not text.lstrip().startswith("#EXTM3U"):
                return len(body) > 1000  # a segment
            nxt = first_uri(text, final)
            if not nxt:
                return False
            if "#EXT-X-STREAM-INF" not in text:  # media playlist: check one segment
                body, cors, f2 = get(nxt, 4096)
                return cors and f2.startswith("https://") and len(body) > 500
            url = nxt
        return False
    except Exception:
        return False


def parse(text):
    out, meta = [], None
    for line in text.splitlines():
        l = line.strip()
        if l.startswith("#EXTINF"):
            a = lambda k: (re.search(k + r'="([^"]*)"', l) or [None, ""])[1]
            meta = {"name": l.rsplit(",", 1)[-1].strip(), "id": a("tvg-id").split("@")[0],
                    "logo": a("tvg-logo"), "group": a("group-title")}
        elif l and not l.startswith("#") and meta:
            meta["url"] = l
            out.append(meta)
            meta = None
    return out


def clean_name(n):
    n = re.sub(r"\s*\[[^\]]*\]", "", n)
    n = re.sub(r"\s*\((\d{3,4}p|SD|HD)\)", "", n)
    return n.strip()


def main():
    api = {c["id"]: c for c in json.load(urllib.request.urlopen(API, timeout=60))}
    raw, seen = [], set()
    for src in SOURCES:
        for c in parse(urllib.request.urlopen(src, timeout=60).read().decode()):
            if c["url"] not in seen:
                seen.add(c["url"])
                raw.append(c)
    langs = {}
    for f in json.load(urllib.request.urlopen("https://iptv-org.github.io/api/feeds.json", timeout=60)):
        langs.setdefault(f["channel"], set()).update(f.get("languages") or [])
    for st in json.load(urllib.request.urlopen(STREAMS, timeout=60)):
        if langs.get(st.get("channel")) != {"eng"}:  # English-only feeds
            continue
        info = api.get(st.get("channel") or "", {})
        if set(info.get("categories", [])) & {"kids", "animation"} and re.search(LEGIT_FAST, st["url"]) \
                and st["url"] not in seen and info.get("country") not in ("RU",):
            seen.add(st["url"])
            raw.append({"name": info["name"], "id": info["id"], "logo": "", "group": "", "url": st["url"], "kids_en": True})
    logos = {}
    try:
        for l in json.load(urllib.request.urlopen("https://iptv-org.github.io/api/logos.json", timeout=60)):
            logos.setdefault(l["channel"], l["url"])
    except Exception:
        pass
    print("candidates", len(raw), file=sys.stderr)
    with ThreadPoolExecutor(64) as ex:
        ok = list(ex.map(lambda c: check(c["url"]), raw))
    chans, names = [], set()
    for c, good in sorted(zip(raw, ok), key=lambda x: x[1] != 1):  # direct streams win over proxied
        if not good:
            continue
        info = api.get(c["id"], {})
        if info.get("is_nsfw"):
            continue
        ru = next((n for n in info.get("alt_names", []) if re.search("[а-яА-ЯёЁ]", n)), None)
        name = ru or clean_name(c["name"])
        quality = (re.search(r"\((\d{3,4})p\)", c["name"]) or [None, ""])[1]
        cat = next((CAT_OF[k] for k in info.get("categories", []) if k in CAT_OF), None) \
            or GROUP_OF.get(c["group"].split(";")[0], "Разное")
        key = name.lower()
        # paid premium brands are only allowed from official free services (kids_en list)
        if not c.get("kids_en") and re.search(r"disney|cartoon ?network|cartoonito|boomerang|nickelodeon|nick jr|tv1000|viasat|hbo|amedia", c["name"], re.I):
            continue
        if c.get("kids_en"):
            cat, name = KIDS_EN, clean_name(c["name"])
            if re.search(r"PBS Kids \w|ABC Entertains|espa[nñ]ol|clasico|classico|latin|spain|españa|infantil|tortues", name, re.I) \
                    or api.get(c["id"], {}).get("country") not in ("US", "UK", "GB", "CA", "AU", "NZ", "IE"):
                continue
            key = name.lower()
        if key in names:  # keep one stream per name
            continue
        names.add(key)
        chans.append({"name": name, "cat": cat, "logo": c["logo"] or logos.get(c["id"], ""), "url": c["url"], "q": quality, **({"p": 1} if good == 2 else {})})
    order = [n for n, _ in CATS] + ["Разное"]
    top = lambda c: 0 if re.search(r"nick|spongebob|pbs kids", c["name"], re.I) else 1  # Nickelodeon first
    chans.sort(key=lambda c: (order.index(c["cat"]), top(c), c["name"].lower()))
    json.dump({"cats": [n for n in order if any(c["cat"] == n for c in chans)], "channels": chans},
              open(sys.argv[1] if len(sys.argv) > 1 else "channels.json", "w"), ensure_ascii=False, indent=0)
    print("working", len(chans), "via proxy", sum(1 for c in chans if c.get("p")), file=sys.stderr)
    from collections import Counter
    print(Counter(c["cat"] for c in chans), file=sys.stderr)


if __name__ == "__main__":
    main()
