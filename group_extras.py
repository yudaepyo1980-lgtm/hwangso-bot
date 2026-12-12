"""황소TV 대화방 부가 기능 (welcome_bot 이 불러 쓴다).

1) 경기 명령어: /일정 /결과 /라인업 (영문 /schedule /results /lineup 도 됨)
   - 채널용 스포츠 그림(sports.py)을 그대로 대화방에 보여 준다. 같은 명령은 60초에 한 번만.
2) 승부 예측: 매일 12시 대화방에 공개 투표(누가 골랐는지 봇이 안다). 킥오프 때 투표 마감,
   경기가 끝나면 결과와 정답자를 발표한다.
3) 주간 대화왕: 대화 수를 세어 매주 월요일 10시에 지난주 1~3위를 발표한다.
상태는 extras_state.json.
"""
import datetime as dt
import html
import io
import json
import os
import threading
import time
import urllib.request
import uuid

import mirror as bot
import sports as S

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "extras_state.json")
KST = dt.timezone(dt.timedelta(hours=9))
SITE = "https://bulltv24.com/"
GROUP = json.load(open(os.path.join(HERE, "welcome.json")))["group_id"]
E_BULL = "6086996246537445169"
LED = json.load(open(os.path.join(HERE, "led_ids.json")))["digits"]
_lock = threading.Lock()
_last_cmd = {}


def em(eid, alt):
    return f'<tg-emoji emoji-id="{eid}">{alt}</tg-emoji>'


B = em(E_BULL, "🐂")


def load():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def save(st):
    json.dump(st, open(STATE, "w"), ensure_ascii=False)


def mention(uid, name):
    return f'<a href="tg://user?id={uid}">{html.escape(name or "회원")}</a>'


def send_photo(img_bytes, caption="", markup=None, reply_to=None):
    bd = uuid.uuid4().hex
    f = {"chat_id": str(GROUP), "caption": caption, "parse_mode": "HTML"}
    if markup:
        f["reply_markup"] = json.dumps(markup, ensure_ascii=False)
    if reply_to:
        f["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
    body = b"".join(f'--{bd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in f.items())
    body += (f'--{bd}\r\nContent-Disposition: form-data; name="photo"; filename="card.jpg"\r\nContent-Type: image/jpeg\r\n\r\n').encode()
    body += img_bytes + f"\r\n--{bd}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{bot.TOKEN}/sendPhoto", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={bd}"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=90))
    except urllib.error.HTTPError as e:
        return json.load(e)


def say(text, markup=None, reply_to=None):
    p = {"chat_id": GROUP, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if markup:
        p["reply_markup"] = markup
    if reply_to:
        p["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    return bot.api("sendMessage", **p)


SITE_BTN = {"inline_keyboard": [[{"text": "황소TV에서 보기", "url": SITE, "icon_custom_emoji_id": E_BULL}]]}


# ---------------------------------------------------------------- 1) 경기 명령어
CMDS = {"/일정": "sched", "/schedule": "sched", "/편성표": "sched",
        "/결과": "result", "/results": "result",
        "/라인업": "lineup", "/lineup": "lineup"}


def command_of(text):
    w = (text or "").strip().split()[0].split("@")[0].lower() if (text or "").strip() else ""
    return CMDS.get(w)


def cards_for(evs, render_single, render_wide, *args):
    pages = S.paginate(evs, by_league=False) if render_single is S.render_schedule else S.paginate(evs)
    if len(pages) > 1:
        rows = -(-max(len(p) for p in pages) // 2)
        return [S.png(render_wide(p, *args, (i + 1, len(pages)), rows)) for i, p in enumerate(pages)]
    return [S.png(render_single(pages[0], *args))]


def do_sched(mid):
    n = S.now()
    base = n - dt.timedelta(days=1) if n.hour < 7 else n            # 새벽에는 지금 진행 중인 '어젯밤 편성표'
    evs = S.schedule_events(base)
    if not evs:
        return say(f"{B} 오늘 편성된 경기가 아직 없어요.", SITE_BTN, mid)
    imgs = cards_for(evs, S.render_schedule, S.render_schedule_wide, base)
    for i, b in enumerate(imgs):
        last = i == len(imgs) - 1
        send_photo(b, f"📺 <b>오늘의 중계 편성표</b> · 총 {len(evs)}경기" if last else "", SITE_BTN if last else None, mid if i == 0 else None)


def do_result(mid):
    n = S.now()
    evs = [e for e in S.load_events(S.utc_days(n, 1, 0)) if e["state"] == "post" and n - dt.timedelta(hours=24) <= e["start"] <= n]
    if not evs:
        return say(f"{B} 최근 24시간 안에 끝난 경기가 없어요.", SITE_BTN, mid)
    day = min(e["start"] for e in evs)
    imgs, _ = S.results_cards(evs, day, "최근 경기 결과")
    for i, b in enumerate(imgs):
        last = i == len(imgs) - 1
        send_photo(b, f"🏁 <b>최근 24시간 경기 결과</b> · 총 {len(evs)}경기" if last else "", SITE_BTN if last else None, mid if i == 0 else None)


def do_lineup(mid):
    n = S.now()
    evs = [e for e in S.load_events(S.utc_days(n, 0, 1)) if e["sport"] == "soccer" and not e["id"].startswith("KL")
           and e["start"] - dt.timedelta(minutes=120) <= n < e["start"] + dt.timedelta(minutes=110)]
    infos = {}
    for e in evs:
        i = S.confirmed_lineup(e)
        if i:
            infos[e["id"]] = i
    ready = sorted([e for e in evs if e["id"] in infos], key=lambda e: e["start"])[:8]
    btn = {"inline_keyboard": [[{"text": "라인업 페이지 가기", "url": S.LINEUP_URL, "icon_custom_emoji_id": E_BULL}]]}
    if not ready:
        return say(f"{B} 지금 확정된 라인업이 없어요.\n보통 <b>킥오프 1시간 전</b>쯤 발표돼요!", btn, mid)
    img = S.render_lineup(ready[0], infos[ready[0]["id"]]) if len(ready) == 1 else S.render_lineup_multi(ready, infos)
    rows = [[{"text": f"📋 {e['home']['name']} vs {e['away']['name']}"[:60], "url": S.site_lineup_url(e)}] for e in ready]
    send_photo(S.png(img), f"📋 <b>확정 라인업</b> · {len(ready)}경기", {"inline_keyboard": rows}, mid)


def on_command(msg):
    """대화방 글이 명령어면 처리하고 True. 무거운 작업은 따로 돌려서 봇이 멈추지 않게 한다."""
    kind = command_of(msg.get("text"))
    if not kind:
        return False
    mid = msg["message_id"]
    if time.time() - _last_cmd.get(kind, 0) < 60:                   # 같은 명령 도배 방지
        bot.api("deleteMessage", chat_id=GROUP, message_id=mid)
        return True
    _last_cmd[kind] = time.time()

    def run():
        try:
            {"sched": do_sched, "result": do_result, "lineup": do_lineup}[kind](mid)
        except Exception as e:
            print("명령어 오류:", kind, type(e).__name__, e, flush=True)
            say("잠시 후 다시 시도해 주세요 🙏", None, mid)
    threading.Thread(target=run, daemon=True).start()
    return True


def set_commands():
    bot.api("setMyCommands", scope={"type": "chat", "chat_id": GROUP}, commands=[
        {"command": "schedule", "description": "오늘의 중계 편성표 (/일정)"},
        {"command": "results", "description": "최근 경기 결과 (/결과)"},
        {"command": "lineup", "description": "확정 라인업 (/라인업)"}])


# ---------------------------------------------------------------- 2) 승부 예측
def poll_tick(n):
    st = load()
    pr = st.setdefault("predict", {})
    day = f"{n:%Y-%m-%d}"
    t12 = n.replace(hour=12, minute=0, second=0, microsecond=0)
    if t12 <= n < t12 + dt.timedelta(minutes=30) and pr.get("day") != day:
        pr_new = {"day": day}
        ev = S.poll_pick(n)
        if ev:
            codes = ["away"] + (["draw"] if ev["sport"] == "soccer" else []) + ["home"]
            label = {"away": f"{ev['away']['name']} 승", "draw": "무승부", "home": f"{ev['home']['name']} 승"}
            q = f"🐂 오늘의 승부예측 | {ev['league']} {ev['away']['name']} vs {ev['home']['name']} ({ev['start']:%H:%M})"
            r = bot.api("sendPoll", chat_id=GROUP, question=q[:300], options=[label[c] for c in codes], is_anonymous=False)
            if r.get("ok"):
                say(f"{B} <b>오늘의 승부예측</b>에 참여해 보세요!\n경기가 끝나면 <b>정답자를 발표</b>해 드려요 🎯")
                pr_new.update({"poll_id": r["result"]["poll"]["id"], "msg": r["result"]["message_id"], "ev": ev["id"],
                               "start": ev["start"].isoformat(), "codes": codes, "votes": {}, "closed": False, "announced": False,
                               "title": f"{ev['league']} {ev['away']['name']} vs {ev['home']['name']}"})
        st["predict"] = pr_new
        save(st)
        return
    if not pr.get("poll_id") or pr.get("announced"):
        return
    start = dt.datetime.fromisoformat(pr["start"])
    if not pr.get("closed") and n >= start:                           # 킥오프에 투표 마감
        bot.api("stopPoll", chat_id=GROUP, message_id=pr["msg"])
        pr["closed"] = True
        save(st)
    if n < start + dt.timedelta(minutes=90):
        return
    ev = next((e for e in S.load_events(S.utc_days(n, 2, 0)) if e["id"] == pr["ev"]), None)
    if not ev or ev["state"] != "post":
        if n > start + dt.timedelta(hours=12):                        # 결과를 못 찾으면 포기
            pr["announced"] = True
            save(st)
        return
    a, h = int(ev["away"]["score"] or 0), int(ev["home"]["score"] or 0)
    ans = "away" if a > h else "home" if h > a else "draw"
    win = [(uid, v["name"]) for uid, v in pr["votes"].items() if pr["codes"][v["opt"]] == ans]
    total = len(pr["votes"])
    names = ", ".join(mention(u, nm) for u, nm in win[:30]) + (f" 외 {len(win) - 30}명" if len(win) > 30 else "")
    res = {"away": f"{ev['away']['name']} 승", "home": f"{ev['home']['name']} 승", "draw": "무승부"}[ans]
    text = (f"{B} <b>승부예측 결과 발표</b>\n\n"
            f"{html.escape(pr['title'])}\n"
            f"최종 스코어 <b>{ev['away']['name']} {a} : {h} {ev['home']['name']}</b> → <b>{res}</b>\n\n"
            + (f"🎯 정답자 {len(win)}명 / 참여 {total}명\n{names}\n\n축하드려요! 👏" if win else
               f"참여 {total}명 중 정답자가 없어요 😢\n내일 다시 도전해 보세요!"))
    say(text, SITE_BTN)
    pr["announced"] = True
    save(st)


def on_poll_answer(pa):
    with _lock:
        st = load()
        pr = st.get("predict", {})
        if pa.get("poll_id") != pr.get("poll_id"):
            return
        u = pa.get("user") or {}
        if not u:
            return
        if pa.get("option_ids"):
            pr["votes"][str(u["id"])] = {"opt": pa["option_ids"][0], "name": u.get("first_name") or "회원"}
        else:
            pr["votes"].pop(str(u["id"]), None)                       # 투표 취소
        save(st)


# ---------------------------------------------------------------- 3) 주간 대화왕
def week_key(t):
    y, w, _ = t.isocalendar()
    return f"{y}-W{w:02d}"


def count_message(u):
    if not u or u.get("is_bot"):
        return
    with _lock:
        st = load()
        wk = st.setdefault("chat", {}).setdefault(week_key(dt.datetime.now(KST)), {})
        v = wk.setdefault(str(u["id"]), {"n": 0, "name": ""})
        v["n"] += 1
        v["name"] = u.get("first_name") or v["name"] or "회원"
        save(st)


def weekly_tick(n):
    t = n.replace(hour=10, minute=0, second=0, microsecond=0)
    if n.weekday() != 0 or not (t <= n < t + dt.timedelta(minutes=30)):
        return
    with _lock:
        st = load()
        last = week_key(n - dt.timedelta(days=7))
        if st.get("weekly_done") == last:
            return
        st["weekly_done"] = last
        top = sorted(st.get("chat", {}).get(last, {}).items(), key=lambda kv: -kv[1]["n"])[:3]
        for k in list(st.get("chat", {})):                             # 3주보다 오래된 기록 정리
            if k < week_key(n - dt.timedelta(days=21)):
                del st["chat"][k]
        save(st)
    if not top:
        return
    medal = ["🥇", "🥈", "🥉"]
    lines = "\n".join(f"{medal[i]} {mention(uid, v['name'])} · 대화 <b>{v['n']}</b>개" for i, (uid, v) in enumerate(top))
    say(f"{B} <b>지난주 대화왕 발표!</b>\n\n{lines}\n\n이번 주도 즐거운 대화 나눠요 💬")


def tick():
    n = dt.datetime.now(KST)
    for f in (poll_tick, weekly_tick):
        try:
            f(n)
        except Exception as e:
            print("대화방 부가기능 오류:", f.__name__, type(e).__name__, e, flush=True)
