"""누드티비 이벤트 채널(공개) -> 황소티비 채널 자동 미러 봇.

- SOURCE_CHANNEL 의 t.me/s/ 공개 미리보기를 읽어 새 글만 가져온다.
- 글/버튼 문구의 '누드티비/누드TV' 를 '황소티비' 로 바꿔 TARGET_CHAT 에 올린다.
- 링크 치환은 .env 의 URL_MAP (예: nude-tv.net=bulltv24.com,ice0101.com/?code=ndtv=ice0101.com/?code=hwangso) 로 한다.
- 공개 미리보기에서 볼 수 없는 글(스티커/지원 안 되는 미디어)은 건너뛴다.
- 설정은 모두 .env. 표준 라이브러리만 쓴다.
사용: python3 mirror.py [--dry-run] [--once]
"""
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
DRY = "--dry-run" in sys.argv
ONCE = "--once" in sys.argv or DRY


def load_env():
    p = os.path.join(HERE, ".env")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()
TOKEN = os.environ.get("BOT_TOKEN", "")
SOURCE = os.environ.get("SOURCE_CHANNEL", "nudetv_event")
TARGET = os.environ.get("TARGET_CHAT", "")
INTERVAL = int(os.environ.get("POLL_SECONDS", "60"))
BACKFILL = int(os.environ.get("BACKFILL", "0"))  # 처음 실행 때 최근 몇 개를 올릴지 (0 = 지금부터 새 글만)
BRAND_FROM = re.compile(r"누드\s*(?:티비|TV|tv|Tv)", re.I)
BRAND_TO = os.environ.get("BRAND_TO", "황소티비")
URL_MAP = [x.split("=", 1) for x in os.environ.get("URL_MAP", "").split(",") if "=" in x]


def rebrand(s):
    s = BRAND_FROM.sub(BRAND_TO, s)
    for a, b in URL_MAP:
        s = s.replace(a, b)
    s = re.sub(r"(code=|/join/)ndtv\b", r"\1", s, flags=re.I)  # 누드티비용 추천코드 제거
    s = re.sub(r"[?&]code=(?=$|[\s\"&])", "", s)  # 비어 버린 code= 정리
    return s


def http(url, data=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=timeout).read()


def api(method, **params):
    body = json.dumps(params).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/{method}", data=body,
        headers={"Content-Type": "application/json"})
    for attempt in range(4):  # 연결이 끊기면 몇 번 다시 시도
        try:
            return json.load(urllib.request.urlopen(req, timeout=60))
        except urllib.error.HTTPError as e:
            return json.load(e)
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 + attempt * 3)


ALLOWED = {"b", "strong", "i", "em", "u", "s", "code", "pre", "a"}


def to_tg_html(frag):
    """t.me 미리보기 본문 HTML -> 텔레그램 Bot API HTML."""
    frag = re.sub(r'<i class="emoji"[^>]*><b>(.*?)</b></i>', r"\1", frag, flags=re.S)
    frag = re.sub(r"<br\s*/?>", "\n", frag)

    def tag(m):
        close, name, attrs = m.group(1), m.group(2).lower(), m.group(3)
        if name not in ALLOWED:
            return ""
        if name == "a":
            if close:
                return "</a>"
            h = re.search(r'href="([^"]+)"', attrs)
            return f'<a href="{h.group(1)}">' if h else ""
        return f"<{close}{name}>"

    frag = re.sub(r"<(/?)([a-zA-Z0-9]+)([^>]*)>", tag, frag)
    return frag.strip()


def parse(page):
    posts = []
    for b in page.split("tgme_widget_message_wrap")[1:]:
        pid = re.search(r'data-post="[^/"]+/(\d+)"', b)
        if not pid:
            continue
        p = {"id": int(pid.group(1)), "text": "", "buttons": [], "photo": None, "video": None}
        t = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>\s*(?:<div class="tgme_widget_message_footer|<a class="tgme_widget_message_|<div class="tgme_widget_message_)', b, re.S)
        if not t:
            t = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', b, re.S)
        if t:
            p["text"] = to_tg_html(t.group(1))
        ph = re.search(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)", b)
        if ph:
            p["photo"] = ph.group(1)
        vd = re.search(r'<video[^>]*src="([^"]+)"', b)
        if vd:
            p["video"] = vd.group(1)
        for row in re.findall(r'tgme_widget_message_inline_row">(.*?)</div>', b, re.S):
            r = []
            for href, label in re.findall(r'<a class="tgme_widget_message_inline_button[^"]*" href="([^"]+)".*?<span[^>]*>(.*?)</span></a>', row, re.S):
                label = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r'<i class="emoji"[^>]*><b>(.*?)</b></i>', r"\1", label)))
                r.append({"text": rebrand(label), "url": rebrand(html.unescape(href))})
            if r:
                p["buttons"].append(r)
        p["unsupported"] = "message_media_not_supported" in b
        posts.append(p)
    return posts


def fetch_latest():
    page = http(f"https://t.me/s/{SOURCE}").decode("utf-8", "replace")
    return sorted(parse(page), key=lambda x: x["id"])


HEADER = os.environ.get("HEADER", "🐂 <b>황소티비 제휴업체 소식</b>").replace("\\n", "\n")
FOOTER = os.environ.get("FOOTER", "🌐 공식 사이트 <a href=\"https://bulltv24.com/\">bulltv24.com</a>\n📌 황소티비 제휴업체 안내 &amp; 정보공유").replace("\\n", "\n")


def render(p):
    body = rebrand(p["text"]).replace("&quot;", "\u201c", 1).replace("&quot;", "\u201d", 1).replace("&#33;", "!")
    body = body.replace("&quot;", '"')
    parts = [x for x in (HEADER, body, FOOTER) if x]
    return "\n\n".join(parts)


STICKER_SET = os.environ.get("STICKER_SET", "hwangsotv_sticker")
_stickers = []


def next_sticker(n):
    """스티커 묶음에서 돌아가며 하나 고른다 (원본 채널도 글 앞에 스티커를 붙인다)."""
    if not _stickers and STICKER_SET:
        r = api("getStickerSet", name=STICKER_SET)
        _stickers.extend(s["file_id"] for s in r.get("result", {}).get("stickers", []))
    return _stickers[n % len(_stickers)] if _stickers else None


def send(p):
    sid = next_sticker(p["id"])
    if sid:
        api("sendSticker", chat_id=TARGET, sticker=sid)
        time.sleep(0.8)
    text = render(p)
    markup = {"inline_keyboard": p["buttons"]} if p["buttons"] else None
    common = {"chat_id": TARGET, "parse_mode": "HTML"}
    if markup:
        common["reply_markup"] = markup
    if p["photo"]:
        r = api("sendPhoto", photo=p["photo"], caption=text[:1024], **common)
    elif p["video"]:
        r = api("sendVideo", video=p["video"], caption=text[:1024], **common)
    else:
        r = api("sendMessage", text=text, disable_web_page_preview=True, **common)
    return r


def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def save_state(st):
    json.dump(st, open(STATE, "w"))


def cycle():
    st = load_state()
    posts = fetch_latest()
    if not posts:
        return
    if "last" not in st:
        # 첫 실행: 기준점만 잡는다 (BACKFILL 개는 올린다)
        base = [p for p in posts][-BACKFILL:] if BACKFILL else []
        st["last"] = (base[0]["id"] - 1) if base else posts[-1]["id"]
        if not DRY:
            save_state(st)
        print(f"기준점 설정: {st['last']} (BACKFILL={BACKFILL})")
    for p in posts:
        if p["id"] <= st["last"]:
            continue
        has_content = p["text"] or p["photo"] or p["video"]
        if p["unsupported"] and not has_content:
            print(f"#{p['id']} 건너뜀 (미디어를 읽을 수 없음)")
        elif not has_content:
            print(f"#{p['id']} 건너뜀 (내용 없음)")
        elif DRY:
            print(f"#{p['id']} [dry-run] 올릴 내용:\n  {render(p)!r}\n  버튼: {p['buttons']}  사진: {bool(p['photo'])}")
        else:
            r = send(p)
            print(f"#{p['id']} 게시", "OK" if r.get("ok") else f"실패 {r.get('description')}")
            if not r.get("ok") and r.get("error_code") == 429:
                time.sleep(r.get("parameters", {}).get("retry_after", 10))
                return
            time.sleep(1.5)
        st["last"] = p["id"]
        if not DRY:
            save_state(st)


def main():
    if not TOKEN or (not TARGET and not DRY):
        sys.exit("BOT_TOKEN, TARGET_CHAT 을 .env 에 설정하세요.")
    while True:
        try:
            cycle()
        except Exception as e:  # 네트워크 오류 등은 다음 주기에 재시도
            print("오류:", type(e).__name__, e)
        if ONCE:
            break
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
