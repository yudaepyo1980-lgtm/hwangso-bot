"""황소TV 파트너스 채널 일일보고 - 매일 9시 정각(한국시간) 게시. 깃허브 실행(gh_run.sh)에서 계속 켜져 있음.

8:50 에 시트(앱스 스크립트 주소, A·F열만)를 읽어 사진·글을 미리 만들어 두고,
9:00:00 이 되는 순간 봇으로 ① 일자별 인원보고 ② 업체별 인원보고 를 올린다.
실행이 9시 이후에 시작됐으면(재시작 공백 등) 그날 것을 바로 올린다(21시까지).
같은 날짜는 out_partners/posted.json 으로 한 번만 올린다.
"""
import datetime as dt
import json
import os
import time
import traceback

import partners_report as pr

POST_AT = dt.time(9, 0, 0)
PREP_AT = dt.time(8, 50, 0)
LATEST = dt.time(21, 0, 0)        # 이 시각이 지나면 그날 것은 건너뜀
POSTED = os.path.join(pr.OUT, "posted.json")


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


def prepare(day):
    rows = pr.fetch_rows()
    days, per_comp = pr.summarize(rows, day)
    os.makedirs(pr.OUT, exist_ok=True)
    daily, comp_pngs = pr.make_images(day, days, per_comp)
    cap = pr.build_caption(day, days, per_comp)
    cap2 = pr.build_comp_caption(day, per_comp)
    log("준비 완료", day, "누적", sum(n for _, n in days), "어제", days[-1][1] if days else 0, "업체별", len(comp_pngs), "장")
    return daily, cap, comp_pngs, cap2


def publish(day, daily, cap, comp_pngs, cap2):
    r1 = pr.send_photo(daily, cap)
    if not r1.get("ok"):
        raise RuntimeError(f"일자별 실패: {r1.get('description')}")
    rec = {"daily": r1["result"]["message_id"], "at": dt.datetime.now(pr.KST).isoformat(timespec="seconds")}
    p = posted(); p[day.isoformat()] = rec
    json.dump(p, open(POSTED, "w"))                 # 일자별만 올라가도 기록 (중복 방지)
    if comp_pngs:
        r2 = pr.send_photo(comp_pngs[0], cap2) if len(comp_pngs) == 1 else pr.send_album(comp_pngs, cap2)
        if not r2.get("ok"):
            raise RuntimeError(f"업체별 실패: {r2.get('description')}")
        res = r2["result"]
        rec["comp"] = (res[0] if isinstance(res, list) else res)["message_id"]
        p[day.isoformat()] = rec
        json.dump(p, open(POSTED, "w"))
    log("게시 완료", day, rec)


def main():
    log("파트너스 일일보고 대기 시작")
    while True:
        now = dt.datetime.now(pr.KST)
        today = now.date()
        day = today - dt.timedelta(days=1)
        if day.isoformat() in posted() or now.time() >= LATEST:
            sleep_until(at(today + dt.timedelta(days=1), PREP_AT))
            continue
        if now.time() < PREP_AT:
            sleep_until(at(today, PREP_AT))
            continue
        try:
            made = prepare(day)
        except Exception:
            log("준비 실패 - 2분 뒤 다시\n" + traceback.format_exc())
            time.sleep(120)
            continue
        sleep_until(at(today, POST_AT))
        if day.isoformat() in posted():
            continue
        try:
            publish(day, *made)
        except Exception:
            log("게시 실패 - 1분 뒤 다시\n" + traceback.format_exc())
            time.sleep(60)


if __name__ == "__main__":
    main()
