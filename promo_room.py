"""채널 → 소통방(대화방) 홍보 글. 그림 카드 + 글 + 입장 버튼.
사용: python promo_room.py --dry            # 그림만 만들어 /tmp 에 저장
      python promo_room.py --target test     # 운영(시험) 채널에 올려서 확인
      python promo_room.py --target main     # 황소티비 이벤트 채널에 올리기 (--pin 을 붙이면 맨 위 고정)
"""
import json, os, sys
sys.argv = [sys.argv[0]] + [a for a in sys.argv[1:]]
import sports
from sports import card_base, font, png, send_photo
import mirror as bot

ROOM = json.load(open(os.path.join(sports.HERE, "welcome.json")))["invite"]
CAPTION = ("💬 <b>황소TV 소통방이 열렸어요!</b>\n\n"
           "경기 보면서 같이 응원하고\n"
           "라인업 · 경기 결과 이야기도 나눠요 ⚽🏀⚾\n\n"
           "✅ 공식 채널 구독자만 대화할 수 있는 방이에요\n"
           "👇 아래 버튼을 눌러 바로 입장하세요")
BUTTONS = {"inline_keyboard": [[{"text": "💬 황소TV 소통방 입장하기 🔥", "url": ROOM, "style": "success"}],
                               [{"text": "🐂 황소티비 바로가기", "url": sports.SITE, "style": "primary"}, {"text": "💌 이벤트문의", "url": sports.SUPPORT}]]}


def render():
    im, d, W = card_base("황소TV 소통방 오픈", "공식 채널 구독자 전용 대화방", 630)
    y = 230
    for title, sub in (("같이 보고 같이 응원", "경기 보면서 실시간으로 이야기해요"),
                       ("라인업 · 경기 결과", "확정 라인업과 결과 소식을 함께 나눠요"),
                       ("구독자 전용 공간", "공식 채널을 구독하면 바로 대화할 수 있어요")):
        d.rounded_rectangle([50, y, W - 50, y + 140], 26, fill="#f3f6fb")
        d.rounded_rectangle([80, y + 40, 100, y + 100], 8, fill="#e7b73c")
        d.text((130, y + 50), title, font=font(42, True), fill="#0b2a5e", anchor="lm")
        d.text((130, y + 100), sub, font=font(30), fill="#4a5a78", anchor="lm")
        y += 160
    d.rounded_rectangle([50, y + 10, W - 50, y + 90], 40, fill="#d61f2c")
    d.text((W // 2, y + 50), "아래 버튼을 눌러 입장하세요", font=font(38, True), fill="white", anchor="mm")
    return im


if __name__ == "__main__":
    img = png(render())
    if "--dry" in sys.argv:
        open("/tmp/hw_promo_room.jpg", "wb").write(img); print("그림 저장 /tmp/hw_promo_room.jpg"); sys.exit()
    tgt = sys.argv[sys.argv.index("--target") + 1]
    sports.TARGET = -1005642868362 if tgt == "test" else bot.TARGET
    r = send_photo(img, CAPTION, "promo_room", markup=BUTTONS)
    print("게시:", r.get("ok"), r.get("result", {}).get("message_id"), r.get("description", ""))
    if r.get("ok") and "--pin" in sys.argv:
        print("고정:", bot.api("pinChatMessage", chat_id=sports.TARGET, message_id=r["result"]["message_id"], disable_notification=True).get("ok"))


# ---------------------------------------------------------------- 꾸민 버전: 가운데 큰 로고 + 프리미엄 이모지 글
from PIL import Image, ImageDraw
from telethon.helpers import add_surrogate

E_SOCCER, E_BASE, E_BASKET = 6323065756707725478, 6323057613449733043, 6323484778012091162
E_STAR, E_TG, E_ARROW = 5395462686035168121, 5330237710655306682, 6064286774463570629


def render_v2():
    W, H = 1080, 1240
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    top, bot_ = (10, 20, 45), (24, 52, 110)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] + (bot_[i] - top[i]) * k) for i in range(3)))
    # 가운데 은은한 빛
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for r in range(380, 0, -20):
        gd.ellipse([W / 2 - r, 300 - r * 0.7, W / 2 + r, 300 + r * 0.7], fill=(214, 31, 44, int(3 + (380 - r) / 380 * 18)))
    im.paste(glow, (0, 0), glow)
    lg = Image.open(sports.LOGO).convert("RGBA")
    bg = lg.getpixel((4, 4))[:3]                       # 로고 뒤 어두운 사각 배경을 투명하게 지운다
    px = lg.load()
    for yy in range(lg.height):
        for xx in range(lg.width):
            r, g, b, a = px[xx, yy]
            dist = abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2])
            if dist < 40:
                px[xx, yy] = (r, g, b, 0)
            elif dist < 90:
                px[xx, yy] = (r, g, b, int(a * (dist - 40) / 50))
    lg = lg.crop(lg.getbbox())
    lg.thumbnail((780, 320))
    im.paste(lg, ((W - lg.width) // 2, 150 + (300 - lg.height) // 2), lg)
    d = ImageDraw.Draw(im)
    d.text((W // 2, 520), "소통방 OPEN", font=font(92, True), fill="white", anchor="mm")
    d.text((W // 2, 600), "공식 채널 구독자 전용 대화방", font=font(36), fill="#9fb6d9", anchor="mm")
    y = 670
    for t in ("경기 보면서 같이 응원", "라인업 · 경기 결과 이야기", "궁금한 건 바로 질문"):
        d.rounded_rectangle([140, y, W - 140, y + 100], 50, fill="#f3f6fb")
        d.ellipse([175, y + 35, 205, y + 65], fill="#e7b73c")
        d.text((W // 2 + 20, y + 50), t, font=font(40, True), fill="#0b2a5e", anchor="mm")
        y += 120
    d.rounded_rectangle([140, y + 20, W - 140, y + 110], 45, fill="#d61f2c")
    d.text((W // 2, y + 65), "아래 버튼을 눌러 입장하세요", font=font(40, True), fill="white", anchor="mm")
    d.text((W // 2, H - 40), "bulltv24.com", font=font(28, True), fill="#7fa6e0", anchor="mm")
    return im


def premium_caption():
    """글과 프리미엄 이모지 위치. 봇이 글을 올린 뒤 계정이 이 모양으로 고친다(봇은 프리미엄 이모지를 못 씀)."""
    from telethon import types
    parts = [("⚽", E_SOCCER), ("🏀", E_BASKET), ("⚾", E_BASE), (" 황소TV 소통방 OPEN ", "B"), ("⚾", E_BASE), ("🏀", E_BASKET), ("⚽", E_SOCCER),
             ("\n\n", None), ("⭐", E_STAR), (" 경기 보면서 같이 응원하고\n", None), ("⭐", E_STAR), (" 라인업 · 경기 결과 이야기도 나누고\n", None),
             ("⭐", E_STAR), (" 궁금한 건 바로 물어보세요\n\n", None), ("📢", E_TG), (" 공식 채널 구독자만 대화할 수 있어요\n\n", None),
             ("➡️", E_ARROW), (" 아래 버튼을 눌러 바로 입장하세요", "B")]
    text, ents = "", []
    for t, k in parts:
        off = len(add_surrogate(text))
        ln = len(add_surrogate(t))
        if k == "B":
            ents.append(types.MessageEntityBold(offset=off, length=ln))
        elif k:
            ents.append(types.MessageEntityCustomEmoji(offset=off, length=ln, document_id=k))
        text += t
    return text, ents


def edit_media(chat, msg_id, img, caption, markup):
    import uuid, urllib.request
    bd = uuid.uuid4().hex
    fields = {"chat_id": str(chat), "message_id": str(msg_id), "reply_markup": json.dumps(markup),
              "media": json.dumps({"type": "photo", "media": "attach://p", "caption": caption}, ensure_ascii=False)}
    body = b""
    for k, v in fields.items():
        body += f'--{bd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    body += f'--{bd}\r\nContent-Disposition: form-data; name="p"; filename="p.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode() + img + f"\r\n--{bd}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{bot.TOKEN}/editMessageMedia", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={bd}"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        return json.load(e)
