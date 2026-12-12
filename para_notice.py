"""파라존 돌발 이벤트 시간 안내 글 자동 게시.

- 점심(12~14시)·저녁(18~20시)·심야(01~03시) 30분 돌발 이벤트의 시간을 매일 무작위로 정하고,
  시작 10분 전에 안내 글을 올린다. 글과 버튼은 한 게시물이다.
- 글 틀은 채널의 가장 최근 같은 종류 안내 글(프리미엄 이모지 포함)을 그대로 쓰고 시간 줄만 새 프리미엄 숫자로 바꾼다.
- 봇은 프리미엄 이모지를 못 쓰므로: 파라존 봇이 글+버튼을 올리고, 프리미엄 계정이 그 글을 고쳐서 프리미엄 이모지를 입힌다(버튼 유지).
  고칠 수 없으면(계정이 채널 관리자가 아니면) 일반 글자 숫자로 남고 로그에 이유를 적는다.
- 켜기: .env 에 PARA_LIVE=1 (기본 꺼짐). 설정: PARA_BOT_TOKEN, PARA_CHANNEL(@pharao1)
시험: python para_notice.py --test <채팅ID> --kind lunch|evening|night --start 13:00
"""
import asyncio
import datetime as dt
import json
import os
import random
import re
import sys
import urllib.request

from telethon import types
from telethon.helpers import add_surrogate, del_surrogate

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "para_state.json")
KST = dt.timezone(dt.timedelta(hours=9))


def _env():
    for l in open(os.path.join(HERE, ".env"), encoding="utf-8"):
        if "=" in l and not l.startswith("#"):
            k, v = l.strip().split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


_env()
TOKEN = os.environ.get("PARA_BOT_TOKEN", "")
CHANNEL = os.environ.get("PARA_CHANNEL", "@pharao1")
LIVE = os.environ.get("PARA_LIVE", "") == "1"
LEAD = 10   # 분: 이벤트 시작 몇 분 전에 올릴지
BUTTONS = {"inline_keyboard": [
    [{"text": "파라존", "url": "https://parazone2024.com/"}, {"text": "겜블유니온", "url": "https://www.reachcasino.com/"}],
    [{"text": "P-ZONE", "url": "https://parazone2024.com/"}, {"text": "G-UNION", "url": "https://www.reachcasino.com/"}]]}
# 종류: 제목에 들어 있는 글자, 시작 시각 후보(30분 단위, 이벤트가 범위 안에서 끝나도록)
KINDS = {
    "lunch": (("점심",), ["12:00", "12:30", "13:00"]),
    "evening": (("저녁", "주간"), ["18:00", "18:30", "19:00", "19:30"]),
    "night": (("심야",), ["01:00", "01:30", "02:00", "02:30"]),
}
WAVE_ID = 5778483355481805050
COLON_ID = 5778540122064556034
DIGIT = {  # 채널의 기존 안내 글에서 읽어 낸 프리미엄 숫자 (숫자: (문서번호, 대체 글자))
    "0": (5778597459877957448, "0️⃣"), "1": (5778325047282241647, "1️⃣"),
    "2": (5778507987119247519, "2️⃣"), "3": (5778355910917231510, "3️⃣"),
    "5": (5778429230303941569, "5️⃣"), "8": (5778572626377052504, "8️⃣"),
    "9": (5778317599808950144, "9️⃣"),
}


def u16(s):
    return len(add_surrogate(s))


def end_time(start):
    h, m = map(int, start.split(":"))
    t = h * 60 + m + 30
    return f"{t // 60 % 24:02d}:{t % 60:02d}"


def time_line(start):
    """'HH🔣MM 〰 HH🔣MM' 한 줄과, 그 줄 안 프리미엄 이모지 위치 [(오프셋, 길이, 문서번호)]"""
    out, ents, pos = "", [], 0

    def put(alt, did):
        nonlocal out, pos
        ents.append((pos, u16(alt), did))
        out += alt
        pos += u16(alt)

    def hhmm(t):
        for ch in t:
            if ch == ":":
                put("\U0001f523", COLON_ID)
            else:
                did, alt = DIGIT[ch]
                put(alt, did)
    hhmm(start)
    out += " "; pos += 1
    put("〰️", WAVE_ID)
    out += " "; pos += 1
    hhmm(end_time(start))
    return out, ents


def build_from_template(tpl_text, tpl_ents, start):
    """템플릿 글의 3번째 줄(시간 줄)만 새 시간으로 바꾼 (글, 엔티티 목록)을 만든다."""
    lines = tpl_text.split("\n")
    a = u16(lines[0]) + 1 + u16(lines[1]) + 1
    b = a + u16(lines[2])
    new_line, new_ents = time_line(start)
    delta = u16(new_line) - (b - a)
    text = "\n".join([lines[0], lines[1], new_line] + lines[3:])
    ents = []
    for e in tpl_ents:
        off, ln = e.offset, e.length
        if off + ln <= a:
            ents.append(e)
        elif off >= b:
            e.offset = off + delta
            ents.append(e)
        elif off <= a and off + ln >= b and not isinstance(e, types.MessageEntityCustomEmoji):
            e.length = ln + delta          # 시간 줄을 감싸는 굵게/인용 블록은 길이만 맞춘다
            ents.append(e)
        # 시간 줄 안쪽의 옛 이모지·서식은 버린다
    for off, ln, did in new_ents:
        ents.append(types.MessageEntityCustomEmoji(offset=a + off, length=ln, document_id=did))
    ents.sort(key=lambda x: (x.offset, -x.length))
    return text, ents


def bot_api(method, **p):
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=json.dumps(p).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        return json.load(e)


async def latest_template(client, channel, kind):
    words = KINDS[kind][0]
    async for m in client.iter_messages(channel, limit=400):
        t = m.raw_text or ""
        if "돌발 EVENT 시간 안내" in t and any(w in t.split("\n")[0] for w in words):
            return m
    return None


async def post_notice(client, chat, kind, start, tpl_channel=None, dry=False):
    """안내 글 한 건: 템플릿 읽기 -> 봇이 글+버튼 올리기 -> 계정이 프리미엄 이모지 입히기."""
    tpl = await latest_template(client, tpl_channel or CHANNEL, kind)
    if tpl is None:
        print(f"[{kind}] 템플릿이 될 이전 안내 글을 못 찾았습니다")
        return None
    text, ents = build_from_template(tpl.raw_text, list(tpl.entities or []), start)
    if dry:
        print(f"---- [{kind} {start}] ----\n{text[:160]}...  (프리미엄 이모지 {sum(isinstance(e, types.MessageEntityCustomEmoji) for e in ents)}개)")
        return {"dry": True}
    r = bot_api("sendMessage", chat_id=chat, text=text, reply_markup=BUTTONS, disable_web_page_preview=True)
    if not r.get("ok"):
        print(f"[{kind}] 봇 전송 실패:", r.get("description"))
        return None
    mid = r["result"]["message_id"]
    try:
        ent = await client.get_entity(chat if not str(chat).lstrip("-").isdigit() else types.PeerChannel(abs(int(chat)) - 10**12))
        await client.edit_message(ent, mid, text, formatting_entities=ents, link_preview=False)
        print(f"[{kind} {start}] 게시 완료 (글번호 {mid}, 프리미엄 이모지 입힘)")
    except Exception as e:
        print(f"[{kind} {start}] 게시했지만 프리미엄 이모지 입히기 실패: {type(e).__name__} {e}")
    return {"msg": mid}


# ---------------------------------------------------------------- 매일 자동
def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def save_state(st):
    json.dump(st, open(STATE, "w"), ensure_ascii=False)


def make_plan(day):
    return {k: random.Random(f"{day}-{k}").choice(KINDS[k][1]) for k in KINDS}


async def tick(client):
    """mirror_user 의 반복에서 1분마다 부른다. 켜져 있지 않으면 아무것도 하지 않는다."""
    if not (LIVE and TOKEN):
        return
    now = dt.datetime.now(KST)
    day = f"{now:%Y-%m-%d}"
    st = load_state()
    if st.get("day") != day:
        st = {"day": day, "plan": make_plan(day), "done": {}}
        save_state(st)
        print(f"[돌발 시간 안내] {day} 오늘의 시간: {st['plan']}")
    for kind, start in st["plan"].items():
        if kind in st["done"]:
            continue
        h, m = map(int, start.split(":"))
        t0 = now.replace(hour=h, minute=m, second=0, microsecond=0)
        post_at = t0 - dt.timedelta(minutes=LEAD)
        if post_at <= now < t0:                      # 시작 10분 전 ~ 시작 직전에만 올린다 (지난 건 올리지 않음)
            r = await post_notice(client, CHANNEL, kind, start)
            st["done"][kind] = (r or {}).get("msg", "실패")
            save_state(st)


async def _cli():
    from telethon import TelegramClient
    chat = sys.argv[sys.argv.index("--test") + 1]
    kind = sys.argv[sys.argv.index("--kind") + 1]
    start = sys.argv[sys.argv.index("--start") + 1]
    dry = "--dry" in sys.argv
    sess = os.environ.get("PARA_SESSION", os.path.join(HERE, "hwangso"))
    c = TelegramClient(sess, int(os.environ["API_ID"]), os.environ["API_HASH"])
    await c.start()
    await post_notice(c, chat, kind, start, tpl_channel="pharao1", dry=dry)
    await c.disconnect()


if __name__ == "__main__":
    asyncio.run(_cli())
