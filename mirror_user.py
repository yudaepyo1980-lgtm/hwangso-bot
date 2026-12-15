"""누드티비 이벤트 채널 -> 황소TV 채널 미러 (주인님 계정 + 봇 혼합).

- 계정(Telethon, hwangso.session)이 원본 채널을 읽고, 프리미엄 이모지/굵게/인용 블록을 그대로 살려 올린다.
- '누드TV/누드티비' -> '황소TV/황소티비', '가입코드 ndtv 필수' 줄 삭제.
- 배너 사진 왼쪽 위 '누드TV' 뱃지를 황소TV 로고로 덮는다 (assets/logo.webp).
- 링크 버튼 글은 계정이 버튼을 못 달기 때문에 봇(mirror.py 의 api)이 올린다.
- 사진 전체가 누드TV 홍보 이미지인 글(소개 글이 아닌 것)은 이미지를 바꿀 수 없어 건너뛴다.
사용: .venv/bin/python mirror_user.py [--dry-run] [--once]
"""
import asyncio
import html
import json
import os
import time
import re
import sys
import tempfile

from PIL import Image
from telethon import TelegramClient, types
from telethon.helpers import add_surrogate, del_surrogate

import mirror as bot
import para_notice  # .env 로딩, 봇 API, 스티커

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state_user.json")
DRY = "--dry-run" in sys.argv
ONCE = "--once" in sys.argv or DRY
SOURCE = os.environ.get("SOURCE_CHANNEL", "nudetv_event")
TARGET_ID = int(bot.TARGET)
BACKFILL = int(os.environ.get("BACKFILL_USER", "0"))
LOGO = os.path.join(HERE, "assets", "logo.webp")

KEEP_CUSTOM = {"⭐", "➡️", "✅", "✨", "📱", "👍", "🧬"}  # 숫자/%/글머리표는 프리미엄 이모지 그대로
PLAIN_BULLETS = set()
# 원본이 쓰는 어두운 숫자 이모지(Font Emoji 묶음) 문서번호 -> 실제 글자
DARK_MAP = dict(zip([5972242455624422184, 5972016858172232144, 5971821523059610201, 5971817769258194545,
                     5969957361224260090, 5971997092732736072, 5971888820902171094, 5971986741861553104,
                     5971776709370844729, 5971845390192874542], "0123456789"))
DARK_MAP.update({5971790341597041607: "∞", 5972276360096257265: ".", 5972312119993963972: "%"})
SITE_URL = os.environ.get("SITE_URL", "https://bulltv24.com/")
SUPPORT_URL = os.environ.get("SUPPORT_URL", "")
FACES = os.environ.get("FACES", "keep")        # keep | remove  (구미호 얼굴 이모지)
ALL_DIGITS = os.environ.get("ALL_DIGITS", "") == "1"
LED = json.load(open(os.path.join(HERE, "led_ids.json")))  # 밝은 LED 숫자 프리미엄 이모지 (LedScreenEmoji)
RULES = [  # (정규식, 바꿀 문자열)  — 위에서부터 순서대로 적용
    (re.compile(r"[^\S\n]*가입코드[^\S\n]*ndtv\w*[^\S\n]*필수[^\S\n]*\n?", re.I), ""),
    (re.compile(r"누드\s*TV", re.I), "황소TV"),
    (re.compile(r"누드\s*티비"), "황소티비"),
    (re.compile(r"(?m)^[\ud800-\udfff\u200d\ufe0f\u20e3\u2600-\u27bf \t]+$\n?"), ""),  # 얼굴 이모지만 남은 줄 삭제
    (re.compile(r"(?m)^[ \t]+"), ""),      # 이모지를 뺀 자리에 남은 줄 앞 공백
    (re.compile(r"(?m)[ \t]+$"), ""),
    (re.compile(r"\n{3,}"), "\n\n"),
    (re.compile(r"\A\s+"), ""),
]


def apply_edits(s, ents, edits):
    """edits=[(start,end,대체문자열)] 를 적용하면서 엔티티 위치(UTF-16)를 같이 옮긴다. 길이가 0이 된 엔티티는 버린다."""
    if not edits:
        return s, ents
    edits = sorted((a, b, add_surrogate(r)) for a, b, r in edits)
    out, pos = [], 0
    for a, b, r in edits:
        out.append(s[pos:a]); out.append(r); pos = b
    out.append(s[pos:])

    def shift(off, end_side=False):
        d = 0
        for a, b, r in edits:
            if b <= off:
                d += len(r) - (b - a)
            elif a < off:
                d += (len(r) - (b - a)) if end_side else (a - off)
        return off + d

    new_ents = []
    for e, off, ln in ents:
        n_off, n_end = shift(off), shift(off + ln, True)
        if n_end > n_off:
            new_ents.append((e, n_off, n_end - n_off))
    return "".join(out), new_ents


def stylize(s, ents):
    """한눈에 보이게: 제목 문단(맨 위)과 마지막 문단(바로가기/문의)은 굵게, 가운데 혜택 문단은 인용 블록으로 묶는다."""
    def overlaps(a, b, cls):
        return any(isinstance(e, cls) and e.offset < b and e.offset + e.length > a for e in ents)
    out, pos = list(ents), 0
    parts = s.split("\n\n")
    for i, part in enumerate(parts):
        a, b = pos, pos + len(part)
        pos = b + 2
        if b <= a:
            continue
        if i == 0 or i == len(parts) - 1:
            if overlaps(a, b, types.MessageEntityBold):
                continue
            out.append(types.MessageEntityBold(offset=a, length=b - a))
        elif not overlaps(a, b, types.MessageEntityBlockquote):
            out.append(types.MessageEntityBlockquote(offset=a, length=b - a))
    return out


BULLS = json.load(open(os.path.join(HERE, "bull_ids.json"))) if os.path.exists(os.path.join(HERE, "bull_ids.json")) else []


def _load(name, default):
    pth = os.path.join(HERE, name)
    return json.load(open(pth)) if os.path.exists(pth) else default


ARROW_ID = 6064286774463570629   # 황소TV 금색 화살표 이모지 (텔레그램 로고 이모지와 같은 크기의 둥근 타일, 팩 hwangso_arrow_gold)
ARROW_PLACEHOLDER = "➡️"
FACE_IDS = set(_load("face_ids.json", []))   # 원본의 구미호 그림 조각 이모지 묶음 문서번호
TILES = _load("bull_tiles.json", None)      # 황소 그림 조각 {"s": [16][3][3], "b": [2][10]}
_sel = os.environ.get("PICTURES", "")       # 예: "2:8" -> 불스 스티커 3번째~8번째 6개만 사용
if TILES and _sel:
    _a, _b = (int(x) for x in _sel.split(":"))
    TILES = {"s": TILES["s"][_a:_b], "b": TILES["b"]}


def map_face_tiles(s, ents, seed):
    """구미호 그림 조각(3x3 그림 2개, 10x2 배너)을 같은 모양의 황소 그림 조각으로 바꾼다. {엔티티id: 새 문서번호} 반환."""
    if not TILES:
        return {}
    faces = sorted((o, l, e) for e, o, l in ents if isinstance(e, types.MessageEntityCustomEmoji) and e.document_id in FACE_IDS)
    lines, pos = [], 0   # 줄마다: 줄 전체가 그림 조각뿐이면 그룹(조각 목록)들의 목록, 아니면 None
    for ln in s.split("\n"):
        end = pos + len(ln)
        inline = [(o, l, e) for o, l, e in faces if pos <= o and o + l <= end]
        need = len([ch for ch in ln if ch not in " \t\u200b"])
        if inline and sum(l for _, l, _ in inline) == need:
            groups, cur, prev_end = [], [], None
            for o, l, e in inline:
                if prev_end is not None and o > prev_end:
                    groups.append(cur); cur = []
                cur.append(e); prev_end = o + l
            groups.append(cur)
            lines.append(groups)
        else:
            lines.append(None)
        pos = end + 1
    mapping, blk, i = {}, 0, 0
    while i < len(lines):
        if lines[i] is None:
            i += 1; continue
        j = i
        shape = [len(g) for g in lines[i]]
        while j + 1 < len(lines) and lines[j + 1] and [len(g) for g in lines[j + 1]] == shape:
            j += 1
        run = lines[i:j + 1]
        rows = len(run)
        for g, w in enumerate(shape):
            if w == 3 and rows == 3:
                k = (seed + blk * 2 + g) % len(TILES["s"])
                for r in range(3):
                    for c in range(3):
                        mapping[id(run[r][g][c])] = TILES["s"][k][r][c]
            elif w == 10 and rows == 2 and len(shape) == 1:
                for r in range(2):
                    for c in range(10):
                        mapping[id(run[r][0][c])] = TILES["b"][r][c]
        blk += 1; i = j + 1
    return mapping


def insert_bull_rows(s, ents, seed):
    """혜택 문단(가운데 문단) 맨 앞에 황소 이모지 줄을 넣는다. 원본의 구미호 줄 자리에 해당한다."""
    if not BULLS:
        return s, ents
    parts = s.split("\n\n")
    pos, ins = 0, []
    for i, part in enumerate(parts):
        if 0 < i < len(parts) - 1 and part:
            row, items = "", []
            for t in range(3):
                b = BULLS[(seed + i + t) % len(BULLS)]
                ch = add_surrogate(b["alt"])
                items.append((len(row), len(ch), b["id"])); row += ch
            ins.append((pos, row + "\n", items))
        pos += len(part) + 2
    if not ins:
        return s, ents
    out, last, new_ents, cum = [], 0, [], 0
    starts = []
    for p, row, items in ins:
        out.append(s[last:p]); out.append(row); last = p
        starts.append((p, len(row), cum, items)); cum += len(row)
    out.append(s[last:])
    res = []
    for e, off, ln in ents:
        n_off, n_len = off, ln
        for p, L, _, _ in starts:
            if p < off:
                n_off += L
            elif p == off:
                if isinstance(e, types.MessageEntityBlockquote):
                    n_len += L
                else:
                    n_off += L
            elif off < p < off + ln:
                n_len += L
        res.append((e, n_off, n_len))
    for p, L, before, items in starts:
        base = p + before
        for o, ln, did in items:
            res.append((types.MessageEntityCustomEmoji(offset=base + o, length=ln, document_id=did), base + o, ln))
    return "".join(out), res


_CLUSTER = r"(?:[\ud800-\udbff][\udc00-\udfff]|[\u2600-\u27bf\u2b50])\ufe0f?(?:\u200d(?:[\ud800-\udbff][\udc00-\udfff]|[\u2600-\u27bf])\ufe0f?)*"
_ROW_RE = re.compile(r"^%s(?: ?%s)*$" % (_CLUSTER, _CLUSTER))


def normalize_tile_rows(s, ents):
    """얼굴 조각 줄(이모지만 있는 줄, 3+3 또는 10칸)을 '이모지 하나 = 조각 하나'로 다시 쓰고 조각 엔티티를 새로 단다."""
    if not FACE_IDS:
        return s, ents
    any_id = next(iter(FACE_IDS))
    ph = add_surrogate("\U0001f600")
    pos = 0
    while pos <= len(s):
        end = s.find("\n", pos)
        end = len(s) if end < 0 else end
        ln = s[pos:end]
        face_in = [x for x in ents if isinstance(x[0], types.MessageEntityCustomEmoji) and x[0].document_id in FACE_IDS
                   and pos <= x[1] and x[1] + x[2] <= end]
        if ln and face_in and _ROW_RE.match(ln):
            groups = [len(re.findall(_CLUSTER, g)) for g in ln.split(" ") if g]
            if groups in ([3, 3], [10]):
                new = " ".join(ph * n for n in groups)
                ents = [x for x in ents if not (pos <= x[1] and x[1] + x[2] <= end)]
                s, ents = apply_edits(s, ents, [(pos, end, del_surrogate(new))])
                o = pos
                for n in groups:
                    for _ in range(n):
                        ents.append((types.MessageEntityCustomEmoji(offset=o, length=2, document_id=any_id), o, 2)); o += 2
                    o += 1
                end = pos + len(new)
        pos = end + 1
    return s, ents


def rebrand_with_entities(text, entities, style=False, seed=0):
    s = add_surrogate(text)
    ents = [(e, e.offset, e.length) for e in (entities or [])]
    # 1) 원본에서 숫자로 쓰인 어두운 프리미엄 이모지 -> 연필 숫자 이모지로 문서번호만 교체 (원본과 같은 자리)
    #    묶음에 없는 % . 같은 기호는 일반 글자로 되돌린다
    plain = []
    for e, o, l in ents:
        if isinstance(e, types.MessageEntityCustomEmoji) and e.document_id in DARK_MAP:
            ch = DARK_MAP[e.document_id]
            if ch.isdigit():
                e.document_id = LED["digits"][int(ch)]
            elif ch == "%" and LED.get("percent"):
                e.document_id = LED["percent"]
            elif ch == "." and LED.get("dot"):
                e.document_id = LED["dot"]
            else:
                plain.append((e, o, l, ch))
    ents = [x for x in ents if all(x[0] is not q[0] for q in plain)]
    s, ents = apply_edits(s, ents, [(o, o + l, ch) for _, o, l, ch in plain])
    # 2) 얼굴(구미호) 이모지: FACES=keep(기본)이면 원본 그대로 두고, remove 이면 글자째 뺀다
    chars = {id(e): del_surrogate(s[o:o + l]) for e, o, l in ents if isinstance(e, types.MessageEntityCustomEmoji)}
    digit_ids = set(LED["digits"]) | {LED.get("percent"), LED.get("dot")}
    if FACES == "map":   # 그림 줄을 모양(3+3 / 10)으로 다시 세워서, 원본 엔티티가 어긋나 있어도 변환되게 한다
        s, ents = normalize_tile_rows(s, ents)
    if FACES in ("remove", "map"):
        mapped = map_face_tiles(s, ents, seed) if FACES == "map" else {}
        for e, o, l in ents:
            if id(e) in mapped:
                e.document_id = mapped[id(e)]
        s, ents = apply_edits(s, ents, [(o, o + l, "") for e, o, l in ents
                                        if isinstance(e, types.MessageEntityCustomEmoji)
                                        and id(e) not in mapped
                                        and e.document_id not in digit_ids and chars[id(e)] not in KEEP_CUSTOM])
    # 3) 문구 치환
    for rx, rep in RULES:
        if FACES == "map" and "ud800" in rx.pattern:   # 그림 조각 줄은 지우지 않는다
            continue
        s, ents = apply_edits(s, ents, [(m.start(), m.end(), rep) for m in rx.finditer(s)])
    # 링크: 바로가기 -> 황소TV 사이트, 이벤트문의 -> 황소TV 문의 계정(.env SUPPORT_URL, 없으면 링크 제거)
    fixed = []
    for e, off, ln in ents:
        if isinstance(e, types.MessageEntityTextUrl):
            label = del_surrogate(s[off:off + ln])
            if "바로가기" in label:
                e.url = SITE_URL
            elif "이벤트문의" in label or "문의" in label:
                if not SUPPORT_URL:
                    continue            # 누드티비 문의 계정으로 가는 링크는 살리지 않는다
                e.url = SUPPORT_URL
            else:
                e.url = bot.rebrand(e.url)
        fixed.append((e, off, ln))
    ents = fixed
    if style and FACES == "remove":
        s, ents = insert_bull_rows(s, ents, seed)
    if style:   # 맨 아래 "바로가기" 줄 앞에 프리미엄 화살표 이모지
        starts = [m.start() for m in re.finditer(r"(?m)^황소티비 바로가기", s)]
        ins = add_surrogate(ARROW_PLACEHOLDER + " ")
        s, ents = apply_edits(s, ents, [(a, a, ARROW_PLACEHOLDER + " ") for a in starts])
        for k, a in enumerate(starts):
            ents.append((types.MessageEntityCustomEmoji(offset=a + k * len(ins), length=len(add_surrogate(ARROW_PLACEHOLDER)),
                                                         document_id=ARROW_ID), a + k * len(ins), len(add_surrogate(ARROW_PLACEHOLDER))))
    res = []
    for e, off, ln in ents:
        e.offset, e.length = off, ln
        res.append(e)
    # 4) (선택) 본문의 일반 숫자까지 전부 이모지로: ALL_DIGITS=1 일 때만
    if ALL_DIGITS:
        marks = [(i, m) for i, m in enumerate(s) if m.isascii() and m.isdigit()]
        edits = [(i, i + 1, f"{m}\ufe0f\u20e3") for i, m in marks]
        s, res2 = apply_edits(s, [(e, e.offset, e.length) for e in res], edits)
        res = []
        for e, off, ln in res2:
            e.offset, e.length = off, ln
            res.append(e)
        added = 0
        for (i, m), (_, _, rep) in zip(marks, edits):
            res.append(types.MessageEntityCustomEmoji(offset=i + added, length=len(rep), document_id=LED["digits"][int(m)]))
            added += len(rep) - 1
    if style:
        res = stylize(s, res)
    return del_surrogate(s), res


def patch_banner(src, dst):
    """왼쪽 위 '누드TV' 뱃지(약 3~31%, 4~12%)를 황소TV 로고로 덮는다."""
    im = Image.open(src).convert("RGB")
    w, h = im.size
    x0, y0, x1, y1 = int(w * 0.03), int(h * 0.035), int(w * 0.315), int(h * 0.125)
    logo = Image.open(LOGO).convert("RGB")
    bw, bh = x1 - x0, y1 - y0
    scale = min(bw / logo.width, bh / logo.height)
    lw, lh = int(logo.width * scale), int(logo.height * scale)
    plate = Image.new("RGB", (bw, bh), logo.getpixel((3, 3)))
    plate.paste(logo.resize((lw, lh), Image.LANCZOS), ((bw - lw) // 2, (bh - lh) // 2))
    im.paste(plate, (x0, y0))
    im.save(dst, quality=95)


def partner_name(raw):
    """캡션에서 업체 이름(아이스, 레고 …)을 뽑는다."""
    m = re.search(r'보증업체\s*"\s*(.+?)\s*"', raw) or re.search(r'"\s*(.+?)\s*"를 소개합니다', raw)
    return m.group(1) if m else None


def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def save_state(st):
    json.dump(st, open(STATE, "w"))


def digits_to_premium(text):
    """글 속 숫자(키캡 숫자 포함)를 프리미엄 연필 숫자로. (새 글자, 엔티티 목록) 반환."""
    t = re.sub(r"([0-9])\ufe0f?\u20e3", r"\1", text)
    out, ents = "", []
    for ch in t:
        if ch.isdigit() and ch.isascii():
            ents.append(types.MessageEntityCustomEmoji(offset=len(add_surrogate(out)), length=3, document_id=LED["digits"][int(ch)]))
            out += ch + "\ufe0f\u20e3"
        else:
            out += ch
    return out, ents


async def premium_digits(client, tgt, msg_id, text):
    out, ents = digits_to_premium(text)
    if ents:
        await client.edit_message(tgt, msg_id, out, formatting_entities=ents, link_preview=False)


_LAST = {}
MERGE = os.environ.get("MERGE_BUTTON", "1") == "1"


async def merge_button(client, tgt, lp, intro, rows):
    """방금 올린 사진 글(프리미엄 이모지 캡션)에 소개 문구를 한 문단 넣고 링크 버튼을 달아 한 게시물로 만든다."""
    text, ents = lp["text"], lp["ents"]
    intro = (intro or "").strip()
    s = add_surrogate(text)
    p = s.find(add_surrogate(ARROW_PLACEHOLDER + " 황소티비 바로가기"))
    if intro and p >= 0:
        dtext, dents = digits_to_premium(intro)
        ins = dtext + "\n\n"
        if len(text) + len(ins) <= 1000:                  # 사진 설명 글자 수 제한(1024)
            s2, t2 = apply_edits(s, [(e, e.offset, e.length) for e in ents], [(p, p, ins)])
            new = []
            for e, off, ln in t2:
                e.offset, e.length = off, ln
                new.append(e)
            for e in dents:
                e.offset += p
                new.append(e)
            text, ents = del_surrogate(s2), new
    await client.edit_message(tgt, lp["id"], text, formatting_entities=ents, link_preview=False)
    r = bot.api("editMessageReplyMarkup", chat_id=bot.TARGET, message_id=lp["id"], reply_markup={"inline_keyboard": rows})
    if not r.get("ok"):
        raise RuntimeError(r.get("description"))


VAULT = _load("vault.json", {}).get("channel_id")
_ANIM = {}


async def vault_anim(client, name):
    """업체 이름에 맞는 보관함 글(움직이는 배너)의 미디어를 돌려준다. 없거나 못 읽으면 None (기존 사진 방식으로)."""
    if not name or not VAULT:
        return None
    if name in _ANIM and time.time() - _ANIM[name][1] < 3600:
        return _ANIM[name][0]
    mid = next((p.get("msg_id") for p in _load("vault_posts.json", []) if p.get("name") == name), None)
    media = None
    if mid:
        try:
            vm = await client.get_messages(types.PeerChannel(abs(int(VAULT)) - 10**12), ids=int(mid))
            if vm and vm.document and any(isinstance(a, types.DocumentAttributeAnimated) for a in vm.document.attributes):
                media = vm.media
        except Exception as e:
            print(f"보관함 배너 읽기 실패 {name}: {type(e).__name__} {e}")
    _ANIM[name] = (media, time.time())
    return media


CHAT_URL = "https://t.me/bulltv2028"


def partner_rows(rows):
    """업체 글(○○ 방문하기 버튼)이면 예약 게시 글과 똑같이 둘째 줄에 「이벤트 문의 · 황소TV 대화방」을 붙인다."""
    urls = {p.get("button_text"): p.get("button_url") for p in _load("vault_posts.json", [])}
    rows = [[dict(b, url=urls.get(b["text"]) or b["url"]) for b in r] for r in rows]   # 방문 주소는 보관함 목록(제휴사정보 시트 기준)으로 통일
    flat = [b["text"] for r in rows for b in r]
    if any("방문하기" in t for t in flat) and not any("이벤트 문의" in t for t in flat):
        rows = rows + [[{"text": "🎁 이벤트 문의", "url": SUPPORT_URL or "https://t.me/NUDETVcs"},
                        {"text": "💬 황소TV 대화방", "url": CHAT_URL}]]
    return rows


async def handle(client, tgt, m):
    raw = m.raw_text or ""
    if m.photo:
        if "소개합니다" not in raw:
            print(f"#{m.id} 건너뜀 (이미지 전체에 누드TV 문구가 있어 교체 불가)")
            return
        text, ents = rebrand_with_entities(raw, m.entities, style=True, seed=m.id)
        name = partner_name(raw)
        anim = await vault_anim(client, name)
        if anim is not None:      # 보관함에 움직이는 배너(GIF)가 있으면 사진 대신 그걸로 올린다
            if DRY:
                print(f"#{m.id} [dry-run] 움직이는 배너 사용: {name}")
                return
            sent = await client.send_file(tgt, anim, caption=text, formatting_entities=ents)
            _LAST["photo"] = {"id": sent.id, "text": text, "ents": ents, "t": time.time()}
            print(f"#{m.id} 게시(움직이는 배너 {name})")
            return
        banner = os.path.join(HERE, "assets", "banners", f"{name}.jpg") if name else None
        if banner and os.path.exists(banner):      # 해당 업체용으로 새로 만든 배너가 있으면 그 사진으로 교체
            dst = banner
            if DRY:
                print(f"#{m.id} [dry-run] 업체 배너 사용: {banner}")
                return
        else:
            tmp = tempfile.mkdtemp()
            src = await m.download_media(os.path.join(tmp, "src.jpg"))
            dst = os.path.join(tmp, "out.jpg")
            patch_banner(src, dst)
            if DRY:
                keep = f"/tmp/hw/out_{m.id}.jpg"
                os.replace(dst, keep)
                print(f"#{m.id} [dry-run] 사진+캡션 -> {keep}\n{text[:200]!r}")
                return
        sent = await client.send_file(tgt, dst, caption=text, formatting_entities=ents)
        _LAST["photo"] = {"id": sent.id, "text": text, "ents": ents, "t": time.time()}
        print(f"#{m.id} 게시(사진)")
    elif m.sticker:
        return
    elif raw and m.buttons:
        rows = []
        for row in m.buttons:
            r = [{"text": bot.rebrand(b.text), "url": bot.rebrand(b.url)} for b in row if getattr(b, "url", None)]
            if r:
                rows.append(r)
        rows = partner_rows(rows)
        text, _ = rebrand_with_entities(raw, None)
        p = {"id": m.id, "text": html.escape(text), "buttons": rows, "photo": None, "video": None}
        if DRY:
            print(f"#{m.id} [dry-run] 버튼 글: {text!r} {rows}")
            return
        lp = _LAST.get("photo")
        if MERGE and rows and lp and time.time() - lp["t"] < 600:   # 방금 올린 사진 글에 버튼을 달아 한 게시물로
            try:
                await merge_button(client, tgt, lp, text, rows)
                _LAST.pop("photo", None)
                print(f"#{m.id} 사진 글에 버튼을 합쳐 한 게시물로 게시")
                return
            except Exception as e:
                print(f"#{m.id} 합치기 실패({type(e).__name__} {e}) -> 따로 게시")
        sid = bot.next_sticker(m.id)  # 사진 글과 버튼 글 사이(가운데)에 황소 스티커
        if sid:
            bot.api("sendSticker", chat_id=bot.TARGET, sticker=sid)
            await asyncio.sleep(1)
        body = html.escape(text)
        r = bot.api("sendMessage", chat_id=bot.TARGET, text=body, parse_mode="HTML",
                    reply_markup={"inline_keyboard": rows} if rows else None, disable_web_page_preview=True)
        print(f"#{m.id} 게시(버튼 글)", "OK" if r.get("ok") else r.get("description"))
        if r.get("ok"):   # 봇 글에는 프리미엄 이모지를 못 넣으므로 계정으로 고쳐서 숫자를 프리미엄 숫자로 (버튼은 유지됨)
            try:
                await premium_digits(client, tgt, r["result"]["message_id"], text)
            except Exception as e:
                print(f"#{m.id} 숫자 교체 실패: {type(e).__name__} {e}")
    elif raw:
        text, ents = rebrand_with_entities(raw, m.entities)
        if DRY:
            print(f"#{m.id} [dry-run] 텍스트: {text[:100]!r}")
            return
        await client.send_message(tgt, text, formatting_entities=ents, link_preview=False)
        print(f"#{m.id} 게시(텍스트)")


async def main():
    client = TelegramClient(os.path.join(HERE, "hwangso"), int(os.environ["API_ID"]), os.environ["API_HASH"])
    await client.start()
    await client.get_dialogs()
    tgt = await client.get_entity(types.PeerChannel(abs(TARGET_ID) - 10**12))
    fails = 0
    while True:
        try:
            st = load_state()
            if "last" not in st:
                latest = [m async for m in client.iter_messages(SOURCE, limit=max(BACKFILL, 1))]
                st["last"] = (min(x.id for x in latest) - 1) if BACKFILL else latest[0].id
                if not DRY:
                    save_state(st)
                print("기준점:", st["last"])
            new = [m async for m in client.iter_messages(SOURCE, min_id=st["last"], reverse=True, limit=100)]
            for m in new:
                try:
                    await handle(client, tgt, m)
                except ConnectionError:
                    raise          # 연결 문제면 이 글을 건너뛰지 않고 다음 주기에 다시 시도
                except Exception as e:
                    print(f"#{m.id} 오류:", type(e).__name__, e)
                st["last"] = m.id
                if not DRY:
                    save_state(st)
                await asyncio.sleep(2)
            fails = 0
            try:
                await para_notice.tick(client)   # 파라존 돌발 시간 안내 (PARA_LIVE=1 일 때만 동작)
            except Exception as e:
                print("돌발 안내 오류:", type(e).__name__, e)
        except Exception as e:
            print("오류:", type(e).__name__, e)
            fails += 1
            if fails >= 3 and not ONCE:   # 3분 넘게 계속 실패하면 스스로 종료 -> launchd 가 새로 띄워 연결을 복구한다
                print("연속 오류로 재시작합니다")
                os._exit(1)
        if ONCE:
            break
        await asyncio.sleep(bot.INTERVAL)
    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
