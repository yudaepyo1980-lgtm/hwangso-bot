"""황소TV 파트너스 채널 일일보고 - 매일 9시 정각(한국시간) 게시. 깃허브 실행(gh_run.sh)에서 계속 켜져 있음.

8:50 에 공유 시트(제휴사·가입일만)를 읽어 사진·글을 미리 만들어 두고,
9:00:00 이 되는 순간 봇으로 ① 일자별 인원보고 ② 업체별 인원보고 를 올린다.
실행이 9시 이후에 시작됐으면(재시작 공백 등) 그날 것을 바로 올린다(21시까지).
같은 날짜는 out_partners/posted.json 으로 한 번만 올린다.
게시 뒤에는 10분마다 시트를 다시 읽어, 최근 7일 글의 숫자가 바뀌었으면 올린 글의 사진·글을 고친다.
"""
import base64
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import time
import traceback

import partners_report as pr

POST_AT = dt.time(9, 0, 0)
PREP_AT = dt.time(8, 50, 0)
CHECK_EVERY = 600                 # 올린 글 숫자 확인 간격(초)
FIX_DAYS = 7                      # 최근 며칠 글까지 고칠지
LATEST = dt.time(21, 0, 0)        # 이 시각이 지나면 그날 것은 건너뜀
POSTED = os.path.join(pr.OUT, "posted.json")
ON_GITHUB = bool(os.environ.get("GITHUB_ACTIONS"))
DATA = "repos/yudaepyo1980-lgtm/hwangso-bot-data"
REC = "files/out_partners/posted.json"


def log(*a):
    print(dt.datetime.now(pr.KST).strftime("%m-%d %H:%M:%S"), *a, flush=True)


def posted():
    return json.load(open(POSTED)) if os.path.exists(POSTED) else {}


def at(d, t):
    return dt.datetime.combine(d, t, tzinfo=pr.KST)


def sleep_until(when):
    while True:
        left = (when - dt.datetime.now(pr.KST)).total_seconds()
        if left <= 0:
            return
        time.sleep(min(left, 30) if left > 1 else left)


def save_posted(p):
    with open(POSTED + ".tmp", "w") as f:
        json.dump(p, f)
    os.replace(POSTED + ".tmp", POSTED)


def done(day):
    """일자별·업체별 두 글이 모두 올라갔는지 (예전 기록은 숫자 하나)."""
    rec = posted().get(day.isoformat())
    return rec is not None and (not isinstance(rec, dict) or "comp" in rec)


def merge_remote():
    """늦게 올리게 됐을 때, 맥 예비 작업이 먼저 올린 기록이 있으면 가져온다 (중복 방지)."""
    if not ON_GITHUB:
        return
    subprocess.run(["git", "-C", "/tmp/data", "fetch", "-q", "origin"], check=True, timeout=60)
    r = subprocess.run(["git", "-C", "/tmp/data", "show", "@{u}:" + REC], capture_output=True, text=True, check=True, timeout=60)
    p = json.loads(r.stdout)
    for k, v in posted().items():
        p[k] = {**p[k], **v} if isinstance(v, dict) and isinstance(p.get(k), dict) else v
    save_posted(p)


def signature(day, days, per_comp):
    """글에 나가는 숫자들의 지문 (일자별 인원 + 그날 업체별 인원 + 전월 비교)."""
    data = [[n for _, n in days], sorted(pr.EXTRA["yday_comp"].items()), pr.EXTRA["prev_total"]]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()[:16]


def fix_posts(rows, pending, only=None):
    """시트 숫자가 바뀐 글을 고친다. 입력 도중에 여러 번 고치지 않게, 같은 값이 두 번 연속 보일 때만 고친다."""
    today = dt.datetime.now(pr.KST).date()
    for key in sorted(posted()):
        rec, day = posted()[key], dt.date.fromisoformat(key)
        if not isinstance(rec, dict) or "comp" not in rec or (today - day).days > FIX_DAYS or (only and key not in only):
            continue
        days, per_comp = pr.summarize(rows, day)
        sig, total = signature(day, days, per_comp), sum(n for _, n in days)
        if not only:
            if "sig" not in rec:                        # 예전 기록: 지금 값을 기준으로 삼음
                p = posted(); p[key].update(sig=sig, total=total); save_posted(p)
                continue
            if sig == rec["sig"]:
                pending.pop(key, None)
                continue
            if total < rec.get("total", 0) * 0.8:       # 시트를 덜 읽은 것일 수 있어 크게 줄면 건드리지 않음
                log("숫자가 크게 줄어 고치지 않음", key, rec.get("total"), "->", total)
                continue
            if pending.get(key) != sig:
                pending[key] = sig
                continue
        daily, comp_pngs = pr.make_images(day, days, per_comp)
        n_old = rec.get("comp_n", 1)
        if len(comp_pngs) != n_old:
            log("업체별 사진 장수가 달라 고칠 수 있는 장만 고침", key, n_old, "->", len(comp_pngs))
        jobs = [(rec["daily"], daily, pr.build_caption(day, days, per_comp))]
        jobs += [(rec["comp"] + i, png, pr.build_comp_caption(day, per_comp) if i == 0 else None)
                 for i, png in enumerate(comp_pngs[:n_old])]
        try:
            for mid, png, cap in jobs:
                r = pr.edit_photo(mid, png, cap)
                if not r.get("ok"):
                    raise RuntimeError(f"{mid}: {r.get('description')}")
        except Exception as e:                          # 한 글이 안 고쳐져도 다른 날짜는 계속 확인
            log("글 고치기 실패 - 다음에 다시", key, e)
            continue
        p = posted(); p[key].update(sig=sig, total=total, fixed=dt.datetime.now(pr.KST).isoformat(timespec="seconds")); save_posted(p)
        pending.pop(key, None)
        log("글 고침", key, "누적", total, "그날", days[-1][1])


def idle_until(when, pending):
    """when 까지 기다리면서 올린 글의 숫자를 확인한다. when 5분 전부터는 확인하지 않아 정각 게시를 방해하지 않는다."""
    while True:
        left = (when - dt.datetime.now(pr.KST)).total_seconds()
        if left <= CHECK_EVERY + 300:
            return sleep_until(when)
        try:
            fix_posts(pr.fetch_rows(), pending)
        except Exception:
            log("올린 글 확인 실패 - 다음에 다시\n" + traceback.format_exc())
        sleep_until(dt.datetime.now(pr.KST) + dt.timedelta(seconds=CHECK_EVERY))


def prepare(day):
    rows = pr.fetch_rows()
    days, per_comp = pr.summarize(rows, day)
    os.makedirs(pr.OUT, exist_ok=True)
    daily, comp_pngs = pr.make_images(day, days, per_comp)
    cap = pr.build_caption(day, days, per_comp)
    cap2 = pr.build_comp_caption(day, per_comp)
    log("준비 완료", day, "누적", sum(n for _, n in days), "어제", days[-1][1] if days else 0, "업체별", len(comp_pngs), "장")
    info = {"sig": signature(day, days, per_comp), "total": sum(n for _, n in days), "comp_n": len(comp_pngs)}
    return daily, cap, comp_pngs, cap2, info


def publish(day, daily, cap, comp_pngs, cap2, info):
    """두 글을 올린다. 일자별만 올라간 상태면 업체별만 이어서 올린다."""
    key = day.isoformat()
    rec = posted().get(key)
    if not rec:
        r1 = pr.send_photo(daily, cap)
        if not r1.get("ok"):
            raise RuntimeError(f"일자별 실패: {r1.get('description')}")
        rec = {"daily": r1["result"]["message_id"], "at": dt.datetime.now(pr.KST).isoformat(timespec="seconds"), **info}
        save_posted({**posted(), key: rec})          # 일자별만 올라가도 기록 (중복 방지)
    if "comp" not in rec:
        r2 = pr.send_photo(comp_pngs[0], cap2) if len(comp_pngs) == 1 else pr.send_album(comp_pngs, cap2)
        if not r2.get("ok"):
            raise RuntimeError(f"업체별 실패: {r2.get('description')}")
        rec = {**rec, "comp": r2["result"]["message_id"], "comp_n": info["comp_n"]}
        save_posted({**posted(), key: rec})
    if ON_GITHUB:
        open("/tmp/save_now", "w").close()           # 게시 기록을 바로 저장소에 남김
    log("게시 완료", day, rec)


def refresh(day, made, when):
    """9시 전까지 시트를 몇 번 더 읽어, 그 사이 입력된 가입자를 반영한다."""
    for before in (300, 120):
        t = when - dt.timedelta(seconds=before)
        if dt.datetime.now(pr.KST) >= t:
            continue
        sleep_until(t)
        try:
            days, per_comp = pr.summarize(pr.fetch_rows(), day)
            if signature(day, days, per_comp) != made[-1]["sig"] and sum(n for _, n in days) >= made[-1]["total"] * 0.8:
                made = prepare(day)
        except Exception as e:
            log("다시 읽기 실패 - 먼저 만든 것으로 올림", repr(e))
    return made


def main():
    log("파트너스 일일보고 대기 시작")
    pending = {}
    while True:
        now = dt.datetime.now(pr.KST)
        today = now.date()
        day = today - dt.timedelta(days=1)
        if done(day) or now.time() >= LATEST:
            idle_until(at(today + dt.timedelta(days=1), PREP_AT), pending)
            continue
        if now.time() < PREP_AT:
            idle_until(at(today, PREP_AT), pending)
            continue
        try:
            made = prepare(day)
        except Exception:
            log("준비 실패 - 2분 뒤 다시\n" + traceback.format_exc())
            time.sleep(120)
            continue
        made = refresh(day, made, at(today, POST_AT))
        sleep_until(at(today, POST_AT))
        try:
            if dt.datetime.now(pr.KST) > at(today, POST_AT) + dt.timedelta(minutes=5):
                merge_remote()
                if done(day):
                    continue
            publish(day, *made)
        except Exception:
            log("게시 실패 - 1분 뒤 다시\n" + traceback.format_exc())
            time.sleep(60)


def gh(*args):
    exe = shutil.which("gh") or os.path.expanduser("~/.local/bin/gh")
    r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise SystemExit("깃허브 확인 실패 - 올리지 않고 멈춤: " + r.stderr.strip()[:200])
    return r.stdout


def backup():
    """맥 예비 작업(9시 15분 이후). 깃허브가 못 올린 게 확실할 때만 대신 올리고, 그 기록을 깃허브에도 남긴다."""
    day = dt.datetime.now(pr.KST).date() - dt.timedelta(days=1)
    info = json.loads(gh("api", f"{DATA}/contents/{REC}"))
    remote = json.loads(base64.b64decode(info["content"]))
    save_posted({**posted(), **remote})
    if done(day):
        print("깃허브가 이미 올렸음 - 건너뜀", day, remote.get(day.isoformat()))
        return
    last = gh("api", f"{DATA}/commits?per_page=1", "-q", ".[0].commit.committer.date").strip()
    age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() / 60
    running = gh("run", "list", "-R", "yudaepyo1980-lgtm/hwangso-bot", "-w", "bot.yml", "-s", "in_progress",
                 "--json", "databaseId", "-q", "length").strip()
    if running != "0" and age > 15:
        raise SystemExit(f"깃허브 봇은 켜져 있는데 기록 저장이 {age:.0f}분째 멈춤 - 이미 올렸을 수 있어 올리지 않음. 채널을 직접 확인해야 함")
    publish(day, *prepare(day))
    both = {**remote, day.isoformat(): posted()[day.isoformat()]}
    gh("api", "-X", "PUT", f"{DATA}/contents/{REC}", "-f", "message=맥 예비 게시 기록", "-f", "sha=" + info["sha"],
       "-f", "content=" + base64.b64encode(json.dumps(both).encode()).decode())
    print("깃허브 게시가 없어서 맥에서 대신 올림", day, posted()[day.isoformat()])


if __name__ == "__main__":
    main()
