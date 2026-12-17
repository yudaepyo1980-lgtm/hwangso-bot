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

save() {
  python deploy/gh_save.py /tmp/data/files
  for f in /tmp/logs/*.log; do tail -n 200 "$f" > "/tmp/data/last_$(basename "$f")" 2>/dev/null || true; done
  cd /tmp/data
  git add -A
  git -c user.name=bot -c user.email=bot@users.noreply.github.com commit -qm "data $(date +%m-%d_%H:%M)" || true
  git push -q origin HEAD 2>/dev/null || { git pull -q --rebase && git push -q origin HEAD; } || true
  cd - >/dev/null
}

# 봇 출력은 공개되는 실행 기록에 남지 않게 파일로만 보냄. 한 프로그램이 죽으면 그것만 다시 켬(맥의 launchd KeepAlive 역할)
END=$(( $(date +%s) + 21300 ))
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
keep mirror mirror_user.py &
keep partners partners_daily.py &
( while [ "$(date +%s)" -lt "$END" ]; do sleep 600; save; done ) &
SAVER=$!
wait_all() { while [ "$(date +%s)" -lt "$END" ]; do sleep 30; done; }
wait_all
sleep 15          # 각 프로그램이 timeout 으로 끝나기를 잠깐 기다림
kill $SAVER 2>/dev/null || true
pkill -f "python -u" 2>/dev/null || true
sleep 3
save
echo "정해진 시간이 다 되어 정상 종료"
