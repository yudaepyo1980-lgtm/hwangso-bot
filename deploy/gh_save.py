"""실행 중 바뀌는 파일(세션·상태·로고 캐시)을 데이터 저장소 폴더로 복사한다. 사용: python deploy/gh_save.py <대상폴더>"""
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import sys

DST = sys.argv[1]
os.makedirs(DST, exist_ok=True)
for name in ("hwangso.session", "premium.session"):
    if os.path.exists(name):   # 텔레그램 세션(SQLite)은 쓰는 중에도 일관되게 백업 기능으로 복사
        src, dst = sqlite3.connect(name), sqlite3.connect(os.path.join(DST, name))
        src.backup(dst)
        dst.close()
        src.close()
STATE = ["state.json", "state_user.json", "sports_state.json", "sports_state_vault.json", "premium_queue.json",
         "popular_state.json", "extras_state.json", "welcome_state.json", "apisports_usage.json", "team_auto.json",
         "player_ko.json", "para_state.json", "oneshot_done.txt"]
for name in STATE:
    if os.path.exists(name):
        shutil.copy2(name, os.path.join(DST, name))
if os.path.exists("out_partners/posted.json"):   # 파트너스 일일보고 게시 기록 (중복 게시 방지)
    os.makedirs(os.path.join(DST, "out_partners"), exist_ok=True)
    dst = os.path.join(DST, "out_partners", "posted.json")
    # 맥 예비 작업이 저장소에 남긴 기록을 지우지 않게, 원격 기록 + 받아 둔 기록 + 지금 기록을 합친다 (겹치면 지금 것)
    r = subprocess.run(["git", "-C", DST, "show", "@{u}:files/out_partners/posted.json"], capture_output=True, text=True)
    old = {}
    for src in (r.stdout if r.returncode == 0 else "{}", open(dst).read() if os.path.exists(dst) else "{}",
                open("out_partners/posted.json").read()):
        for k, v in json.loads(src).items():
            old[k] = {**old[k], **v} if isinstance(v, dict) and isinstance(old.get(k), dict) else v
    with open(dst + ".tmp", "w") as f:
        json.dump(old, f)
    os.replace(dst + ".tmp", dst)
os.makedirs(os.path.join(DST, "assets", "logos"), exist_ok=True)
for f in glob.glob("assets/logos/*"):
    t = os.path.join(DST, f)
    if not os.path.exists(t):
        shutil.copy2(f, t)
