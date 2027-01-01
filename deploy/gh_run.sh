#!/bin/sh
# GitHub Actions 실행용: 데이터 복원 → 황소 봇 5개 약 5시간 55분 실행 → 데이터 저장.
# 비밀 값(.env 내용, 데이터 저장소 주소와 열쇠)은 저장소의 Secrets 에서만 가져옵니다.
set -e
export TZ=Asia/Seoul
mkdir -p ~/.ssh
printf '%s' "$DATA_DEPLOY_KEY" | tr -d ' \n\r' | base64 -d > ~/.ssh/data_key
chmod 600 ~/.ssh/data_key
ssh-keygen -y -f ~/.ssh/data_key >/dev/null || { echo "열쇠 형식이 올바르지 않아요"; exit 1; }
export GIT_SSH_COMMAND="ssh -i $HOME/.ssh/data_key -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
git clone -q --depth 1 "git@github.com:${DATA_REPO}.git" /tmp/data
printf '%s\n' "$DOTENV" > .env
cp -a /tmp/data/files/. . 2>/dev/null || true   # 세션·상태 파일을 원래 자리로
mkdir -p /tmp/logs
[ -f deploy/oneshot.json ] && { timeout 300 python -u oneshot_swap.py >> /tmp/logs/oneshot.log 2>&1 || true; }   # 한 번만 하는 배너 교체 (봇 켜기 전에, 같은 세션이 겹치지 않게)

# 데이터 저장소에 올리기. 다른 곳에서 먼저 올린 게 있으면 합치고, 같은 파일이 겹치면 지금 돌고 있는 봇의 상태를 쓴다.
push_data() {
  git push -q origin HEAD 2>/dev/null && return 0
  git fetch -q origin || return 1
  if ! git -c user.name=bot -c user.email=bot@users.noreply.github.com rebase -q -X theirs '@{u}' >/dev/null 2>&1; then
    git rebase --abort 2>/dev/null || true
    git -c user.name=bot -c user.email=bot@users.noreply.github.com merge -q -s ours -m "data 합침" '@{u}' >/dev/null 2>&1 || return 1
  fi
  git push -q origin HEAD 2>/dev/null
}

save() {
  git -C /tmp/data rebase --abort 2>/dev/null || true     # 지난번 합치기가 도중에 멈췄으면 먼저 푼다 (안 풀면 그 뒤 저장이 전부 막힌다)
  git -C /tmp/data fetch -q origin 2>/dev/null || true      # 맥 예비 작업이 남긴 게시 기록을 합치려고 먼저 받아 둔다
  python deploy/gh_save.py /tmp/data/files
  for f in /tmp/logs/*.log; do tail -n 200 "$f" > "/tmp/data/last_$(basename "$f")" 2>/dev/null || true; done
  cd /tmp/data
  git add -A
  git -c user.name=bot -c user.email=bot@users.noreply.github.com commit -qm "data $(date +%m-%d_%H:%M)" || true
  push_data || { sleep 5; push_data; } || echo "$(date +%H:%M) 상태 저장 실패 - 다음 차례에 다시 시도"
  cd - >/dev/null
}

# 봇 출력은 공개되는 실행 기록에 남지 않게 파일로만 보냄. 한 프로그램이 죽으면 그것만 다시 켬(맥의 launchd KeepAlive 역할)
END=$(python deploy/gh_end.py)   # 약 5시간 55분 뒤 (아침 9시 보고에 교대가 걸리지 않게 조정)
keep() {  # keep <이름> <파일>
  while [ "$(date +%s)" -lt "$END" ]; do
    left=$(( END - $(date +%s) ))
    timeout "$left" python -u "$2" >> "/tmp/logs/$1.log" 2>&1 || true
    [ "$(date +%s)" -lt "$END" ] && { echo "$(date +%H:%M) 종료됨 - 10초 뒤 다시 켬" >> "/tmp/logs/$1.log"; sleep 10; }
  done
}
trap 'save; exit 0' TERM INT   # 실행이 취소돼도 마지막 상태를 저장
keep sports sports.py &
keep premium premium_editor.py &
keep welcome welcome_bot.py &
# keep mirror mirror_user.py &   # 2027-01-01 누드티비 종료로 업체글 미러 끔
keep partners partners_daily.py &
( while [ "$(date +%s)" -lt "$END" ]; do      # 10분마다 저장. /tmp/save_now 가 생기면(보고 게시 직후) 바로 저장
    n=0
    while [ "$n" -lt 120 ] && [ ! -f /tmp/save_now ]; do sleep 5; n=$((n + 1)); done
    rm -f /tmp/save_now
    save
  done ) &
SAVER=$!
wait_all() { while [ "$(date +%s)" -lt "$END" ]; do sleep 30; done; }
wait_all
sleep 15          # 각 프로그램이 timeout 으로 끝나기를 잠깐 기다림
kill $SAVER 2>/dev/null || true
pkill -f "python -u" 2>/dev/null || true
sleep 3
save
echo "정해진 시간이 다 되어 정상 종료"
