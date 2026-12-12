"""라이브 글 프리미엄 이모지 입히기.
스포츠 봇은 프리미엄 이모지를 못 쓰므로, 봇이 만든 글 내용을 premium_queue.json 에 적어 두면
이 프로그램이 주인 계정(프리미엄)으로 채널 글을 고쳐 프리미엄 이모지를 입힌다. 버튼은 그대로 남는다.
너무 자주 고치면 계정에 제한이 걸릴 수 있어 글마다 최소 MIN_GAP 초 간격으로만 고친다(종료 글은 바로)."""
import asyncio, json, os, re, time

HERE = os.path.dirname(os.path.abspath(__file__))
for l in open(os.path.join(HERE, ".env")):
    if "=" in l and not l.startswith("#"):
        k, v = l.strip().split("=", 1)
        os.environ.setdefault(k, v)

from telethon import TelegramClient, errors, types
from telethon.extensions import html as thtml

QUEUE = os.path.join(HERE, "premium_queue.json")
EMOJI = os.path.join(HERE, "premium_emoji.json")
TARGET = int(os.environ.get("PREMIUM_TARGET", "-1004295581673"))
MIN_GAP = 90


def load(p, d):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return d


def premium(txt, pe):
    keys = sorted(pe, key=len, reverse=True)
    pat = re.compile("|".join(re.escape(k) + "️?" for k in keys))
    return pat.sub(lambda m: f'<tg-emoji emoji-id="{pe[m.group(0).rstrip(chr(0xFE0F))]}">{m.group(0)}</tg-emoji>', txt)


async def main():
    c = TelegramClient(os.path.join(HERE, "premium"), int(os.environ["API_ID"]), os.environ["API_HASH"])
    await c.start()
    ch = await c.get_entity(types.PeerChannel(abs(TARGET) - 10 ** 12))
    applied, last = {}, {}
    print("프리미엄 이모지 편집기 시작", flush=True)
    while True:
        if not c.is_connected():
            # 연결이 끊긴 채 다시 붙지 못하면 편집이 계속 실패만 한다(2026-12-05 사례).
            # 종료하면 launchd(KeepAlive)가 바로 다시 켜서 새로 연결한다.
            print("텔레그램 연결 끊김 - 다시 시작합니다", flush=True)
            raise SystemExit(1)
        q = load(QUEUE, {})
        pe = load(EMOJI, {})
        now = time.time()
        for mid, it in list(q.items()):
            if now - it.get("t", now) > 86400:
                continue
            if applied.get(mid) == it["text"]:
                continue
            if not it.get("final") and now - last.get(mid, 0) < MIN_GAP:
                continue
            text, ents = thtml.parse(premium(it["text"], pe))
            try:
                await c.edit_message(ch, int(mid), text, formatting_entities=ents, link_preview=False)
                applied[mid] = it["text"]
                last[mid] = time.time()
            except errors.MessageNotModifiedError:
                applied[mid] = it["text"]
            except errors.FloodWaitError as e:
                print("잠시 제한, 기다림", e.seconds, flush=True)
                await asyncio.sleep(e.seconds + 5)
            except ConnectionError as e:
                print("편집 실패(연결 끊김) - 다시 시작합니다", mid, e, flush=True)
                raise SystemExit(1)
            except Exception as e:
                print("편집 실패", mid, type(e).__name__, e, flush=True)
                applied[mid] = it["text"]          # 같은 내용으로 계속 재시도하지 않는다
            await asyncio.sleep(3)
        # 오래된 항목 정리
        if any(now - it.get("t", now) > 86400 for it in q.values()):
            q = {k: v for k, v in q.items() if now - v.get("t", now) <= 86400}
            json.dump(q, open(QUEUE, "w", encoding="utf-8"), ensure_ascii=False)
        await asyncio.sleep(15)


asyncio.run(main())
