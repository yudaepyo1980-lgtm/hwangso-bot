"""한 번만 하는 보관함·채널 미디어 되돌리기 (GitHub Actions 시작 때, 봇들이 켜지기 전에 실행).
deploy/oneshot.json: {"id", "name", "new": 잘못 들어갔을 수 있는 파일, "old": 되돌릴 파일, "scan": 채널 최근 글 수}
보관함 그 업체 글과 채널 최근 글 중, 미디어 크기가 "new" 파일과 같은 것만 "old" 로 되돌린다. 바꾸지 않은 글은 그대로 둔다.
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
name, NEW, OLD, scan = task["name"], os.path.getsize(task["new"]), task["old"], int(task.get("scan", 300))
ATTR = [types.DocumentAttributeVideo(duration=4, w=1024, h=1024, supports_streaming=True), types.DocumentAttributeAnimated()]


def peer(cid):
    return types.PeerChannel(abs(int(cid)) - 10**12)


def size(m):
    return getattr(getattr(m, "document", None), "size", None)


async def main():
    c = TelegramClient("hwangso", int(os.environ["API_ID"]), os.environ["API_HASH"])
    await c.connect()
    if not await c.is_user_authorized():
        print("세션 로그인 안 됨 - 중단"); return False
    up = None
    vault = json.load(open("vault.json"))["channel_id"]
    mid = next(p["msg_id"] for p in json.load(open("vault_posts.json")) if p["name"] == name)
    vm = await c.get_messages(peer(vault), ids=mid)
    print("보관함 글", mid, "미디어 크기", size(vm), "(새 배너 크기", NEW, ")")
    if size(vm) == NEW:
        up = await c.upload_file(OLD)
        await c.edit_message(peer(vault), mid, file=up, attributes=ATTR); print("보관함 되돌림", mid)
    n = 0
    async for m in c.iter_messages(peer(os.environ["TARGET_CHAT"]), limit=scan):
        mm = re.search(r'보증업체\s*"\s*(.+?)\s*"', m.raw_text or "")
        if mm and mm.group(1) == name and size(m) == NEW:
            up = up or await c.upload_file(OLD)
            try:
                await c.edit_message(m.peer_id, m.id, file=up, attributes=ATTR); n += 1; print("채널 되돌림", m.id)
            except Exception as e:
                print("채널 되돌리기 실패", m.id, type(e).__name__, e)
            await asyncio.sleep(1.5)
    print("채널 되돌린 수", n)
    await c.disconnect()
    return True

if asyncio.run(main()):
    with open("oneshot_done.txt", "a") as f:
        f.write(task["id"] + "\n")
