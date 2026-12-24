"""한 번만 하는 배너 교체 (GitHub Actions 시작 때, 봇들이 켜지기 전에 실행).
deploy/oneshot.json 의 id 가 oneshot_done.txt 에 없으면:
 1) 보관함의 그 업체 글(vault_posts.json msg_id) 미디어를 새 움직이는 배너로 바꾼다 (캡션·버튼 유지)
 2) 채널에 이미 올라간 그 업체 소개 글(최근 N개)의 미디어도 같은 배너로 바꾼다
끝나면 id 를 oneshot_done.txt 에 적어 다시 하지 않는다."""
import asyncio, json, os, re
from telethon import TelegramClient, types

H = os.path.dirname(os.path.abspath(__file__)); os.chdir(H)
for l in open(".env", encoding="utf-8"):
    if "=" in l and not l.startswith("#"):
        k, v = l.strip().split("=", 1); os.environ.setdefault(k, v)
task = json.load(open("deploy/oneshot.json"))
done = open("oneshot_done.txt").read().split() if os.path.exists("oneshot_done.txt") else []
if task["id"] in done:
    print("이미 한 작업", task["id"]); raise SystemExit
name, anim, scan = task["name"], task["anim"], int(task.get("scan", 300))
ATTR = [types.DocumentAttributeVideo(duration=4, w=1024, h=1024, supports_streaming=True), types.DocumentAttributeAnimated()]


def peer(cid):
    return types.PeerChannel(abs(int(cid)) - 10**12)


async def main():
    c = TelegramClient("hwangso", int(os.environ["API_ID"]), os.environ["API_HASH"])
    await c.connect()
    if not await c.is_user_authorized():
        print("세션 로그인 안 됨 - 중단"); return False
    up = await c.upload_file(anim)            # 한 번 올려 두고 여러 글에 같이 쓴다
    ok = True
    vault = json.load(open("vault.json"))["channel_id"]
    mid = next(p["msg_id"] for p in json.load(open("vault_posts.json")) if p["name"] == name)
    try:
        await c.edit_message(peer(vault), mid, file=up, attributes=ATTR); print("보관함 교체", mid)
    except Exception as e:
        ok = False; print("보관함 교체 실패", mid, type(e).__name__, e)
    n = 0
    async for m in c.iter_messages(peer(os.environ["TARGET_CHAT"]), limit=scan):
        if not m.media or isinstance(m.media, types.MessageMediaWebPage):
            continue
        mm = re.search(r'보증업체\s*"\s*(.+?)\s*"', m.raw_text or "")
        if mm and mm.group(1) == name:
            try:
                await c.edit_message(m.peer_id, m.id, file=up, attributes=ATTR); n += 1; print("채널 교체", m.id)
            except Exception as e:
                print("채널 건너뜀", m.id, type(e).__name__, e)
            await asyncio.sleep(1.5)
    print("채널 교체 수", n)
    await c.disconnect()
    return ok

if asyncio.run(main()):
    with open("oneshot_done.txt", "a") as f:
        f.write(task["id"] + "\n")
