"""황소TV 대화방 웰컴봇.

- 대화방에 새 사람이 들어오면: 글쓰기를 잠시 막고 → 환영 메시지(메뉴 버튼) + 방 규칙 메시지를 보낸다.
- 규칙 메시지의 「✅ 확인했어요」를 누르면: 공식 채널을 구독 중일 때만 글쓰기를 풀어 준다. 구독 전이면 안내한다.
- 이미 대화 중인 사람이 채널 구독을 끊으면: 그 사람의 글은 지우고 구독 안내를 보낸다.
- 방 관리자(방장 포함)는 늘 예외다. 봇은 대화방에서 관리자(메시지 삭제·멤버 제한 권한)여야 한다.
설정: .env 의 BOT_TOKEN, TARGET_CHAT(공식 채널 ID), SUPPORT_URL / welcome.json 의 group_id.
사용: python welcome_bot.py            # 서비스로 실행 (긴 폴링)
      python welcome_bot.py --preview  # 대화방에 환영·규칙 메시지 모양만 한 번 보낸다
"""
import json
import os
import sys
import threading
import time
import urllib.request

import mirror as bot
import group_extras as extras

HERE = os.path.dirname(os.path.abspath(__file__))
W = json.load(open(os.path.join(HERE, "welcome.json"), encoding="utf-8"))
GROUP = W["group_id"]
CHANNEL = bot.TARGET
# 버튼 앞 프리미엄 이모지 (봇 주인 계정이 프리미엄이라 그룹방에서는 보인다; 채널에서는 텔레그램이 뺀다)
E_BULL = "6086996246537445169"     # 움직이는 황소 (공식 로고, hwangso_bull_official)
E_TG = "5330237710655306682"       # 텔레그램 로고 (움직임)
E_STAR = "5395462686035168121"     # 반짝이는 별
E_SOCCER = "6323065756707725478"   # 황소 축구
E_BASKET = "6323484778012091162"   # 황소 농구
CHANNEL_LINK = os.environ.get("WELCOME_CHANNEL_LINK", "https://t.me/+mAf0wyuPNrcxY2Jl")
SUPPORT = os.environ.get("SUPPORT_URL", "https://t.me/NUDETVcs")
SITE = "https://bulltv24.com/"
STATE = os.path.join(HERE, "welcome_state.json")
OPEN = {"can_send_messages": True, "can_send_audios": True, "can_send_documents": True, "can_send_photos": True,
        "can_send_videos": True, "can_send_video_notes": True, "can_send_voice_notes": True, "can_send_polls": True,
        "can_send_other_messages": True, "can_add_web_page_previews": True}
LOCK = {k: False for k in OPEN}
# 채널 구독해야 대화 가능(구독 잠금). 2026-12-01 사용자 요청으로 해제 — 다시 켜려면 .env 에 WELCOME_SUB_GATE=1
SUB_GATE = os.environ.get("WELCOME_SUB_GATE", "0") == "1"

MENU = {"inline_keyboard": [
    [{"text": "황소TV 바로가기", "url": SITE, "icon_custom_emoji_id": E_BULL}],
    [{"text": "스포츠 분석", "url": SITE + "analysis/", "icon_custom_emoji_id": E_SOCCER}],
    [{"text": "이벤트", "url": SITE + "events/", "icon_custom_emoji_id": E_STAR}, {"text": "경기결과와 스코어", "url": SITE + "ai/match-recap/", "icon_custom_emoji_id": E_BASKET}],
    [{"text": "공식채널", "url": CHANNEL_LINK, "icon_custom_emoji_id": E_BULL}]]}


def tg(method, **p):
    return bot.api(method, **p)


def mention(u):
    name = (u.get("first_name") or "회원").replace("<", "").replace(">", "")
    return f'<a href="tg://user?id={u["id"]}">{name}</a>'


def later(sec, fn, *a):
    t = threading.Timer(sec, fn, a)
    t.daemon = True
    t.start()


def delete(chat, mid):
    try:
        tg("deleteMessage", chat_id=chat, message_id=mid)
    except Exception:
        pass


# ---------------------------------------------------------------- 확인 도우미
_cache = {}


def cached(key, fn, ttl=45):
    c = _cache.get(key)
    if c and time.time() - c[0] < ttl:
        return c[1]
    v = fn()
    _cache[key] = (time.time(), v)
    return v


def subscribed(uid):
    def q():
        r = tg("getChatMember", chat_id=CHANNEL, user_id=uid)
        return r.get("ok") and r["result"]["status"] in ("member", "administrator", "creator") or \
            (r.get("ok") and r["result"]["status"] == "restricted" and r["result"].get("is_member"))
    return bool(cached(("sub", uid), q, 30))


def is_admin(uid):
    def q():
        r = tg("getChatMember", chat_id=GROUP, user_id=uid)
        return r.get("ok") and r["result"]["status"] in ("administrator", "creator")
    return bool(cached(("adm", uid), q, 300))


# ---------------------------------------------------------------- 메시지
def em(eid, alt):
    """프리미엄 이모지 (봇 주인 계정이 프리미엄이라 그룹방에서 보인다)."""
    return f'<tg-emoji emoji-id="{eid}">{alt}</tg-emoji>'


B = em(E_BULL, "🐂")
LED = json.load(open(os.path.join(HERE, "led_ids.json")))["digits"]     # 프리미엄 LED 숫자


def n(i):
    return em(LED[i], f"{i}\ufe0f\u20e3")


RULES = (f"{n(1)} <b>서로 존중해요</b>\n"
         "욕설 · 비방 · 도배 없이 즐겁게 이야기해요.\n\n"
         f"{n(2)} <b>광고 · 외부 링크 금지</b>\n"
         "허용되지 않은 링크와 홍보 글은 자동으로 지워져요.\n\n"
         f"{n(3)} <b>문의는 1:1로</b>\n"
         "궁금한 점은 아래 1:1 문의 버튼으로 보내 주세요.")


def welcome_text(u):
    return (f"{B} <b>{mention(u)}님, 황소TV 대화방에 오신 걸 환영해요!</b>\n\n"
            f"{em(E_SOCCER, '⚽')} 해외축구 · 야구 · 농구 소식부터\n"
            f"{em(E_STAR, '⭐')} 진행 중인 이벤트까지 한곳에서 만나 보세요.\n\n"
            "아래 버튼으로 분석 · 경기결과 · 이벤트를 바로 볼 수 있어요.")


def rules_text(u):
    return (f"{B} <b>황소TV 대화방 이용 규칙</b>\n\n<blockquote>{RULES}\n\n"
            f"{n(4)} <b>채널 구독자 전용</b>\n"
            "대화는 공식 채널을 구독한 분만 할 수 있어요.</blockquote>\n\n"
            "구독하면 <b>자동으로 대화가 열려요.</b> 안 열리면 아래 ✅ 버튼을 눌러 주세요.")


def rules_ok_text(u):
    return (f"{B} <b>황소TV 대화방 이용 규칙</b>\n\n<blockquote>{RULES}</blockquote>\n\n"
            "✅ 지금 <b>바로 대화에 참여할 수 있어요!</b>\n"
            f"{em(E_SOCCER, '⚽')} 오늘 경기 이야기부터 시작해 볼까요?")


BANNER = os.path.join(HERE if "HERE" in globals() else os.path.dirname(os.path.abspath(__file__)), "assets", "welcome_banner.jpg")


def send_welcome_msg(u):
    """환영 인사: 황소TV 배너 사진 + 환영 글 + 메뉴 버튼을 한 게시물로. 사진은 한 번 올린 뒤 file_id 로 재사용."""
    fid = load_state().get("banner_id")
    if fid:
        r = tg("sendPhoto", chat_id=GROUP, photo=fid, caption=welcome_text(u), parse_mode="HTML", reply_markup=MENU)
        if r.get("ok"):
            return r
    import uuid
    bd = uuid.uuid4().hex
    fields = {"chat_id": str(GROUP), "caption": welcome_text(u), "parse_mode": "HTML", "reply_markup": json.dumps(MENU, ensure_ascii=False)}
    body = b"".join(f'--{bd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
    body += (f'--{bd}\r\nContent-Disposition: form-data; name="photo"; filename="banner.jpg"\r\nContent-Type: image/jpeg\r\n\r\n').encode()
    body += open(BANNER, "rb").read() + f"\r\n--{bd}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{bot.TOKEN}/sendPhoto", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={bd}"})
    try:
        r = json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        r = json.load(e)
    if r.get("ok"):
        save_state(banner_id=r["result"]["photo"][-1]["file_id"])
    else:                                                   # 사진이 안 되면 글만이라도
        print("배너 전송 실패:", r.get("description"), flush=True)
        r = tg("sendMessage", chat_id=GROUP, text=welcome_text(u), parse_mode="HTML", reply_markup=MENU, disable_web_page_preview=True)
    return r


RULES_OK_MARKUP = {"inline_keyboard": [[{"text": "1:1 문의", "url": SUPPORT, "icon_custom_emoji_id": E_TG}]]}


def rules_markup(uid):
    return {"inline_keyboard": [[{"text": "공식 채널 구독하기", "url": CHANNEL_LINK, "icon_custom_emoji_id": E_BULL}, {"text": "1:1 문의", "url": SUPPORT, "icon_custom_emoji_id": E_TG}],
                                [{"text": "✅ 구독했어요 (확인)", "callback_data": f"ok:{uid}"}]]}


def send_welcome(u):
    send_welcome_msg(u)
    return tg("sendMessage", chat_id=GROUP, text=rules_text(u), parse_mode="HTML", reply_markup=rules_markup(u["id"]),
              disable_web_page_preview=True)


# ---------------------------------------------------------------- 이벤트 처리
_recent = {}


def greet(u):
    """같은 사람에게 60초 안에 환영 메시지를 두 번 보내지 않는다."""
    if u.get("is_bot") or is_admin(u["id"]):
        return
    if time.time() - _recent.get(u["id"], 0) < 600:
        return
    _recent[u["id"]] = time.time()
    _cache.pop(("sub", u["id"]), None)
    if not SUB_GATE or subscribed(u["id"]):                                         # 구독 잠금이 꺼져 있거나 이미 구독 중이면 잠그지 않는다
        send_welcome_msg(u)
        tg("sendMessage", chat_id=GROUP, text=rules_ok_text(u), parse_mode="HTML", disable_web_page_preview=True, reply_markup=RULES_OK_MARKUP)
        print("입장(이미 구독 중 → 바로 대화 가능):", u.get("first_name"), u["id"], flush=True)
        return
    tg("restrictChatMember", chat_id=GROUP, user_id=u["id"], permissions=LOCK)     # 구독 전에는 글쓰기 잠금
    r = send_welcome(u)
    if r.get("ok"):
        set_locked(u["id"], r["result"]["message_id"], u.get("first_name") or "회원")
    print("입장(구독 전 → 잠금):", u.get("first_name"), u["id"], flush=True)


def on_member_update(cm):
    if cm.get("chat", {}).get("id") != GROUP:
        return
    old, new = cm["old_chat_member"]["status"], cm["new_chat_member"]["status"]
    if old in ("left", "kicked") and new in ("member", "restricted"):
        greet(cm["new_chat_member"]["user"])


def on_join(msg):
    for u in msg.get("new_chat_members", []):
        greet(u)
    delete(GROUP, msg["message_id"])


def _old_on_join(msg):
    for u in msg.get("new_chat_members", []):
        if u.get("is_bot") or is_admin(u["id"]):
            continue
        tg("restrictChatMember", chat_id=GROUP, user_id=u["id"], permissions=LOCK)     # 확인 전에는 글쓰기 잠금
        send_welcome(u)
        print("입장:", u.get("first_name"), u["id"], flush=True)
    delete(GROUP, msg["message_id"])                                                    # "OO님이 들어왔습니다" 알림 줄은 지운다


def on_callback(cb):
    data = cb.get("data", "")
    if not data.startswith("ok:"):
        return
    target, who = int(data.split(":")[1]), cb["from"]
    if who["id"] != target:
        tg("answerCallbackQuery", callback_query_id=cb["id"], text="본인만 확인할 수 있어요.", show_alert=False)
        return
    cached_key = ("sub", who["id"])
    _cache.pop(cached_key, None)
    if not subscribed(who["id"]):
        tg("answerCallbackQuery", callback_query_id=cb["id"], show_alert=True,
           text="먼저 공식 채널을 구독해 주세요! 구독 후 다시 눌러 주세요 🐂")
        return
    tg("restrictChatMember", chat_id=GROUP, user_id=who["id"], permissions=OPEN)
    set_locked(who["id"], None)
    tg("answerCallbackQuery", callback_query_id=cb["id"], text="확인 완료! 즐거운 대화 나눠요 🐂")
    m = cb["message"]
    tg("editMessageText", chat_id=GROUP, message_id=m["message_id"], parse_mode="HTML",
       text=f"✅ <b>{mention(who)}님 확인 완료!</b> 즐거운 대화 나눠요 {B}")
    later(20, delete, GROUP, m["message_id"])
    print("확인 완료:", who.get("first_name"), who["id"], flush=True)


ALLOWED_LINKS = ("bulltv24.com", "t.me/+mAf0wyuPNrcxY2Jl", "t.me/NUDETVcs", "t.me/+CMNlYonyuzA5YTFl")
_rate = {}
_warned = {}


def warn(u, text, sec=15):
    """같은 사람에게 1분에 한 번만 안내하고, 안내는 잠시 뒤 지운다 (도배 방지)."""
    if time.time() - _warned.get((u["id"], text[:10]), 0) < 60:
        return
    _warned[(u["id"], text[:10])] = time.time()
    r = tg("sendMessage", chat_id=GROUP, parse_mode="HTML", disable_web_page_preview=True, text=f"{mention(u)}님, {text}",
           reply_markup={"inline_keyboard": [[{"text": "공식 채널 구독하기", "url": CHANNEL_LINK, "icon_custom_emoji_id": E_BULL}]]} if "구독" in text else None)
    if r.get("ok"):
        later(sec, delete, GROUP, r["result"]["message_id"])


def has_outside_link(msg):
    text = (msg.get("text") or msg.get("caption") or "")
    urls = []
    for e in (msg.get("entities") or []) + (msg.get("caption_entities") or []):
        if e.get("type") == "url":
            urls.append(text[e["offset"]:e["offset"] + e["length"]])      # 대략 (이모지 많은 글은 조금 어긋날 수 있음)
        elif e.get("type") == "text_link":
            urls.append(e.get("url", ""))
    import re as _re
    urls += _re.findall(r"(?:https?://|t\.me/|www\.)\S+", text)
    return any(not any(a in u for a in ALLOWED_LINKS) for u in urls)


def on_message(msg):
    sc = msg.get("sender_chat")
    if sc and sc.get("id") not in (GROUP,) and not msg.get("is_automatic_forward"):
        delete(GROUP, msg["message_id"])                                    # 채널 이름으로 숨어서 쓰는 글은 지운다
        return
    u = msg.get("from") or {}
    if not u or sc:
        return
    if "edited_message" not in msg and extras.on_command(msg):        # /일정 /결과 /라인업
        return
    if is_admin(u["id"]):
        return
    if u.get("is_bot"):                                                     # 관리자가 아닌 사람이 데려온 다른 봇
        tg("banChatMember", chat_id=GROUP, user_id=u["id"])
        delete(GROUP, msg["message_id"])
        return
    if SUB_GATE and not subscribed(u["id"]):
        delete(GROUP, msg["message_id"])                                    # 구독을 끊은 사람: 글을 지우고 다시 잠근다
        tg("restrictChatMember", chat_id=GROUP, user_id=u["id"], permissions=LOCK)
        r = tg("sendMessage", chat_id=GROUP, parse_mode="HTML", disable_web_page_preview=True,
               text=f"{mention(u)}님, 공식 채널 구독이 확인되지 않아 대화가 잠겼어요. 구독하면 자동으로 다시 열려요 {B}",
               reply_markup={"inline_keyboard": [[{"text": "공식 채널 구독하기", "url": CHANNEL_LINK, "icon_custom_emoji_id": E_BULL}]]})
        if r.get("ok"):
            set_locked(u["id"], r["result"]["message_id"], u.get("first_name") or "회원")
        return
    if has_outside_link(msg):                                               # 규칙 2: 외부 광고·링크
        delete(GROUP, msg["message_id"])
        warn(u, f"외부 링크는 올릴 수 없어요 (규칙 2) {B}")
        return
    now = time.time()                                                       # 도배: 10초에 6개 넘게 쓰면 5분 잠금
    q = [t for t in _rate.get(u["id"], []) if now - t < 10] + [now]
    _rate[u["id"]] = q
    if len(q) > 6:
        tg("restrictChatMember", chat_id=GROUP, user_id=u["id"], permissions=LOCK, until_date=int(now) + 300)
        warn(u, f"도배로 5분 동안 대화가 잠겼어요 {B}", 30)
        _rate[u["id"]] = []
        return
    extras.count_message(u)                                                 # 주간 대화왕 집계


def handle(up):
    if "poll_answer" in up:
        return extras.on_poll_answer(up["poll_answer"])
    if "callback_query" in up:
        return on_callback(up["callback_query"])
    if "chat_member" in up:
        return on_member_update(up["chat_member"])
    msg = up.get("message") or up.get("edited_message")
    if not msg or msg.get("chat", {}).get("id") != GROUP:
        return
    if msg.get("new_chat_members"):
        return on_join(msg)
    if msg.get("left_chat_member") or msg.get("pinned_message"):
        return
    on_message(msg)


def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def save_state(**kw):
    st = load_state()
    st.update(kw)
    json.dump(st, open(STATE, "w"))


def locked():
    return {int(k): v for k, v in load_state().get("locked", {}).items()}


def set_locked(uid, mid, name="회원"):
    d = locked()
    if mid is None:
        d.pop(uid, None)
    else:
        d[uid] = [mid, name]
    save_state(locked={str(k): v for k, v in d.items()})


def unlock(uid, name, rules_mid):
    tg("restrictChatMember", chat_id=GROUP, user_id=uid, permissions=OPEN)
    set_locked(uid, None)
    if rules_mid and not SUB_GATE:                      # 구독 잠금 해제로 여는 경우: 안내 글만 조용히 지운다
        delete(GROUP, rules_mid)
    elif rules_mid:
        tg("editMessageText", chat_id=GROUP, message_id=rules_mid, parse_mode="HTML",
           text=f'✅ <b><a href="tg://user?id={uid}">{name}</a>님 구독 확인 완료!</b> 이제 대화할 수 있어요 ' + B)
        later(20, delete, GROUP, rules_mid)
    print("구독 확인 → 대화 열림:", name, uid, flush=True)


def watch_locked():
    """잠긴 사람이 채널을 구독하면 버튼을 안 눌러도 자동으로 대화를 열어 준다."""
    while True:
        time.sleep(15)
        try:
            for uid, v in list(locked().items()):
                mid, name = v if isinstance(v, list) else (v, "회원")
                _cache.pop(("sub", uid), None)
                if not SUB_GATE or subscribed(uid):                  # 구독 잠금을 끄면 잠겨 있던 사람도 모두 연다
                    unlock(uid, name, mid)
        except Exception as e:
            print("감시 오류:", type(e).__name__, e, flush=True)


def load_offset():
    try:
        return json.load(open(STATE))["offset"]
    except Exception:
        return 0


def popular_loop():
    """매일 21시 대화방에 '오늘의 인기글' (popular.py)."""
    import popular
    while True:
        try:
            popular.tick()
        except Exception as e:
            print("인기글 오류:", type(e).__name__, e, flush=True)
        extras.tick()                                                    # 승부예측 · 주간 대화왕
        time.sleep(60)


def main():
    if "--preview" in sys.argv:
        fake = {"id": 1, "first_name": "Aiden"}
        send_welcome(fake)
        print("미리보기를 대화방에 보냈습니다")
        return
    offset = load_offset()
    threading.Thread(target=watch_locked, daemon=True).start()
    threading.Thread(target=popular_loop, daemon=True).start()
    extras.set_commands()
    print("웰컴봇 시작, 대화방", GROUP, flush=True)
    while True:
        try:
            r = tg("getUpdates", offset=offset, timeout=50, allowed_updates=["message", "edited_message", "callback_query", "chat_member", "channel_post", "poll_answer"])
            if not r.get("ok"):
                print("getUpdates 실패:", r.get("description"), flush=True)
                time.sleep(5)
                continue
            for up in r.get("result", []):
                offset = up["update_id"] + 1
                cp = up.get("channel_post")
                if cp:                                   # 공식 채널의 '메시지를 고정했습니다' 알림 줄은 바로 지운다
                    if cp.get("pinned_message") and str(cp["chat"]["id"]) == str(CHANNEL):
                        tg("deleteMessage", chat_id=CHANNEL, message_id=cp["message_id"])
                    continue
                try:
                    handle(up)
                except Exception as e:
                    print("처리 오류:", type(e).__name__, e, flush=True)
            save_state(offset=offset)
        except Exception as e:
            print("폴링 오류:", type(e).__name__, e, flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
