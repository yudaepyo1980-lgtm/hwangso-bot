"""황소TV 스포츠 자동 게시 (축구·야구·농구).

하루 글 5가지
  경기 후  끝난 경기 결과 카드 바로 (실시간 글이 모두 끝나면)
  07시  위에서 빠진 지난 경기 결과 카드 (그림 한 장 + 한 줄 요약)
  12시  오늘의 승부예측 투표 (텔레그램 투표)
  17시  오늘~내일 아침 중계 편성표 카드 (그림 한 장)
  경기 중  계속 고쳐 쓰는 실시간 글 하나 (상태 첫 줄, 진행 막대, 고정폭 점수판, 득점·카드, 갱신 시각, 🔴↔⭕ 깜빡임, 맨 위 고정)
  경기 후  경기 종료 + 하이라이트/기록 링크(링크 미리보기 포함)

데이터는 ESPN 공개 점수 피드(키 불필요). 글은 안내봇(.env BOT_TOKEN)이 TARGET_CHAT 에 올린다.
사용: python sports.py            # 서비스로 계속 실행
      python sports.py --target vault --force --now "2026-11-24 17:00" --once   # 보관함 채널로 시험 게시
      python sports.py --dry --force --now "2026-11-24 17:00" --once            # 보내지 않고 글만 출력 (그림은 /tmp/hw_sports_*.png)
"""
import datetime as dt
import html
import io
import json
import os
import re
import sys
import time
import urllib.request
import uuid

from PIL import Image, ImageDraw, ImageFont

import mirror as bot
import apisports
from team_ko import ko, UNKNOWN, machine_ko

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "sports_state_vault.json" if "vault" in sys.argv else "sports_state.json")
KST = dt.timezone(dt.timedelta(hours=9))
DRY = "--dry" in sys.argv
ONCE = "--once" in sys.argv or DRY
FORCE = "--force" in sys.argv


def argval(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


if argval("--target") == "vault":
    TARGET = json.load(open(os.path.join(HERE, "vault.json")))["channel_id"]
else:
    TARGET = bot.TARGET
_now_arg = argval("--now")
SITE = "https://bulltv24.com/"
SUPPORT = os.environ.get("SUPPORT_URL", "https://t.me/NUDETVcs")
BUTTONS = {"inline_keyboard": [[{"text": "🔥 황소티비 바로가기", "url": SITE}, {"text": "🎁 이벤트 문의", "url": SUPPORT}]]}
LIVE_URL = "https://bulltv24.com/sports/"   # 황소TV 실시간 중계 페이지
LIVE_BUTTONS = {"inline_keyboard": [[{"text": "📺 지금 바로 중계 보기", "url": LIVE_URL}]]}   # 라이브 글은 중계 버튼 하나만
LEAGUES = [  # (종목, 리그 코드, 표시 이름) — 앞쪽일수록 먼저 보여 준다
    ("soccer", "uefa.champions", "UCL"), ("soccer", "eng.1", "EPL"), ("soccer", "esp.1", "라리가"),
    ("soccer", "ger.1", "분데스리가"), ("soccer", "ita.1", "세리에A"), ("soccer", "fra.1", "리그앙"),
    ("soccer", "uefa.europa", "UEL"), ("basketball", "nba", "NBA"), ("baseball", "mlb", "MLB"),
]
ICON = {"soccer": "⚽", "basketball": "🏀", "baseball": "⚾", "volleyball": "🏐"}
SPORT_KO = {"soccer": "축구", "basketball": "농구", "baseball": "야구", "volleyball": "배구"}
WEEK = "월화수목금토일"
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
NOTO = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
NOTO_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
LOGO = os.path.join(HERE, "assets", "logo_x4.png")


def now():
    if _now_arg:
        return dt.datetime.strptime(_now_arg, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    return dt.datetime.now(KST)


# ---------------------------------------------------------------- 데이터
_cache = {}


def fetch_json(url):
    c = _cache.get(url)
    if c and time.time() - c[0] < 50:
        return c[1]
    data = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            data = json.load(urllib.request.urlopen(req, timeout=20))
            break
        except Exception as e:
            if attempt == 2:
                print("피드 오류:", url.split("/sports/")[-1][:40], type(e).__name__)
                return None
            time.sleep(1.5)
    _cache[url] = (time.time(), data)
    return data


def parse_event(e, sport, lname, order):
    comp = (e.get("competitions") or [{}])[0]
    cs = {c.get("homeAway"): c for c in comp.get("competitors", [])}
    if "home" not in cs or "away" not in cs:
        return None
    st = e.get("status", {})
    t = st.get("type", {})
    links = e.get("links") or []
    href = next((l["href"] for l in links if "summary" in (l.get("rel") or []) or "gamecast" in (l.get("rel") or [])), None)
    href = href or (links[0]["href"] if links else None)

    def team(c):
        tm = c.get("team", {})
        full, short = tm.get("displayName") or "?", tm.get("shortDisplayName") or ""
        kname = ko(full, short, tm.get("name"))
        return {"id": str(tm.get("id", "")), "name": kname, "full": kname, "abbr": kname, "score": c.get("score"),
                "logo": tm.get("logo") or ((tm.get("logos") or [{}])[0].get("href"))}
    start = dt.datetime.strptime(e["date"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=dt.timezone.utc).astimezone(KST)
    home, away = team(cs["home"]), team(cs["away"])
    abbr = {home["id"]: home["abbr"], away["id"]: away["abbr"]}
    plays = []   # 득점·카드 (축구)
    for d in comp.get("details") or []:
        ty = (d.get("type") or {}).get("text", "")
        if d.get("scoringPlay"):
            ic = "⚽"
        elif d.get("redCard"):
            ic = "🟥"
        elif d.get("yellowCard"):
            ic = "🟨"
        else:
            continue
        who = (d.get("athletesInvolved") or [{}])[0]
        plays.append({"ic": ic, "min": (d.get("clock") or {}).get("displayValue", ""),
                      "who": who.get("shortName") or who.get("displayName") or "", "full": who.get("displayName") or "", "team": abbr.get(str((d.get("team") or {}).get("id", "")), ""),
                      "own": "Own" in ty})
    return {"id": e["id"], "sport": sport, "league": lname, "order": order, "start": start,
            "state": t.get("state"), "sname": t.get("name"), "detail": t.get("shortDetail") or "",
            "clock": st.get("displayClock") or "", "period": st.get("period") or 0,
            "home": home, "away": away, "link": href, "plays": plays}


def load_events(days_utc):
    from concurrent.futures import ThreadPoolExecutor
    jobs = [(order, sport, code, lname, d) for order, (sport, code, lname) in enumerate(LEAGUES) for d in days_utc]

    def one(j):
        order, sport, code, lname, d = j
        return order, sport, lname, fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/{sport}/{code}/scoreboard?dates={d}")
    out = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for order, sport, lname, r in ex.map(one, jobs):
            for e in (r or {}).get("events", []):
                ev = parse_event(e, sport, lname, order)
                if ev:
                    out[ev["id"]] = ev
    try:
        for ev in load_kleague(days_utc):
            out[ev["id"]] = ev
    except Exception as e:
        print("K리그 읽기 오류:", type(e).__name__, e)
    try:                                        # 국내 농구·배구: API-SPORTS (스코어베이스는 접속을 막아서 뺐다)
        days = set()
        for d in days_utc:
            dd = dt.datetime.strptime(d, "%Y%m%d").date()
            days.update((dd, dd + dt.timedelta(days=1)))
        for ev in apisports.load(days, now()):
            out[ev["id"]] = ev
    except Exception as e:
        print("국내 농구·배구 읽기 오류:", type(e).__name__, e)
    return sorted(out.values(), key=lambda x: (x["start"], x["order"]))


# ---------------------------------------------------------------- 국내 리그: K리그 (공식 사이트 점수)
_post_cache = {}


def post_json(url, body, referer):
    key = url + json.dumps(body, sort_keys=True)
    c = _post_cache.get(key)
    if c and time.time() - c[0] < 50:
        return c[1]
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
                "User-Agent": "Mozilla/5.0", "Content-Type": "application/json", "Referer": referer})
            data = json.load(urllib.request.urlopen(req, timeout=20))
            _post_cache[key] = (time.time(), data)
            return data
        except Exception as e:
            if attempt == 2:
                print("국내 피드 오류:", url.split("//")[-1][:40], type(e).__name__)
                return None
            time.sleep(1.5)


def _kl_status(g):
    """K리그 경기 상태 -> (state, sname, clock)"""
    st = (g.get("gameStatus") or "").strip()
    if g.get("endYn") == "Y" or st == "FE":
        return "post", "STATUS_FINAL", ""
    if not st:
        return "pre", "STATUS_SCHEDULED", ""
    m = re.match(r"([12])S\s*(\d+)", st)
    if m:
        mins = int(m.group(2)) + (45 if m.group(1) == "2" else 0)
        return "in", "STATUS_IN_PROGRESS", f"{mins}'"
    if st.upper().startswith("HT") or "하프" in st:
        return "in", "STATUS_HALFTIME", "45'"
    return "in", "STATUS_IN_PROGRESS", ""


def load_kleague(days_utc):
    months = set()
    for d in days_utc:
        dd = dt.datetime.strptime(d, "%Y%m%d")
        for off in (-1, 0, 1):
            x = dd + dt.timedelta(days=off)
            months.add((x.year, x.month))
    out = {}
    for (y, mth) in sorted(months):
        for lg, lname, order in ((1, "K리그1", -2), (2, "K리그2", -1)):
            r = post_json("https://www.kleague.com/getScheduleList.do", {"leagueId": str(lg), "year": str(y), "month": f"{mth:02d}"},
                          "https://www.kleague.com/schedule.do")
            for g in ((r or {}).get("data") or {}).get("scheduleList") or []:
                try:
                    start = dt.datetime.strptime(f"{g['gameDate']} {g['gameTime']}", "%Y.%m.%d %H:%M").replace(tzinfo=KST)
                    state, sname, clock = _kl_status(g)

                    def team(code, name, goal):
                        return {"id": code, "name": name, "full": name, "abbr": name, "score": str(goal if goal is not None else 0),
                                "logo": f"https://www.kleague.com/assets/images/emblem/emblem_{code}.png"}
                    eid = f"KL{lg}-{g['gameId']}"
                    out[eid] = {"id": eid, "sport": "soccer", "league": lname, "order": order, "start": start, "state": state,
                                "sname": sname, "detail": "", "clock": clock, "period": 0,
                                "home": team(g["homeTeam"], g["homeTeamName"], g.get("homeGoal")),
                                "away": team(g["awayTeam"], g["awayTeamName"], g.get("awayGoal")), "link": None, "plays": []}
                except Exception:
                    continue
    return list(out.values())


# ---------------------------------------------------------------- 국내 리그: 농구(KBL·WKBL)·배구(V리그 남녀) — 스코어베이스 공개 페이지
SB_LEAGUES = {  # 스코어베이스 리그 코드 -> (종목, 표시 이름, 순서)
    "KBL": ("basketball", "KBL", 9), "WKBL": ("basketball", "WKBL", 10),
    "V_LEAGUE": ("volleyball", "V리그 남자", 11), "V_LEAGUE_W": ("volleyball", "V리그 여자", 12),
}
SB_STATE = {"live": ("in", "STATUS_IN_PROGRESS"), "finished": ("post", "STATUS_FINAL"), "scheduled": ("pre", "STATUS_SCHEDULED")}
_sb_cache = {}
_sb_block = {"until": 0}


def _sb_rows(sport, day, ttl):
    """scorebase.kr/scores 페이지 안의 경기 목록(row)을 꺼낸다. robots.txt 에서 /scores 는 허용되어 있다."""
    url = f"https://www.scorebase.kr/scores?sport={sport}&date={day}"
    c = _sb_cache.get(url)
    if c and time.time() - c[0] < ttl:
        return c[1]
    if time.time() < _sb_block["until"]:                 # 사이트가 막았으면(403) 한동안 요청하지 않는다
        return c[1] if c else []
    rows = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            s = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace")
            b = "".join(json.loads('"' + x + '"') for x in re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', s, flags=re.S))
            dec, rows = json.JSONDecoder(), []
            for m in re.finditer(r'"row":\{', b):
                rows.append(dec.raw_decode(b, m.end() - 1)[0])
            break
        except Exception as e:
            if getattr(e, "code", None) in (403, 429):
                _sb_block["until"] = time.time() + 3600
                print("스코어베이스 접속 차단(", e.code, ") — 1시간 쉼", flush=True)
                return c[1] if c else []
            if attempt == 1:
                print("스코어베이스 오류:", sport, day, type(e).__name__)
                return c[1] if c else []
            time.sleep(1.5)
    _sb_cache[url] = (time.time(), rows)
    return rows


def load_scorebase(days_utc):
    today = now().date()
    days = set()
    for d in days_utc:
        dd = dt.datetime.strptime(d, "%Y%m%d").date()
        days.update((dd, dd + dt.timedelta(days=1)))
    out = {}
    for day in sorted(days):
        ttl = 120 if abs((day - today).days) <= 0 else (600 if day > today else 1800)
        if day == today - dt.timedelta(days=1) and now().hour < 3:
            ttl = 120                                         # 자정 넘어 끝나는 경기
        for sport in ("basketball", "volleyball"):
            for r in _sb_rows(sport, f"{day:%Y-%m-%d}", ttl):
                lg = SB_LEAGUES.get(r.get("league"))
                stt = SB_STATE.get(r.get("status"))
                if not lg or not stt:                         # 다른 나라 리그, 취소·연기 경기는 뺀다
                    continue
                try:
                    hh, mm = map(int, (r.get("timeLabel") or "").split(":"))
                except ValueError:
                    continue
                start = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=KST)

                def team(t, sc):
                    nm = t.get("name") or "?"
                    return {"id": nm, "name": nm, "full": nm, "abbr": nm,
                            "score": "" if sc is None else str(sc), "logo": t.get("logo")}
                eid = "SB-" + (r.get("href") or str(r.get("id"))).rstrip("/").split("/")[-1]
                out[eid] = {"id": eid, "sport": lg[0], "league": lg[1], "order": lg[2], "start": start,
                            "state": stt[0], "sname": stt[1], "detail": "", "clock": "", "period": 0,
                            "label": (r.get("liveLabel") or "").strip(),
                            "home": team(r.get("home") or {}, r.get("homeScore")),
                            "away": team(r.get("away") or {}, r.get("awayScore")),
                            "link": None, "plays": []}   # 다른 사이트로 보내는 링크는 달지 않는다
    return list(out.values())


def utc_days(n, back=1, fwd=1):
    base = n.astimezone(dt.timezone.utc).date()
    return [(base + dt.timedelta(days=k)).strftime("%Y%m%d") for k in range(-back, fwd + 1)]


# ---------------------------------------------------------------- 그림 카드
def font(size, bold=False):
    if os.path.exists(FONT):
        return ImageFont.truetype(FONT, size, index=6 if bold else 2)
    # 리눅스(깃허브 실행): 노토 산스 CJK 한국어 (ttc 안 1번이 KR)
    f = NOTO_BOLD if bold else NOTO
    if not os.path.exists(f):   # 배포판마다 파일 이름이 조금 달라서, 있는 노토 CJK 파일을 찾아 씀
        import glob
        c = sorted(glob.glob("/usr/share/fonts/**/NotoSansCJK*.tt[cf]", recursive=True))
        f = next((x for x in c if ("Bold" in x) == bold), c[0] if c else f)
    return ImageFont.truetype(f, size, index=1)


def card_base(title, sub, rows_h):
    W = 1080
    H = 210 + rows_h + 70
    im = Image.new("RGB", (W, H), "#0b1f3f")
    px = im.load()
    top, bot_ = (11, 31, 63), (20, 62, 118)
    d = ImageDraw.Draw(im)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] + (bot_[i] - top[i]) * k) for i in range(3)))
    try:
        lg = Image.open(LOGO).convert("RGBA")
        lg.thumbnail((300, 110))
        im.paste(lg, (50, 45), lg)
    except Exception:
        d.text((50, 55), "황소TV", font=font(60, True), fill="white")
    d.text((W - 50, 52), title, font=font(54, True), fill="white", anchor="ra")
    d.text((W - 50, 122), sub, font=font(30), fill="#9fb6d9", anchor="ra")
    d.text((W // 2, H - 38), "bulltv24.com", font=font(28, True), fill="#7fa6e0", anchor="mm")
    return im, d, W


def get_logo(url, size):
    """팀 로고(ESPN 공개 이미지)를 한 번 받아 assets/logos 에 보관하고 정사각형 크기에 맞춰 돌려준다. 실패하면 None."""
    if not url:
        return None
    import hashlib
    d = os.path.join(HERE, "assets", "logos")
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, hashlib.md5(url.encode()).hexdigest()[:16] + ".png")
    try:
        if not os.path.exists(fp):
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            open(fp, "wb").write(urllib.request.urlopen(req, timeout=20).read())
        im = Image.open(fp).convert("RGBA")
        im.thumbnail((size, size))
        return im
    except Exception:
        return None


def paste_logo(im, url, x, cy, size, right=False):
    lg = get_logo(url, size)
    if lg is None:
        return 0
    x0 = x - lg.width if right else x
    im.paste(lg, (x0, cy - lg.height // 2), lg)
    return size + 14


def team_font(name, maxw):
    for s in (40, 36, 32, 28, 24):
        f = font(s, True)
        if f.getlength(name) <= maxw:
            return f
    return font(22, True)


def draw_name(d, x, cy, name, maxw, anchor):
    """팀 이름: 한 줄에 들어가면 그대로, 길면 공백에서 두 줄로 나누고, 그래도 길면 글자를 줄인다."""
    for size in (38, 34, 30, 26):
        f = font(size, True)
        if f.getlength(name) <= maxw:
            d.text((x, cy), name, font=f, fill="#13233f", anchor=anchor.replace("m", "m"))
            return
    parts = name.split(" ")
    for size in (32, 28, 24, 22):
        f = font(size, True)
        for k in range(1, len(parts)):
            l1, l2 = " ".join(parts[:k]), " ".join(parts[k:])
            if max(f.getlength(l1), f.getlength(l2)) <= maxw:
                d.text((x, cy - size * 0.62), l1, font=f, fill="#13233f", anchor=anchor)
                d.text((x, cy + size * 0.62), l2, font=f, fill="#13233f", anchor=anchor)
                return
    d.text((x, cy), name, font=font(20, True), fill="#13233f", anchor=anchor)


def select_results(evs, max_rows=10):
    """카드에 실제로 들어갈 경기를 리그 순서대로 고른다. (그림과 글의 경기 수를 같게 하려고 한 곳에서만 고른다)"""
    groups, shown = [], 0
    for lg in dict.fromkeys(e["league"] for e in evs):
        g = [e for e in evs if e["league"] == lg][:max(0, max_rows - shown)]
        if g:
            groups.append((lg, g))
            shown += len(g)
    return groups, shown


PER_CARD, MAX_CARDS = 10, 6   # 주말엔 30경기가 넘어 3장(30경기)으로는 뒤 리그가 잘렸다 -> 6장(60경기)


def paginate(evs, by_league=True):
    """카드 한 장에 10경기씩 나눈다 (최대 6장 = 60경기). 결과 카드는 리그끼리 모아서 나눈다."""
    if by_league:
        order = list(dict.fromkeys(e["league"] for e in evs))
        evs = sorted(evs, key=lambda e: order.index(e["league"]))
    evs = evs[:PER_CARD * MAX_CARDS]
    pages = max(1, -(-len(evs) // PER_CARD))
    per = -(-len(evs) // pages)                          # 고르게 나눈다 (예: 23경기 -> 8 / 8 / 7)
    return [evs[i:i + per] for i in range(0, len(evs), per)]


def results_caption(evs, head="🏁 <b>지난 경기 결과</b>"):
    pages = paginate(evs)
    shown = sum(len(p) for p in pages)
    extra = f"\n(나머지 {len(evs) - shown}경기는 생략)" if len(evs) > shown else ""
    if shown == 1:
        return f"{head}\n경기 결과를 확인하세요 👇"
    where = "한 장에" if len(pages) == 1 else f"{len(pages)}장에"
    return f"{head}\n총 {shown}경기 결과를 {where} 모았어요 👇{extra}"


def results_cards(evs, day, title="지난 경기 결과"):
    pages = paginate(evs)
    if len(pages) > 1:
        rows = -(-max(len(p) for p in pages) // 2)
        imgs = [png(render_results_wide(p, day, title, (i + 1, len(pages)), rows)) for i, p in enumerate(pages)]
    else:
        imgs = [png(render_results(pages[0], day, title))]
    return imgs, \
        [e["id"] for p in pages for e in p]


def render_results(evs, day, title="지난 경기 결과", page=None):
    groups, _ = select_results(evs, PER_CARD)
    rows = sum(len(g[1]) for g in groups)
    pg = f"  ({page[0]}/{page[1]})" if page else ""
    im, d, W = card_base(title, f"{day.month}월 {day.day}일 ({WEEK[day.weekday()]}){pg}", rows * 122 + len(groups) * 70)
    y = 210
    for lg, grp in groups:
        d.rounded_rectangle([50, y + 8, 50 + font(30, True).getlength(lg) + 40, y + 56], 22, fill="#e7b73c")
        d.text((70, y + 32), lg, font=font(30, True), fill="#101a2b", anchor="lm")
        y += 70
        for e in grp:
            d.rounded_rectangle([50, y, W - 50, y + 108], 24, fill="#f3f6fb")
            lw = paste_logo(im, e["away"]["logo"], 80, y + 54, 64)
            draw_name(d, 80 + lw, y + 54, e["away"]["name"], 235, "lm")
            rw = paste_logo(im, e["home"]["logo"], W - 80, y + 54, 64, right=True)
            draw_name(d, W - 80 - rw, y + 54, e["home"]["name"], 235, "rm")
            d.text((W // 2, y + 54), f"{e['away']['score']}  -  {e['home']['score']}", font=font(44, True), fill="#0b2a5e", anchor="mm")
            y += 122
    return im


def render_schedule(evs, n, page=None):
    evs = evs[:PER_CARD]
    pg = f"  ({page[0]}/{page[1]})" if page else ""
    im, d, W = card_base("오늘의 중계 편성표", f"{n.month}월 {n.day}일 ({WEEK[n.weekday()]}) 17시 ~ 내일 07시{pg}", len(evs) * 122 + 10)
    y = 210
    for e in evs:
        d.rounded_rectangle([50, y, W - 50, y + 108], 24, fill="#f3f6fb")
        d.text((80, y + 42), f"{e['start']:%H:%M}", font=font(46, True), fill="#0b2a5e", anchor="lm")
        d.text((82, y + 84), e["league"], font=font(24, True), fill="#b9871a", anchor="lm")
        lw = paste_logo(im, e["away"]["logo"], 270, y + 54, 56)
        d.text((270 + lw, y + 54), e["away"]["name"], font=team_font(e["away"]["name"], 235), fill="#13233f", anchor="lm")
        d.text((W // 2 + 135, y + 54), "vs", font=font(28, True), fill="#7a8aa8", anchor="mm")
        rw = paste_logo(im, e["home"]["logo"], W - 80, y + 54, 56, right=True)
        d.text((W - 80 - rw, y + 54), e["home"]["name"], font=team_font(e["home"]["name"], 235), fill="#13233f", anchor="rm")
        y += 122
    return im


# ---------------------------------------------------------------- 묶음(앨범)용 가로 카드: 5줄 × 2칸, 모든 장이 같은 크기
# 세로로 긴 그림을 여러 장 묶으면 텔레그램이 미리보기에서 잘라 보여 준다. 가로로 넓은 그림은 한 장씩 위아래로 쌓여 잘리지 않는다.
CW, CH = 735, 112


def card_base_wide(title, sub, rows=5):
    W, H = 1600, 170 + rows * 126 + 60
    im = Image.new("RGB", (W, H), "#0b1f3f")
    d = ImageDraw.Draw(im)
    top, bot_ = (11, 31, 63), (20, 62, 118)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] + (bot_[i] - top[i]) * k) for i in range(3)))
    try:
        lg = Image.open(LOGO).convert("RGBA")
        lg.thumbnail((260, 95))
        im.paste(lg, (50, 38), lg)
    except Exception:
        d.text((50, 50), "황소TV", font=font(54, True), fill="white")
    d.text((W - 50, 42), title, font=font(50, True), fill="white", anchor="ra")
    d.text((W - 50, 108), sub, font=font(27), fill="#9fb6d9", anchor="ra")
    d.text((W // 2, H - 32), "bulltv24.com", font=font(26, True), fill="#7fa6e0", anchor="mm")
    return im, d, W


def _cell(i, rows=5):
    return 50 + (i // rows) * (CW + 30), 170 + (i % rows) * 126


def _fit(d, text, maxw, sizes=(30, 27, 24, 21, 18)):
    for sz in sizes:
        f = font(sz, True)
        if f.getlength(text) <= maxw:
            return f
    return font(sizes[-1], True)


def render_schedule_wide(evs, n, page=None, rows=5):
    pg = f"  ({page[0]}/{page[1]})" if page else ""
    im, d, W = card_base_wide("오늘의 중계 편성표", f"{n.month}월 {n.day}일 ({WEEK[n.weekday()]}) 17시 ~ 내일 07시{pg}", rows)
    for i, e in enumerate(evs[:PER_CARD]):
        x, y = _cell(i, rows)
        cy = y + CH // 2
        d.rounded_rectangle([x, y, x + CW, y + CH], 22, fill="#f3f6fb")
        d.text((x + 22, y + 40), f"{e['start']:%H:%M}", font=font(38, True), fill="#0b2a5e", anchor="lm")
        d.text((x + 24, y + 82), e["league"], font=font(20, True), fill="#b9871a", anchor="lm")
        lw = paste_logo(im, e["away"]["logo"], x + 160, cy, 44)
        d.text((x + 160 + lw, cy), e["away"]["name"], font=_fit(d, e["away"]["name"], 190 - lw + 44), fill="#13233f", anchor="lm")
        d.text((x + 445, cy), "vs", font=font(24, True), fill="#7a8aa8", anchor="mm")
        rw = paste_logo(im, e["home"]["logo"], x + CW - 18, cy, 44, right=True)
        d.text((x + CW - 18 - rw, cy), e["home"]["name"], font=_fit(d, e["home"]["name"], 200), fill="#13233f", anchor="rm")
    return im


def render_results_wide(evs, day, title="지난 경기 결과", page=None, rows=5):
    pg = f"  ({page[0]}/{page[1]})" if page else ""
    im, d, W = card_base_wide(title, f"{day.month}월 {day.day}일 ({WEEK[day.weekday()]}){pg}", rows)
    for i, e in enumerate(evs[:PER_CARD]):
        x, y = _cell(i, rows)
        cy = y + CH // 2 + 10
        d.rounded_rectangle([x, y, x + CW, y + CH], 22, fill="#f3f6fb")
        d.text((x + 22, y + 20), e["league"], font=font(19, True), fill="#b9871a", anchor="lm")
        lw = paste_logo(im, e["away"]["logo"], x + 20, cy, 46)
        d.text((x + 20 + lw, cy), e["away"]["name"], font=_fit(d, e["away"]["name"], 215), fill="#13233f", anchor="lm")
        rw = paste_logo(im, e["home"]["logo"], x + CW - 18, cy, 46, right=True)
        d.text((x + CW - 18 - rw, cy), e["home"]["name"], font=_fit(d, e["home"]["name"], 215), fill="#13233f", anchor="rm")
        d.text((x + CW // 2, cy), f"{e['away']['score']} - {e['home']['score']}", font=font(36, True), fill="#0b2a5e", anchor="mm")
    return im


def png(im):
    b = io.BytesIO()
    im.save(b, "JPEG", quality=92)
    return b.getvalue()


# ---------------------------------------------------------------- 글 모양
def esc(s):
    return html.escape(str(s), quote=False)


def wpad(t, w, right=False):
    """한글(2칸)을 감안해 칸 수 w 에 맞춰 채운다."""
    cur = sum(2 if ord(c) > 0x2E80 else 1 for c in t)
    sp = " " * max(0, w - cur)
    return sp + t if right else t + sp


def score_line(ev):
    h, a = ev["home"], ev["away"]
    return f"{wpad(a['abbr'], 16)}{a['score'] or '-':>2} - {h['score'] or '-':<2}{wpad(h['abbr'], 16, True)}"


def last_results_boundary(n):
    """가장 최근에 지나간 아침 7시 (결과 그림은 반복의 맨 앞에서 올라가므로 7시가 지나면 이미 올라간 것으로 본다)."""
    b = n.replace(hour=7, minute=0, second=0, microsecond=0)
    return b if n >= b else b - dt.timedelta(days=1)


def results_events(n):
    end = n.replace(hour=7, minute=0, second=0, microsecond=0)
    evs = [e for e in load_events(utc_days(n)) if e["state"] == "post" and end - dt.timedelta(hours=24) <= e["start"] < end]
    return evs, end - dt.timedelta(days=1)


def schedule_events(n):
    start = n.replace(hour=17, minute=0, second=0, microsecond=0)
    return [e for e in load_events(utc_days(n)) if start <= e["start"] < start + dt.timedelta(hours=14) and e["state"] != "post"]


def poll_pick(n):
    start = n.replace(hour=12, minute=0, second=0, microsecond=0)
    evs = [e for e in load_events(utc_days(n)) if e["state"] == "pre" and start <= e["start"] < start + dt.timedelta(hours=24)]
    if not evs:
        return None
    evs.sort(key=lambda e: (e["order"], e["start"]))
    return evs[0]


def bar(frac):
    k = max(0, min(10, round(frac * 10)))
    return "●" * k + "○" * (10 - k)   # ▰▱ 는 일부 기기 글꼴에 없어 네모(□)로 깨진다


def live_info(ev):
    """(상태 문구 또는 None=LIVE, 진행 비율, 시간 문구)"""
    s, name = ev["state"], ev["sname"]
    if s == "pre":
        return f"⏳ 킥오프 {ev['start']:%H:%M} 한국시간", 0.0, ""
    if s == "post":
        return "🏁 종료", 1.0, ""
    if name == "STATUS_HALFTIME":
        return "⏸️ 하프타임", 0.5, "하프타임"
    if ev["id"].startswith(("SB-", "AS-")):                       # 국내 농구·배구: 스코어베이스 진행 문구 그대로 (예: 2세트 13-12, 3쿼터 05:21)
        label = ev.get("label") or ""
        m = re.match(r"(\d+)\s*(세트|쿼터|Q)", label)
        k = int(m.group(1)) if m else 1
        if ev["sport"] == "volleyball":
            return None, min((k - 0.5) / 5, 1.0), label
        return None, min((k - 0.5) / 4, 1.0), label
    if ev["sport"] == "soccer":
        m = re.match(r"(\d+)", ev["clock"] or "")
        mins = int(m.group(1)) if m else 0
        return None, min(mins / 90, 1.0), f"{mins}'"
    if ev["sport"] == "basketball":
        m = re.match(r"(\d+):(\d+)", ev["clock"] or "")
        left = int(m.group(1)) * 60 + int(m.group(2)) if m else 0
        p = ev["period"] or 1
        elapsed = (p - 1) * 720 + (720 - left) if p <= 4 else 2880
        return None, min(elapsed / 2880, 1.0), (f"{p}쿼터 {ev['clock']}" if p <= 4 else f"연장 {ev['clock']}").strip()
    inn = ev["period"] or 1
    det = (ev["detail"] or "").replace("Top", "초").replace("Bot", "말").replace("Mid", "").replace("End", "").strip()
    det = re.sub(r"(\d+)(st|nd|rd|th)", r"\1회", det)
    return None, min(inn / 9, 1.0), det



# ---------------------------------------------------------------- 선수 한글 이름
PLAYER_FILE = os.path.join(HERE, "player_ko.json")
try:
    _PL = json.load(open(PLAYER_FILE, encoding="utf-8"))
except Exception:
    _PL = {}
_lookups = {"n": 0}


def _fold(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def _web(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "hwangso-sports/1.0 (football score bot)"})
        return json.load(urllib.request.urlopen(req, timeout=15))
    except Exception:
        return {}


def _lookup_ko(full):
    import urllib.parse
    for name in dict.fromkeys([full, _fold(full)]):
        r = _web("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "wbsearchentities", "search": name, "language": "en", "type": "item", "limit": 6, "format": "json"}))
        ids = [x["id"] for x in r.get("search", [])]
        if ids:
            r = _web("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(
                {"action": "wbgetentities", "ids": "|".join(ids), "props": "labels|claims", "languages": "ko", "format": "json"}))
            for i in ids:
                en = r.get("entities", {}).get(i, {})
                occ = [c["mainsnak"]["datavalue"]["value"]["id"] for c in en.get("claims", {}).get("P106", []) if "datavalue" in c["mainsnak"]]
                ko_label = en.get("labels", {}).get("ko", {}).get("value")
                if "Q937857" in occ and ko_label:
                    return ko_label
        r = _web("https://ko.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "list": "search", "srsearch": f'"{name}" 축구 선수', "srlimit": 3, "format": "json"}))
        last = _fold(full).split()[-1].lower()
        for it in r.get("query", {}).get("search", []):
            snip = re.sub(r"<[^>]+>", "", it.get("snippet", ""))
            if last in _fold(it["title"] + snip).lower() and re.search(r"[가-힣]", it["title"]) and "(" not in it["title"]:
                return it["title"]
    return None


def player_name(full, short):
    """선수 이름을 한글로. 처음 보는 이름은 한 번만 찾아서 player_ko.json 에 저장한다(못 찾으면 영어 그대로)."""
    if not full:
        return short
    if full in _PL:
        return _PL[full] or short
    if _lookups["n"] >= 8:                       # 한 번의 갱신에서 너무 오래 걸리지 않게
        return short
    _lookups["n"] += 1
    ko_name = _lookup_ko(full) or machine_ko(full)
    if ko_name and len(ko_name.split()) >= 3:      # '루이스 알베르토 수아레스' 처럼 본명이 길면 앞뒤만 쓴다
        parts = ko_name.split()
        ko_name = parts[0] + " " + parts[-1]
    _PL[full] = ko_name
    try:
        json.dump(_PL, open(PLAYER_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    except Exception:
        pass
    return ko_name or short


_BOLD = str.maketrans("0123456789", "\U0001d7ec\U0001d7ed\U0001d7ee\U0001d7ef\U0001d7f0\U0001d7f1\U0001d7f2\U0001d7f3\U0001d7f4\U0001d7f5")


def big(n):
    """점수를 굵게. 특수 굵은 숫자(𝟴𝟱)는 일부 기기에서 네모로 깨져서 일반 숫자 + 굵게(<b>)로 쓴다."""
    return f"<b>{n if n not in (None, '') else '-'}</b>"


def match_line(e):
    a, h = e["away"], e["home"]
    return f"<b>{esc(a['name'])}</b>   {big(a['score'])} : {big(h['score'])}   <b>{esc(h['name'])}</b>"


def _soccer_label(label):
    """축구 진행 시간: 23' -> 전반 23', 67' -> 후반 67'"""
    m = re.match(r"(\d+)", label or "")
    if not m:
        return label
    return ("전반 " if int(m.group(1)) <= 45 else "후반 ") + label


def card_live(evs, tick, final=False):
    _lookups["n"] = 0
    blink = "🔴" if tick % 2 == 0 else "⭕️"
    day = min(e["start"] for e in evs) if evs else now()                 # 제목에 경기 날짜
    dtxt = f"{day.month}월 {day.day}일 ({WEEK[day.weekday()]})"
    sp = {e["sport"] for e in evs}
    one = next(iter(sp)) if len(sp) == 1 else None
    kind = f"{ICON[one]} {SPORT_KO[one]}" if one else "🏟 스포츠"
    n_in = sum(1 for e in evs if e["state"] == "in")
    n_pre = sum(1 for e in evs if e["state"] == "pre")
    n_post = sum(1 for e in evs if e["state"] == "post")
    if final:
        out = [f"🏁 <b>황소TV {kind} · 경기 종료</b>", f"📅 {dtxt} · {len(evs)}경기 결과"]
    else:
        cnt = " · ".join(x for x in (f"진행 {n_in}" if n_in else "", f"예정 {n_pre}" if n_pre else "", f"종료 {n_post}" if n_post else "") if x)
        out = [f"{blink} <b>황소TV {kind} LIVE</b> 🔥🔥", f"📅 {dtxt} · {cnt}"]
    # 리그별로 묶어서 리그 이름은 한 번만
    groups = {}
    for e in evs:
        groups.setdefault(e["league"], []).append(e)
    for league, ges in groups.items():
        out.append("")
        out.append(f"🏆 <b>{esc(league)}</b>")
        for e in ges:
            status, frac, label = live_info(e)
            a, h = e["away"], e["home"]
            sa = a["score"] if a["score"] not in (None, "") else "-"
            sh = h["score"] if h["score"] not in (None, "") else "-"
            if e["state"] == "pre":
                sa = sh = " "
            win_a = e["state"] == "post" and str(sa).isdigit() and str(sh).isdigit() and int(sa) > int(sh)
            win_h = e["state"] == "post" and str(sa).isdigit() and str(sh).isdigit() and int(sh) > int(sa)
            ta = ("👑 " if win_a else "") + f"<b>{esc(a['name'])}</b>"
            th = f"<b>{esc(h['name'])}</b>" + (" 👑" if win_h else "")
            q = [f"{ta}  <code> {sa} : {sh} </code>  {th}"]
            if e["state"] == "in":
                if e["sport"] == "soccer" and label and "하프" not in label:
                    label = _soccer_label(label)
                if status:                                   # 하프타임 등
                    q.append(f"{esc(status)}  {bar(frac)}")
                else:
                    q.append(f"{blink} {esc(label)}  {bar(frac)}")
            elif e["state"] == "pre":
                q.append(f"⏳ {e['start']:%H:%M} 시작 예정")
            else:
                q.append("🏁 경기 종료")
            if e.get("lines"):                               # 국내 농구 쿼터별 · 배구 세트별 점수 (원정-홈)
                ln, k = e["lines"], (4 if e["sport"] == "basketball" else 3)
                q.append("📊 " + " · ".join(esc(x) for x in ln[:k]))
                if len(ln) > k:
                    q.append("　 " + " · ".join(esc(x) for x in ln[k:]))
            for p in e["plays"]:                             # 득점은 전부, 카드는 퇴장만
                if p["ic"] == "🟨":
                    continue
                nm = player_name(p.get("full"), p["who"])
                who = f" {esc(nm)}" if nm else ""
                tag = f" · {esc(p['team'])}{' (자책)' if p.get('own') else ''}" if p["team"] else ""
                q.append(f"{p['ic']} {esc(p['min'])}{who}{tag}")
            out.append("<blockquote>" + "\n".join(q) + "</blockquote>")
    out.append("")
    out.append(f"✅ 모든 경기 종료 · {now():%H:%M} 기준" if final else f"⚡ {now():%H:%M} 업데이트 · 실시간 자동 갱신")
    return "\n".join(out)


PREMIUM_QUEUE = os.path.join(HERE, "premium_queue.json")
# premium_on 파일이 있을 때만 켠다 (편집기 서비스가 꺼져 있으면 라이브 글이 안 고쳐지므로)
PREMIUM = os.path.exists(os.path.join(HERE, "premium_on")) and os.path.exists(os.path.join(HERE, "premium_emoji.json"))


def premium_edit(mid, text, final=False):
    """주인 계정(premium_editor.py)이 이 글에 프리미엄 이모지를 입혀 고치도록 적어 둔다."""
    if DRY or not PREMIUM:
        return
    try:
        q = json.load(open(PREMIUM_QUEUE, encoding="utf-8"))
    except Exception:
        q = {}
    q[str(mid)] = {"text": text, "t": time.time(), "final": final}
    tmp = PREMIUM_QUEUE + ".tmp"
    json.dump(q, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, PREMIUM_QUEUE)


def card_end(ev):
    link = f'\n\n▶️ <a href="{esc(ev["link"])}">하이라이트·경기 기록 보기</a>' if ev.get("link") else ""
    return (f"🎬 <b>HIGHLIGHT</b> · 경기 종료\n{ICON[ev['sport']]} {esc(ev['league'])}\n"
            f"{match_line(ev)}{link}")


# ---------------------------------------------------------------- 전송
def send(text, markup=BUTTONS, **kw):
    if DRY:
        print("---- 글 ----\n" + re.sub(r"<[^>]+>", "", html.unescape(text)))
        return {"ok": True, "result": {"message_id": 0}}
    extra = {"reply_markup": markup} if markup else {}
    r = bot.api("sendMessage", chat_id=TARGET, text=text, parse_mode="HTML", **extra, **kw)
    if not r.get("ok"):
        print("전송 실패:", r.get("description"))
    return r


def send_photo(img_bytes, caption, name, markup=None):
    if DRY:
        open(f"/tmp/hw_sports_{name}.jpg", "wb").write(img_bytes)
        print(f"---- 그림 /tmp/hw_sports_{name}.jpg ----\n" + re.sub(r"<[^>]+>", "", html.unescape(caption)))
        return {"ok": True}
    bd = uuid.uuid4().hex
    fields = {"chat_id": str(TARGET), "caption": caption, "parse_mode": "HTML"}
    if markup is not False:                      # False = 버튼 없이
        fields["reply_markup"] = json.dumps(markup or BUTTONS)
    body = b""
    for k, v in fields.items():
        body += f'--{bd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    body += (f'--{bd}\r\nContent-Disposition: form-data; name="photo"; filename="{name}.jpg"\r\n'
             f"Content-Type: image/jpeg\r\n\r\n").encode() + img_bytes + f"\r\n--{bd}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{bot.TOKEN}/sendPhoto", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={bd}"})
    for attempt in range(3):
        try:
            r = json.load(urllib.request.urlopen(req, timeout=60))
            break
        except urllib.error.HTTPError as e:
            r = json.load(e)
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)
    if not r.get("ok"):
        print("그림 전송 실패:", r.get("description"))
    return r


def send_cards(images, caption, name, markup=None):
    """그림을 한 장씩 따로 올린다. 묶음(앨범)으로 보내면 아이폰이 미리보기에서 그림을 잘라 보여 주기 때문.
    글과 버튼은 마지막 그림에만 단다 (그래서 따로 버튼 글이 필요 없다)."""
    r = {"ok": True}
    for i, b in enumerate(images):
        last = i == len(images) - 1
        r = send_photo(b, caption if last else "", f"{name}_{i + 1}" if len(images) > 1 else name,
                       markup if last else False)
        if not r.get("ok"):
            return r
        if not last:
            time.sleep(1.2)
    return r


# ---------------------------------------------------------------- 확정 라인업 알림 (예상 라인업은 제외)
LINEUP_URL = "https://bulltv24.com/lineups/"
LINEUP_BUTTONS = {"inline_keyboard": [[{"text": "📋 황소티비 라인업 보러가기", "url": LINEUP_URL}],
                                      [{"text": "🔥 황소티비 바로가기", "url": SITE}, {"text": "🎁 이벤트 문의", "url": SUPPORT}]]}
LEAGUE_CODE = {lname: code for sport, code, lname in LEAGUES if sport == "soccer"}


SITE_LINEUP_FEED = "https://bulltv24.com/api/lineups/projections.json"


def site_lineup_url(ev):
    """황소티비 라인업 페이지에서 그 경기 화면으로 바로 가는 주소. 사이트 자료에 그 경기가 없으면 라인업 목록 주소."""
    import urllib.parse
    r = fetch_json(SITE_LINEUP_FEED)
    for it in (r or {}).get("items", []):
        if str(it.get("espnEventId") or "") != str(ev["id"]):
            continue
        try:
            ko = dt.datetime.strptime(it["kickoff"].replace("Z", "").split(".")[0], "%Y-%m-%dT%H:%M:%S")
            iso = ko.strftime("%Y-%m-%dT%H:%M:%S.000Z")                      # 사이트(자바스크립트)의 toISOString 모양
            ident = json.dumps([it["league"], iso, str(it["teams"]["home"]).strip(), str(it["teams"]["away"]).strip()],
                               separators=(",", ":"), ensure_ascii=False)
            return LINEUP_URL + "?" + urllib.parse.urlencode({"match": ident})
        except Exception:
            break
    return LINEUP_URL


def lineup_buttons(ev):
    return {"inline_keyboard": [[{"text": "📋 이 경기 라인업 보러가기", "url": site_lineup_url(ev)}],
                                [{"text": "🔥 황소티비 바로가기", "url": SITE}, {"text": "🎁 이벤트 문의", "url": SUPPORT}]]}


def confirmed_lineup(ev):
    """ESPN 이 공식 선발 명단을 내놓았을 때만 {home:{formation,n}, away:{...}} 반환 (아직이면 None). 예상 라인업은 주지 않는다."""
    code = LEAGUE_CODE.get(ev["league"])
    if not code or ev["id"].startswith("KL"):
        return None
    r = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/summary?event={ev['id']}")
    out = {}
    for x in (r or {}).get("rosters") or []:
        n = sum(1 for p in x.get("roster", []) if p.get("starter"))
        out[x.get("homeAway")] = {"formation": x.get("formation") or "", "n": n}
    if len(out) == 2 and all(v["n"] >= 11 for v in out.values()):
        return out
    return None


def render_lineup(ev, info):
    im, d, W = card_base("확정 라인업 공개", f"{ev['league']} · {ev['start'].month}월 {ev['start'].day}일 ({WEEK[ev['start'].weekday()]})", 430)
    d.rounded_rectangle([50, 210, W - 50, 640], 28, fill="#f3f6fb")
    for side, cx, tag in (("home", 270, "홈"), ("away", W - 270, "원정")):
        t = ev[side]
        lg = get_logo(t.get("logo"), 150)
        if lg is not None:
            im.paste(lg, (cx - lg.width // 2, 245 + (150 - lg.height) // 2), lg)
        draw_name(d, cx, 450, t["name"], 380, "mm")
        fm = info[side]["formation"]
        label = f"{tag}  {fm}".strip() if fm else tag
        w = font(30, True).getlength(label) + 44
        d.rounded_rectangle([cx - w / 2, 505, cx + w / 2, 560], 26, fill="#e7b73c")
        d.text((cx, 533), label, font=font(30, True), fill="#101a2b", anchor="mm")
    d.text((W // 2, 345), "VS", font=font(52, True), fill="#7a8aa8", anchor="mm")
    d.text((W // 2, 420), f"{ev['start']:%H:%M}", font=font(46, True), fill="#0b2a5e", anchor="mm")
    d.text((W // 2, 468), "킥오프 (한국시간)", font=font(24), fill="#5b6b88", anchor="mm")
    return im


ALERT_CHAT = os.environ.get("SPORTS_ALERT_CHAT", "-1005642868362")    # 운영 알림 (황소티비 발송 테스트 채널)


def audit(st, n):
    """누락 점검: (1) 확정 라인업이 있었는데 알림을 못 올린 경기 (2) 진행됐는데 실시간 글에 안 들어간 경기
    (3) 끝난 지 8시간이 넘었는데 결과 카드에 안 들어간 경기. 새로 찾은 것만 운영 채널로 알린다."""
    last = st.get("audit_at", 0)
    if time.time() - last < 1800:
        return
    st["audit_at"] = time.time()
    alerted = set(st.get("alerted", []))
    seen, carded, lined = set(st.get("live_seen", [])), set(st.get("carded", [])), set(st.get("lineup", {}))
    found = []
    for ev in load_events(utc_days(n, 1, 0)):
        if not (n - dt.timedelta(hours=26) <= ev["start"] <= n):
            continue
        name = f"{ev['league']} {ev['home']['name']} vs {ev['away']['name']} ({ev['start']:%m/%d %H:%M})"
        if ev["sport"] == "soccer" and not ev["id"].startswith("KL") and ev["id"] not in lined and n > ev["start"] + dt.timedelta(minutes=15):
            if confirmed_lineup(ev):
                found.append(("lineup", ev["id"], "확정 라인업 알림 누락 · " + name))
        if ev["state"] in ("in", "post") and ev["id"] not in seen and n - ev["start"] < dt.timedelta(hours=6) and ev["state"] != "pre":
            found.append(("live", ev["id"], "실시간 점수 글 누락 · " + name))
        if ev["state"] == "post" and ev["id"] not in carded and ev["start"] < last_results_boundary(n) and n - ev["start"] > dt.timedelta(hours=8):
            found.append(("result", ev["id"], "결과 카드 누락 · " + name))
    new = [f for f in found if f"{f[0]}:{f[1]}" not in alerted]
    for kind, eid, msg in new:
        print("누락 감지:", msg, flush=True)
    if new and not DRY:
        lines = "\n".join("• " + esc(m) for _, _, m in new[:20])
        more = f"\n…외 {len(new) - 20}건" if len(new) > 20 else ""
        bot.api("sendMessage", chat_id=ALERT_CHAT, parse_mode="HTML", disable_web_page_preview=True,
                text=f"⚠️ <b>스포츠 자동 게시 누락 점검</b> ({n:%m/%d %H:%M})\n{lines}{more}")
    st["alerted"] = (list(alerted) + [f"{k}:{i}" for k, i, _ in new])[-800:]
    save_state(st)


def render_lineup_multi(evs, infos):
    """킥오프가 같은 여러 경기의 확정 라인업을 한 장에: 줄마다 홈 로고·이름·포메이션 vs 원정."""
    k = evs[0]["start"]
    im, d, W = card_base("확정 라인업 공개", f"{k.month}월 {k.day}일 ({WEEK[k.weekday()]}) {k:%H:%M} 킥오프", len(evs) * 150)
    for i, ev in enumerate(evs):
        y = 205 + i * 150
        cy = y + 64
        d.rounded_rectangle([50, y, W - 50, y + 128], 26, fill="#f3f6fb")
        d.text((W // 2, y + 22), ev["league"], font=font(22, True), fill="#b9871a", anchor="mm")
        d.text((W // 2, cy + 8), "vs", font=font(30, True), fill="#7a8aa8", anchor="mm")
        for side, right in (("home", False), ("away", True)):
            t = ev[side]
            fm = infos[ev["id"]][side]["formation"]
            if right:
                lw = paste_logo(im, t["logo"], W - 75, cy, 60, right=True)
                d.text((W - 75 - lw - 6, cy - 14), t["name"], font=_fit(d, t["name"], 300, (34, 30, 27, 24, 21)), fill="#13233f", anchor="rm")
                if fm:
                    d.text((W - 75 - lw - 6, cy + 26), fm, font=font(24, True), fill="#5b6b88", anchor="rm")
            else:
                lw = paste_logo(im, t["logo"], 75, cy, 60)
                d.text((75 + lw + 6, cy - 14), t["name"], font=_fit(d, t["name"], 300, (34, 30, 27, 24, 21)), fill="#13233f", anchor="lm")
                if fm:
                    d.text((75 + lw + 6, cy + 26), fm, font=font(24, True), fill="#5b6b88", anchor="lm")
    return im


def lineup_cycle(st, n):
    """킥오프 2시간 전부터 확정 라인업이 뜬 경기를 찾아 알림 글을 올린다 (경기마다 한 번).
    킥오프 시각이 같은 경기들은 한 글로 묶는다: 같은 시각 경기가 모두 뜨거나 킥오프 50분 전이 되면 그때까지 뜬 경기를 함께 올린다."""
    done = st.setdefault("lineup", {})
    groups = {}
    for ev in load_events(utc_days(n, 0, 1)):
        if ev["sport"] != "soccer" or ev["state"] == "post" or ev["id"] in done or ev["id"].startswith("KL"):
            continue
        if not (ev["start"] - dt.timedelta(minutes=120) <= n < ev["start"] + dt.timedelta(minutes=15)):
            continue
        groups.setdefault(ev["start"], []).append(ev)
    for start, evs in sorted(groups.items()):
        infos = {}
        for ev in evs:
            info = confirmed_lineup(ev)
            if info:
                infos[ev["id"]] = info
        ready = [ev for ev in evs if ev["id"] in infos]
        if not ready:
            continue
        if len(ready) < len(evs) and n < start - dt.timedelta(minutes=50):
            continue                                             # 같은 시각 다른 경기 라인업을 조금 더 기다린다
        ready = ready[:8]
        if len(ready) == 1:
            ev = ready[0]
            cap = (f"📋 <b>확정 라인업이 떴어요!</b>\n{ICON['soccer']} {esc(ev['league'])} · {esc(ev['home']['name'])} vs {esc(ev['away']['name'])}\n"
                   f"킥오프 {ev['start']:%H:%M} (한국시간)\n황소티비 라인업 페이지에서 이 경기 라인업을 확인하세요 👇")
            img, markup = render_lineup(ev, infos[ev["id"]]), lineup_buttons(ev)
        else:
            lines = "\n".join(f"{ICON['soccer']} {esc(e['league'])} · {esc(e['home']['name'])} vs {esc(e['away']['name'])}" for e in ready)
            cap = (f"📋 <b>확정 라인업이 떴어요!</b> ({len(ready)}경기)\n{lines}\n"
                   f"킥오프 {start:%H:%M} (한국시간)\n아래 버튼으로 경기별 라인업을 확인하세요 👇")
            rows = [[{"text": f"📋 {e['home']['name']} vs {e['away']['name']}"[:60], "url": site_lineup_url(e)}] for e in ready]
            rows.append([{"text": "🔥 황소티비 바로가기", "url": SITE}, {"text": "🎁 이벤트 문의", "url": SUPPORT}])
            img, markup = render_lineup_multi(ready, infos), {"inline_keyboard": rows}
        if send_photo(png(img), cap, f"lineup_{ready[0]['id']}", markup=markup).get("ok"):
            for ev in ready:
                done[ev["id"]] = 1
            if len(done) > 300:
                st["lineup"] = dict(list(done.items())[-150:])
            save_state(st)
            time.sleep(2)



def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {"done": {}, "live": None}


def save_state(st):
    if not DRY:
        json.dump(st, open(STATE, "w"), ensure_ascii=False)


def slot_due(n, hour, st, key):
    t = n.replace(hour=hour, minute=0, second=0, microsecond=0)
    k = f"{n:%Y-%m-%d}:{key}"
    return (FORCE or (t <= n < t + dt.timedelta(minutes=30))) and (FORCE or k not in st["done"]), k


LIVE_CAP = 6


def cycle(st):
    n = now()
    # 1) 하루 세 번 정해진 시각의 글
    due, k = slot_due(n, 7, st, "result")
    if due:
        evs, day = results_events(n)
        carded = set(st.get("carded", []))
        evs = [e for e in evs if e["id"] not in carded]      # 경기 종료 때 이미 결과 카드로 나간 경기는 다시 올리지 않는다
        if evs:
            t = ([e for e in evs if e["sport"] == "soccer"] or evs)[0]
            head = (f"🏁 <b>지난 경기 결과</b> — {esc(t['away']['full'])} {esc(t['away']['score'])}–{esc(t['home']['score'])} {esc(t['home']['full'])}")
            imgs, ids = results_cards(evs, day)
            if send_cards(imgs, results_caption(evs, head), "result").get("ok"):
                st["carded"] = (list(carded) + ids)[-400:]
                st["done"][k] = 1
                save_state(st)
        else:
            st["done"][k] = 1                                 # 새로 올릴 경기가 없으면 건너뛴다
            save_state(st)
    due, k = slot_due(n, 12, st, "poll")
    if due:
        ev = poll_pick(n)
        if ev:
            opts = [f"{ev['away']['name']} 승"] + (["무승부"] if ev["sport"] == "soccer" else []) + [f"{ev['home']['name']} 승"]
            q = f"🐂 오늘의 승부예측 | {ev['league']} {ev['away']['name']} vs {ev['home']['name']} ({ev['start']:%H:%M} 한국시간)"
            if DRY:
                print("---- 투표 ----", q, opts)
                ok = True
            else:
                ok = bot.api("sendPoll", chat_id=TARGET, question=q[:300], options=[o[:100] for o in opts], is_anonymous=True).get("ok")
            if ok:
                send("🐂 경기는 황소TV에서 확인하세요 👇", markup={"inline_keyboard": [[{"text": "▶️ 황소티비 바로가기", "url": SITE}]]})
                st["done"][k] = 1
                save_state(st)
    due, k = slot_due(n, 17, st, "sched")
    if due:
        evs = schedule_events(n)
        if evs:
            pages = paginate(evs, by_league=False)
            shown = sum(len(p) for p in pages)
            extra = f"\n(나머지 {len(evs) - shown}경기는 생략)" if len(evs) > shown else ""
            cap = f"📺 <b>오늘의 중계 편성표</b>\n총 {shown}경기 — 어디서 볼지 고민 끝! 황소TV에서 확인하세요 👇{extra}"
            if len(pages) > 1:
                rows = -(-max(len(p) for p in pages) // 2)
                imgs = [png(render_schedule_wide(p, n, (i + 1, len(pages)), rows)) for i, p in enumerate(pages)]
            else:
                imgs = [png(render_schedule(pages[0], n))]
            if send_cards(imgs, cap, "schedule").get("ok"):
                st["done"][k] = 1
                save_state(st)
    try:
        lineup_cycle(st, n)
    except Exception as e:
        print("라인업 알림 오류:", type(e).__name__, e)
    try:
        audit(st, n)
    except Exception as e:
        print("누락 점검 오류:", type(e).__name__, e)
    # 2) 경기 중 계속 고쳐 쓰는 글 하나 + 경기 후 하이라이트
    evs = {e["id"]: e for e in load_events(utc_days(n, 1, 0))}
    # 실시간 글은 여러 개일 수 있다: 한 글에 최대 LIVE_CAP 경기, 넘치면 새 글을 하나 더 연다 (예전엔 6경기 뒤로 시작한 경기가 빠졌다)
    if st.get("live"):                          # 예전 형식(글 하나) -> 목록으로
        st.setdefault("lives", []).append(st["live"])
    st["live"] = None
    lives = st.setdefault("lives", [])
    playing = [e for e in evs.values() if e["state"] == "in"]
    covered = {i for lv in lives for i in lv["ids"]}
    fresh = [e for e in sorted(playing, key=lambda x: x["start"]) if e["id"] not in covered]
    if fresh:
        # 종목별로 따로 글을 쓴다 (축구 글, 농구 글, 배구 글 …). 같은 종목 글에 자리가 있으면 거기에 넣고, 없으면 새 글.
        for sport in dict.fromkeys(e["sport"] for e in fresh):
            group = [e for e in fresh if e["sport"] == sport]
            same = [lv for lv in lives if lv.get("sport") == sport]
            if same and len(same[-1]["ids"]) < LIVE_CAP:
                room = LIVE_CAP - len(same[-1]["ids"])
                same[-1]["ids"] += [e["id"] for e in group[:room]]
                st["live_seen"] = (st.get("live_seen", []) + [e["id"] for e in group[:room]])[-600:]
                group = group[room:]
            while group:
                chunk, group = group[:LIVE_CAP], group[LIVE_CAP:]
                r = send(card_live(chunk, 0), LIVE_BUTTONS, disable_web_page_preview=True)
                if not r.get("ok"):
                    break
                mid = r["result"]["message_id"]
                if not DRY:
                    bot.api("pinChatMessage", chat_id=TARGET, message_id=mid, disable_notification=True)
                lives.append({"msg": mid, "sport": sport, "ids": [e["id"] for e in chunk], "tick": 0, "text": card_live(chunk, 0)})
                premium_edit(mid, card_live(chunk, 0))
                st["live_seen"] = (st.get("live_seen", []) + [e["id"] for e in chunk])[-600:]
        save_state(st)
    for live in list(lives):
        tracked = [evs[i] for i in live["ids"] if i in evs]
        live["tick"] += 1
        text = card_live(tracked, live["tick"])
        if text != live.get("text") and not DRY and PREMIUM:
            premium_edit(live["msg"], text)                   # 프리미엄 이모지 계정이 고친다 (봇이 고치면 이모지가 다시 기본으로 바뀜)
            live["text"] = text
        elif text != live.get("text") and not DRY:
            r = bot.api("editMessageText", chat_id=TARGET, message_id=live["msg"], text=text, parse_mode="HTML",
                        disable_web_page_preview=True, reply_markup=LIVE_BUTTONS)
            if r.get("ok"):
                live["text"] = text
        # 경기가 끝나는 대로 결과 그림을 올린다 (예전엔 한 글에 묶인 마지막 경기가 끝날 때까지 기다려 몇 시간씩 늦었다).
        # 비슷한 때 끝난 경기는 RESULT_GATHER 초 동안 모아서 한 장으로 올린다.
        fin = st.setdefault("fin_seen", {})
        carded_now = set(st.get("carded", []))
        ended = [e for e in tracked if e["state"] == "post" and e["id"] not in carded_now]
        for e in ended:
            fin.setdefault(e["id"], time.time())
        if ended and not all(e["state"] == "post" for e in tracked) \
                and time.time() - min(fin[e["id"]] for e in ended) >= RESULT_GATHER:
            post_results(st, ended)
        if len(fin) > 300:
            st["fin_seen"] = dict(list(fin.items())[-150:])
        if tracked and all(e["state"] == "post" for e in tracked):   # 이 글의 경기가 모두 끝나면 마무리 (피드 오류로 비면 기다린다)
            if not DRY:
                ftext = card_live(tracked, live["tick"], final=True)       # 실시간 글을 '경기 종료' 최종 모습으로 고친다
                if PREMIUM:
                    premium_edit(live["msg"], ftext, final=True)
                else:
                  bot.api("editMessageText", chat_id=TARGET, message_id=live["msg"], text=ftext, parse_mode="HTML",
                        disable_web_page_preview=True, reply_markup=LIVE_BUTTONS)
            if not DRY:
                bot.api("unpinChatMessage", chat_id=TARGET, message_id=live["msg"])
            fkey = f"final:{live['msg']}"
            # 묶음의 마지막 경기까지 끝났으면 아직 결과가 안 나간 경기를 바로 올린다.
            # 여기서 올린 경기는 carded 에 남아 아침 7시 결과 그림에서는 빠진다.
            late = [e for e in tracked if e["id"] not in set(st.get("carded", []))]
            if late and fkey not in st["done"]:
                if post_results(st, late):
                    st["done"][fkey] = 1
            lives.remove(live)
    save_state(st)
    if len(st["done"]) > 400:                   # 오래된 기록 정리
        st["done"] = dict(list(st["done"].items())[-200:])


RESULT_GATHER = 15 * 60   # 경기가 끝난 뒤 이만큼(초) 기다렸다가, 그사이 끝난 경기와 묶어 결과 그림을 올린다


def post_results(st, evs):
    """끝난 경기들의 결과 그림을 올리고 carded 에 적는다. 성공하면 True."""
    day = min(e["start"] for e in evs)
    imgs, ids = results_cards(evs, day)
    t = ([e for e in evs if e["sport"] == "soccer"] or evs)[0]
    head = (f"🏁 <b>경기 결과</b> — {esc(t['away']['full'])} {esc(t['away']['score'])}–{esc(t['home']['score'])} {esc(t['home']['full'])}")
    if send_cards(imgs, results_caption(evs, head), "final").get("ok"):
        st["carded"] = (st.get("carded", []) + ids)[-400:]
        return True
    return False


def main():
    if UNKNOWN:
        print("한글 이름이 없는 팀:", sorted(UNKNOWN))
    if not bot.TOKEN or not TARGET:
        sys.exit("BOT_TOKEN, TARGET_CHAT 을 .env 에 설정하세요.")
    st = load_state()
    while True:
        try:
            cycle(st)
        except Exception as e:
            print("오류:", type(e).__name__, e)
        if ONCE:
            break
        time.sleep(60)


if __name__ == "__main__":
    main()
