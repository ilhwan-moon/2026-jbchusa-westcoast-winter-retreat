#!/usr/bin/env python3
"""교회 유튜브 채널(@jbchlacentral)에서 수련회 영상만 골라 videos.json으로 저장합니다 (표준 라이브러리만 사용).
1) RSS 피드  2) 채널의 '라이브'·'동영상' 페이지  — 둘 다 실패하면 기존 파일을 그대로 둡니다.
영상 제목으로 말씀 번호를 찾습니다: 「... Winter Retreat Sermon 2 - P. ... 1」 → 말씀 2, 1부"""
import json, re, sys, time, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

CHANNEL_ID = "UC3g04WOzL8r_g45tASh3xFw"   # @jbchlacentral (LA Central Church)
HANDLE = "jbchlacentral"
SINCE = "2026-11-20"                       # 이 날짜 이후에 올라온 영상만
FEED = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
RETREAT = re.compile(r"winter\s*retreat|동계\s*수련회|동계수양회|retiro\s+de\s+invierno|冬季培灵会", re.I)
PROMO = re.compile(r"promo|홍보", re.I)

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.8", "Cookie": "CONSENT=YES+1"})
    return urllib.request.urlopen(req, timeout=30).read()

def classify(title):
    """제목으로 종류 정하기: sermon(말씀 번호·부), fellow(언어권별 교제), praise(찬양의 밤), other"""
    t = title.replace("\n", " ")
    m = re.search(r"sermon\s*(\d)\b(?:.*?\s(\d)\s*$)?", t, re.I) or re.search(r"말씀\s*(\d)(?:.*?\s(\d)\s*$)?", t)
    if m:
        return {"kind": "sermon", "n": int(m.group(1)), "part": int(m.group(2)) if m.group(2) else 0}
    if re.search(r"언어권|fellowship|reuni[oó]n|交通", t, re.I):
        return {"kind": "fellow"}
    if re.search(r"찬양의\s*밤|praise\s*night|noche de alabanza|赞美晚会", t, re.I):
        return {"kind": "praise"}
    return {"kind": "other"}

def from_feed():
    for attempt in range(4):
        try:
            root = ET.fromstring(get(FEED))
            return [{"id": e.findtext("yt:videoId", namespaces=NS), "title": (e.findtext("a:title", namespaces=NS) or "").strip(),
                     "published": e.findtext("a:published", namespaces=NS)} for e in root.findall("a:entry", NS)]
        except Exception as ex:
            print(f"feed attempt {attempt + 1} failed: {ex}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    return []

def _walk(o, found):
    if isinstance(o, dict):
        if "lockupViewModel" in o: found.append(("lockup", o["lockupViewModel"]))
        if "videoRenderer" in o: found.append(("renderer", o["videoRenderer"]))
        for v in o.values(): _walk(v, found)
    elif isinstance(o, list):
        for v in o: _walk(v, found)

def _texts(o, acc):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("accessibilityLabel", "content", "simpleText", "text") and isinstance(v, str): acc.append(v)
            else: _texts(v, acc)
    elif isinstance(o, list):
        for v in o: _texts(v, acc)
    return acc

def from_page():
    """채널 페이지에서 읽기 (지금 생방송 중인 영상도 여기서 찾음)"""
    out, now = [], datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    for tab in ("streams", "videos"):
        try:
            html = get(f"https://www.youtube.com/@{HANDLE}/{tab}").decode("utf-8", "replace")
            data = json.loads(re.search(r"var ytInitialData\s*=\s*(\{.*?\});\s*</script>", html, re.S).group(1))
        except Exception as ex:
            print(f"page {tab} failed: {ex}", file=sys.stderr); continue
        found = []; _walk(data, found)
        for kind, o in found:
            if kind == "lockup":
                if o.get("contentType") != "LOCKUP_CONTENT_TYPE_VIDEO": continue
                vid = o.get("contentId"); md = (o.get("metadata") or {}).get("lockupMetadataViewModel") or {}
                title = ((md.get("title") or {}).get("content") or "").strip(); texts = _texts(o, [])
            else:
                vid = o.get("videoId"); title = "".join(r.get("text", "") for r in (o.get("title") or {}).get("runs", [])); texts = _texts(o, [])
            if not vid or any(v["id"] == vid for v in out): continue
            live = any(re.fullmatch(r"\s*(LIVE|라이브|En vivo|直播)\s*", t or "", re.I) or re.search(r"watching now|streaming now", t or "", re.I) for t in texts)
            out.append({"id": vid, "title": title, "published": now if live else None, "live": live})
    return out

def main(out="videos.json"):
    try: old = json.load(open(out, encoding="utf-8"))
    except Exception: old = {"videos": []}
    merged = {v["id"]: v for v in old.get("videos", [])}
    for v in merged.values(): v["live"] = False           # 생방송 표시는 매번 새로 확인
    feed = from_feed()
    page = from_page()
    if not feed and not page:
        print("could not fetch; keeping old file"); return 0
    for v in feed:
        if v["id"] and v["published"] >= SINCE and RETREAT.search(v["title"]) and not PROMO.search(v["title"]):
            merged[v["id"]] = dict(merged.get(v["id"], {}), **v, live=False)
    for v in page:
        if not RETREAT.search(v["title"]) or PROMO.search(v["title"]): continue
        cur = merged.get(v["id"])
        if cur: cur["live"] = v["live"]; continue
        if v["live"]: merged[v["id"]] = v                  # 피드에 아직 없는 생방송
    allv = []
    for v in merged.values():
        v.update(classify(v["title"])); allv.append(v)
    allv.sort(key=lambda v: v.get("published") or "", reverse=True)
    data = {"channel": f"https://www.youtube.com/@{HANDLE}", "videos": allv}
    if data == old:
        print("unchanged"); return 0
    with open(out, "w", encoding="utf-8") as f: json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"saved {len(allv)} retreat videos ({sum(1 for v in allv if v.get('live'))} live)")
    return 0

if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
