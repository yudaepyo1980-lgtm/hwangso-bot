"""이번 실행을 언제 끝낼지(초 단위 시각) 정한다. 사용: python deploy/gh_end.py
보통 5시간 55분. 교대하는 몇 분의 공백이 파트너스 보고 시각(9:00)에 걸리지 않게,
끝나는 시각이 8:35~9:10(한국시간) 사이면 8:35 로 당긴다."""
import datetime as dt
import time

KST = dt.timezone(dt.timedelta(hours=9))


def end_at(now):
    end = dt.datetime.fromtimestamp(now + 21300, KST)
    lo, hi = end.replace(hour=8, minute=35, second=0), end.replace(hour=9, minute=10, second=0)
    if lo < end < hi:
        end = lo
    return int(end.timestamp())


if __name__ == "__main__":
    print(end_at(int(time.time())))
