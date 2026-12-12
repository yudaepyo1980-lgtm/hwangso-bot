"""국내 농구(KBL·WKBL)·배구(V리그 남녀) 경기 — API-SPORTS (api-football.com 계정, 무료 플랜).
무료 플랜은 종목마다 하루 100번. 시즌 지정은 막혀 있어 날짜(date=)로만 부른다.
경기 없는 날/시간에는 거의 안 부르고, 경기 중에만 몇 분 간격으로 부른다."""
import datetime as dt
import json
import os
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
USAGE = os.path.join(HERE, "apisports_usage.json")
KST = dt.timezone(dt.timedelta(hours=9))
HOST = {"basketball": "https://v1.basketball.api-sports.io", "volleyball": "https://v1.volleyball.api-sports.io"}
LEAGUES = {  # (종목, 리그 id)  — 리그 번호는 종목마다 따로라 겹친다 -> (종목, 표시 이름, 순서)
    ("basketball", 91): ("basketball", "KBL", 9), ("basketball", 92): ("basketball", "WKBL", 10),
    ("volleyball", 151): ("volleyball", "V리그 남자", 11), ("volleyball", 152): ("volleyball", "V리그 여자", 12),
}
KO = {
    # KBL
    "Anyang JungKwanJang": "안양 정관장", "Goyang Sono": "고양 소노", "KCC Egis": "부산 KCC", "KoGas": "대구 한국가스공사",
    "LG Sakers": "창원 LG", "Mobis Phoebus": "울산 현대모비스", "Seoul Knights": "서울 SK", "Seoul Thunders": "서울 삼성",
    "Suwon KT": "수원 KT", "Wonju DB": "원주 DB",
    # WKBL
    "Busan BNK Sum W": "부산 BNK 썸", "Hana Bank W": "부천 하나은행", "KB Stars W": "청주 KB스타즈", "S-Birds W": "인천 신한은행",
    "Samsung Blue Minx W": "용인 삼성생명", "Woori WON W": "아산 우리은행",
    # V리그 남자
    "Ansan OK": "OK저축은행", "Busan OK": "OK저축은행", "Hyundai Skywalkers": "현대캐피탈", "KAL Jumbos": "대한항공",
    "KB Stars": "KB손해보험", "Kepco": "한국전력", "Samsung Blue Fangs": "삼성화재", "Woori": "우리카드",
    # V리그 여자
    "Daejeon JKJ W": "정관장", "Expressway Co W": "한국도로공사", "GS Caltex W": "GS칼텍스", "Hungkuk W": "흥국생명",
    "Hyundai E&C Hillstate W": "현대건설", "IBK W": "IBK기업은행", "Pepper Savings Bank W": "페퍼저축은행",
}
LIVE_B = {"Q1", "Q2", "Q3", "Q4", "OT", "BT", "HT"}
LIVE_V = {"S1", "S2", "S3", "S4", "S5", "INTR"}
DONE = {"FT", "AOT", "AW", "AWD"}
SKIP = {"POST", "CANC", "SUSP", "ABD"}
_cache = {}   # (sport, date) -> (시각, 경기목록, 다시 부를 간격)


def _key():
    k = os.environ.get("APISPORTS_KEY", "")
    if not k:
        for l in open(os.path.join(HERE, ".env"), encoding="utf-8"):
            if l.startswith("APISPORTS_KEY="):
                k = l.strip().split("=", 1)[1]
    return k


def _usage(sport, add=0):
    today = f"{dt.datetime.now(KST):%Y-%m-%d}"
    try:
        u = json.load(open(USAGE))
    except Exception:
        u = {}
    if u.get("day") != today:
        u = {"day": today}
    if add:
        u[sport] = u.get(sport, 0) + add
        json.dump(u, open(USAGE, "w"))
    return u.get(sport, 0)


def _fetch(sport, day):
    used = _usage(sport)
    if used >= 97:                                   # 하루 한도(100) 거의 다 씀
        return None
    req = urllib.request.Request(f"{HOST[sport]}/games?date={day}&timezone=Asia/Seoul", headers={"x-apisports-key": _key()})
    r = urllib.request.urlopen(req, timeout=20)
    _usage(sport, 1)
    d = json.load(r)
    if d.get("errors"):
        print("API-SPORTS 오류:", sport, day, d["errors"], flush=True)
        return None
    return [g for g in d.get("response", []) if (sport, (g.get("league") or {}).get("id")) in LEAGUES]


def _interval(sport, games, day, n):
    """다음에 다시 부를 때까지 기다릴 초."""
    today = n.date()
    if day < today:
        return 6 * 3600
    if day > today:
        return 4 * 3600
    st = [((g.get("status") or {}).get("short") or "") for g in games]
    starts = [dt.datetime.fromisoformat(g["date"]).astimezone(KST) for g in games]
    used = _usage(sport)
    live = any(s in LIVE_B | LIVE_V for s in st) or any(s == "NS" and t <= n for s, t in zip(st, starts))
    if live:
        return 240 if used < 60 else (420 if used < 85 else 1200)
    nxt = [t for s, t in zip(st, starts) if s == "NS" and t > n]
    if nxt:
        return max(120, min(3 * 3600, (min(nxt) - n).total_seconds() + 60))   # 다음 경기 시작 직후에 다시
    return 3 * 3600


def _label(sport, g):
    s = (g.get("status") or {}).get("short") or ""
    if sport == "basketball":
        tm = (g.get("status") or {}).get("timer")
        if s in ("HT",):
            return "하프타임"
        if s == "BT":
            return "쿼터 휴식"
        if s == "OT":
            return f"연장 {tm}'" if tm else "연장"
        if s.startswith("Q"):
            return f"{s[1]}쿼터 {tm}'" if tm else f"{s[1]}쿼터"
        return ""
    if s.startswith("S"):
        k = int(s[1])
        names = ["first", "second", "third", "fourth", "fifth"]
        p = (g.get("periods") or {}).get(names[k - 1]) or {}
        h, a = p.get("home"), p.get("away")
        return f"{k}세트 {a or 0}-{h or 0}" if (h is not None or a is not None) else f"{k}세트"
    return ""


def _lines(sport, g):
    """쿼터별(농구)·세트별(배구) 점수 줄. 원정-홈 순서 (화면의 팀 순서와 같게)."""
    out = []
    if sport == "basketball":
        sc = g.get("scores") or {}
        h, a = sc.get("home") or {}, sc.get("away") or {}
        for k, nm in (("quarter_1", "1Q"), ("quarter_2", "2Q"), ("quarter_3", "3Q"), ("quarter_4", "4Q"), ("over_time", "연장")):
            if h.get(k) is not None or a.get(k) is not None:
                out.append(f"{nm} {a.get(k) or 0}-{h.get(k) or 0}")
    else:
        per = g.get("periods") or {}
        for i, k in enumerate(("first", "second", "third", "fourth", "fifth"), 1):
            p = per.get(k) or {}
            if p.get("home") is not None or p.get("away") is not None:
                out.append(f"{i}세트 {p.get('away') or 0}-{p.get('home') or 0}")
    return out


def load(days, n):
    """days: 한국 날짜 목록. 스포츠 봇 경기 형식(dict) 목록을 돌려준다."""
    out = {}
    today = n.date()
    # 무료 플랜은 '세계 표준시(UTC) 오늘' 기준 이틀 전~오늘만 볼 수 있다. 그 밖의 날짜를 부르면 호출 횟수만 날아간다.
    utc_today = dt.datetime.now(dt.timezone.utc).date()
    days = [d for d in days if 0 <= (utc_today - d).days <= 1]
    for sport in ("basketball", "volleyball"):
        for day in sorted(days):
            key = (sport, day)
            c = _cache.get(key)
            games = c[1] if c else None
            if not c or time.time() - c[0] >= c[2]:
                try:
                    got = _fetch(sport, f"{day:%Y-%m-%d}")
                except Exception as e:
                    print("API-SPORTS 읽기 오류:", sport, day, type(e).__name__, flush=True)
                    got = None
                if got is not None:
                    games = got
                    _cache[key] = (time.time(), games, _interval(sport, games, day, n))
                elif c:
                    _cache[key] = (time.time(), c[1], 600)
                else:
                    _cache[key] = (time.time(), [], 900)
                    games = []
            for g in games or []:
                lg = LEAGUES[(sport, g["league"]["id"])]
                s = (g.get("status") or {}).get("short") or ""
                if s in SKIP:
                    continue
                state = "post" if s in DONE else ("in" if s in LIVE_B | LIVE_V else "pre")
                sc = g.get("scores") or {}

                def num(side):
                    v = sc.get(side)
                    v = v.get("total") if isinstance(v, dict) else v
                    return "" if v is None else str(v)

                def team(side):
                    t = (g.get("teams") or {}).get(side) or {}
                    en = t.get("name") or "?"
                    ko = KO.get(en) or ("SOOP" if "SOOP" in en.upper() else en)
                    return {"id": str(t.get("id", en)), "name": ko, "full": ko, "abbr": ko, "score": num(side), "logo": t.get("logo")}
                eid = f"AS-{sport[0]}{g['id']}"
                out[eid] = {"id": eid, "sport": lg[0], "league": lg[1], "order": lg[2],
                            "start": dt.datetime.fromisoformat(g["date"]).astimezone(KST),
                            "state": state, "sname": {"post": "STATUS_FINAL", "in": "STATUS_IN_PROGRESS"}.get(state, "STATUS_SCHEDULED"),
                            "detail": "", "clock": "", "period": 0, "label": _label(sport, g), "lines": _lines(sport, g),
                            "home": team("home"), "away": team("away"), "link": None, "plays": []}
    return list(out.values())
