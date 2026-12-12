"""황소TV 대화방(@bulltv2028)에 '오늘의 인기글'을 매일 한 번 올린다.

- 사이트 공개 목록(/api/posts?board=...)에서 오늘(한국시간) 올라온 글을 조회수 순으로 5개 고른다.
  오늘 글이 3개보다 적으면 최근 24시간 글로 넓힌다.
- 게시판: 자유게시판만 (BOARDS). 안구정화(adult)·가입인사(welcome)는 넣지 않는다.
- 글 제목은 사이트 글로 바로 가는 링크, 아래에 인기글 페이지 버튼.
- 봇 주인 계정이 프리미엄이라 그룹방에서는 프리미엄 이모지가 보인다.
시험: python popular.py --dry  (보내지 않고 글만 출력)   /   python popular.py --now <채팅ID>  (바로 한 번 보내기)
"""
import datetime as dt
import html
import json
import os
import sys
import urllib.request

import mirror as bot

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "popular_state.json")
KST = dt.timezone(dt.timedelta(hours=9))
CHAT = os.environ.get("POPULAR_CHAT", "@bulltv2028")
POST_AT = (21, 0)                    # 매일 21:00 (한국시간)
BOARDS = ["free"]
BOARD_NAME = {"free": "자유게시판"}
SITE = "https://bulltv24.com"
TOP = 5
WEEK = "월화수목금토일"
E_BULL = "6086996246537445169"     # 움직이는 황소 (공식 로고, hwangso_bull_official)


def fetch(board):
    req = urllib.request.Request(f"{SITE}/api/posts?board={board}&limit=200", headers={"User-Agent": "Mozilla/5.0"})
    return json.load(urllib.request.urlopen(req, timeout=30)).get("글", [])


def pick(now):
    posts = []
    for b in BOARDS:
        try:
            posts += fetch(b)
        except Exception as e:
            print("인기글 목록 오류:", b, type(e).__name__, e, flush=True)
    for p in posts:
        p["_t"] = dt.datetime.fromisoformat(p["created"].replace("Z", "+00:00")).astimezone(KST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = [p for p in posts if start <= p["_t"] <= now]
    if len(today) < 3:
        today = [p for p in posts if now - dt.timedelta(hours=24) <= p["_t"] <= now]
    today.sort(key=lambda p: (-(p.get("views") or 0), -(p.get("commentCount") or 0), -p["_t"].timestamp()))
    return today[:TOP]


LED = json.load(open(os.path.join(HERE, "led_ids.json")))["digits"]     # 프리미엄 LED 숫자 (그룹방에서 보임)


def num(n):
    return f'<tg-emoji emoji-id="{LED[n]}">{n}\ufe0f\u20e3</tg-emoji>'


def render(items, now):
    head = (f'<tg-emoji emoji-id="{E_BULL}">🐂</tg-emoji> <b>오늘의 인기글</b>\n'
            f"{now.month}월 {now.day}일 ({WEEK[now.weekday()]}) · 황소TV 커뮤니티\n"
            "────────────")
    lines = []
    for i, p in enumerate(items, 1):
        url = f"{SITE}/community/{p['board']}/{p['id']}/"
        title = html.escape(p["title"].strip().strip('"“”'), quote=False)
        lines.append(f'{num(i)} <a href="{url}">{title}</a>\n'
                     f"조회 {p.get('views') or 0} · 댓글 {p.get('commentCount') or 0}")
    return head + "\n\n" + "\n\n".join(lines)


def markup():
    return {"inline_keyboard": [[{"text": "인기글 더 보러가기", "url": f"{SITE}/community/popular/", "icon_custom_emoji_id": E_BULL}]]}


def post(chat=CHAT, now=None, dry=False):
    now = now or dt.datetime.now(KST)
    items = pick(now)
    if not items:
        print("인기글: 오늘 올릴 글이 없습니다", flush=True)
        return {"ok": False, "description": "no posts"}
    text = render(items, now)
    if dry:
        print(text)
        return {"ok": True}
    r = bot.api("sendMessage", chat_id=chat, text=text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=markup())
    print("인기글 게시:", r.get("ok"), r.get("description", ""), flush=True)
    return r


def tick():
    """웰컴봇 반복에서 1분마다 부른다. 매일 POST_AT 이후 30분 안에 한 번만 올린다."""
    now = dt.datetime.now(KST)
    t = now.replace(hour=POST_AT[0], minute=POST_AT[1], second=0, microsecond=0)
    if not (t <= now < t + dt.timedelta(minutes=30)):
        return
    try:
        st = json.load(open(STATE))
    except Exception:
        st = {}
    day = f"{now:%Y-%m-%d}"
    if st.get("day") == day:
        return
    st["day"] = day                      # 실패해도 같은 날 여러 번 시도해 도배하지 않도록 먼저 적는다
    json.dump(st, open(STATE, "w"))
    post(now=now)


if __name__ == "__main__":
    if "--dry" in sys.argv:
        post(dry=True)
    elif "--now" in sys.argv:
        post(chat=sys.argv[sys.argv.index("--now") + 1])
