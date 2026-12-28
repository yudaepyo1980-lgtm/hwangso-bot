"""황소TV 파트너스 채널 - 월 누적 신규가입 리포트 (이미지 + 글) 자동 게시.

데이터: 제휴사계정 탭의 A=제휴사, F=가입일 만. 파일을 안 주면 PARTNERS_SHEET_URL(CSV)에서 읽는다.
  개인정보 열(아이디·실명·연락처)은 읽지 않는다.
기준일: 어제(한국시간). 그 달 1일~어제까지 누적.
사용:
  .venv/bin/python partners_report.py <시트JSON> [--dry-run] [--date 2026-12-14]
  --dry-run : 이미지/글만 만들고 올리지 않음 (out/ 폴더)
"""
import collections
import datetime as dt
import html
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out_partners")
import shutil
CHROME = next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                           shutil.which("google-chrome") or "", shutil.which("chromium") or "")
               if c and os.path.exists(c)), "")
CFG = json.load(open(os.path.join(HERE, "partners_channel.json")))
KST = dt.timezone(dt.timedelta(hours=9))


def env(k):
    for line in open(os.path.join(HERE, ".env")):
        if line.startswith(k + "="):
            return line.strip().split("=", 1)[1]
    return os.environ.get(k, "")


def fetch_rows():
    """A·F열만 담은 공유 시트(PARTNERS_SHEET_URL, CSV)에서 [제휴사, 가입일] 목록을 받는다."""
    import csv, io
    url = env("PARTNERS_SHEET_URL")
    if not url:
        raise SystemExit("PARTNERS_SHEET_URL 이 없습니다")
    text = urllib.request.urlopen(url, timeout=120).read().decode("utf-8")
    rows = [r[:2] for r in csv.reader(io.StringIO(text)) if len(r) >= 2]
    if not rows or rows[0][0] != "제휴사":
        raise RuntimeError("시트 응답 이상 (머리글 없음)")
    out = [(c, d) for c, d in rows[1:] if c and d]
    if not out:
        raise RuntimeError("시트 응답 이상 (가입 행이 하나도 없음)")
    fetch_active(url, {c.strip() for c, _ in out})
    return out


ACTIVE = []   # 제휴 중인 업체 이름 (제휴사정보 활성 Y)


def fetch_active(url, known):
    """같은 시트의 '제휴중' 탭에서 제휴 중인 업체 이름을 읽어 ACTIVE 에 둔다.
    못 읽으면 마지막으로 읽은 목록을 쓰고, 그것도 없으면 오류로 알린다."""
    import csv, io
    import urllib.parse
    cache = os.path.join(OUT, "active.json")
    try:
        u = url.split("&sheet=")[0] + "&headers=1&sheet=" + urllib.parse.quote("제휴중")
        text = urllib.request.urlopen(u, timeout=60).read().decode("utf-8")
        rows = [r[0].strip() for r in csv.reader(io.StringIO(text)) if r and r[0].strip()]
        names = list(dict.fromkeys(rows[1:]))
        if not rows or rows[0] != "제휴중업체" or not names or any(n.startswith("#") for n in names) or not known & set(names):
            raise RuntimeError("제휴중 탭 응답 이상")
        os.makedirs(OUT, exist_ok=True)
        with open(cache, "w") as f:
            json.dump(names, f, ensure_ascii=False)
    except Exception as e:
        if not ACTIVE and not os.path.exists(cache):
            raise
        names = ACTIVE or json.load(open(cache))
        print("제휴 중 업체 목록을 못 읽어 마지막 목록을 씀:", repr(e), flush=True)
    ACTIVE[:] = names


def load_rows(path):
    raw = json.load(open(path))
    if "rows" in raw:
        return [(c, d) for c, d in raw["rows"]]
    sheets = (raw.get("content") or raw)["sheets"]
    blocks = sheets[0]["data"]

    def col(b):
        return [((r.get("values") or [{}])[0].get("formattedValue", "") if r else "") for r in b.get("rowData", [])]

    by_col = {b.get("startColumn", 0): col(b) for b in blocks}
    comp, date = by_col[0], by_col[5]
    n = max(len(comp), len(date))
    comp += [""] * (n - len(comp)); date += [""] * (n - len(date))
    return list(zip(comp[1:], date[1:]))


def summarize(rows, day):
    month = day.strftime("%Y-%m")
    per_day = collections.Counter()
    per_comp = collections.Counter()
    for c, d in rows:
        d = d.strip()[:10]
        if d.startswith(month) and d <= day.isoformat():
            per_day[d] += 1
            per_comp[c.strip() or "기타"] += 1
    days = [(day.replace(day=i), per_day.get(day.replace(day=i).isoformat(), 0)) for i in range(1, day.day + 1)]
    # 보조 지표: 업체별 어제 가입, 전월 같은 기간 합계
    first = day.replace(day=1)
    pm_last = first - dt.timedelta(days=1)
    pm_end = pm_last.replace(day=min(day.day, pm_last.day))
    yc = collections.Counter()
    prev_total = 0
    for c, d in rows:
        d = d.strip()[:10]
        if d == day.isoformat():
            yc[c.strip() or "기타"] += 1
        elif pm_last.strftime("%Y-%m") == d[:7] and d <= pm_end.isoformat():
            prev_total += 1
    EXTRA.clear()
    since = (day - dt.timedelta(days=RANK_DAYS - 1)).isoformat()
    recent = collections.Counter(c.strip() or "기타" for c, d in rows if since <= d.strip()[:10] <= day.isoformat())
    EXTRA.update(recent=recent, yday_comp=yc, prev_total=prev_total, pm=pm_last.month, pm_end=pm_end.day)
    return days, per_comp


EXTRA = {}
RANK_DAYS = 30   # 그날 인원이 같은 업체끼리 순서를 정할 때 보는 기간


def build_html(day, days, per_comp):
    total = sum(n for _, n in days)
    avg = total / len(days) if days else 0
    best = max(n for _, n in days) if days else 0
    best_days = [d for d, n in days if n == best and best > 0]
    yday = days[-1][1] if days else 0
    prev = days[-2][1] if len(days) > 1 else None
    diff = "" if prev is None else (f"전일 대비 +{yday - prev}" if yday > prev else (f"전일 대비 {yday - prev}" if yday < prev else "전일과 동일"))

    # 막대그래프 (SVG)
    W, H, PL, PR, PT, PB = 1000, 600, 58, 22, 44, 44
    n = max(len(days), 1)
    raw_step = max(best, 5) / 4
    step = next(x for x in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000) if x >= raw_step)
    top = max(step, -(-max(best, 1) // step) * step)
    slot = (W - PL - PR) / n
    bw = min(44, slot - 8)
    bars, labels, grid = [], [], []
    for g in range(0, top + 1, step):
        y = PT + (H - PT - PB) * (1 - g / top)
        grid.append(f'<line x1="{PL}" x2="{W - PR}" y1="{y:.1f}" y2="{y:.1f}" stroke="#2a2f38" stroke-width="1"/>'
                    f'<text x="{PL - 10}" y="{y + 6:.1f}" text-anchor="end" class="ax">{g}</text>')
    show = {len(days) - 1} | {i for i, (d, v) in enumerate(days) if v == best and best > 0}
    for i, (d, v) in enumerate(days):
        x = PL + slot * i + (slot - bw) / 2
        h = (H - PT - PB) * v / top
        y = H - PB - h
        last = i == len(days) - 1
        fill = "#ff2d46" if last else "#c4142b"
        if h > 0:
            r = min(6, h)
            bars.append(f'<path d="M{x:.1f},{H - PB} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} H{x + bw - r:.1f} '
                        f'Q{x + bw:.1f},{y:.1f} {x + bw:.1f},{y + r:.1f} V{H - PB} Z" fill="{fill}"/>')
        if i in show:
            labels.append(f'<text x="{x + bw / 2:.1f}" y="{y - 12:.1f}" text-anchor="middle" class="vl">{v}</text>')
        labels.append(f'<text x="{x + bw / 2:.1f}" y="{H - PB + 32}" text-anchor="middle" class="ax{" cur" if last else ""}">{d.day}</text>')
    svg = (f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}">' + "".join(grid)
           + f'<line x1="{PL}" x2="{W - PR}" y1="{H - PB}" y2="{H - PB}" stroke="#4a515c" stroke-width="2"/>'
           + "".join(bars) + "".join(labels) + "</svg>")

    extra = 0
    full = ""   # 전체 업체표는 별도 이미지(build_table_pages)로 나눈다

    m = day.month
    best_txt = ", ".join(f"{d.day}일" for d in best_days[:3]) or "-"
    if len(best_days) > 3:
        best_txt += f" 외 {len(best_days) - 3}일"
    height = 1500 + extra
    pt = EXTRA.get("prev_total", 0)
    if pt:
        pct = (total - pt) / pt * 100
        prev_txt = f"{'+' if pct >= 0 else ''}{pct:.0f}<em>%</em>"
        prev_sub = f"{EXTRA['pm']}월 1~{EXTRA['pm_end']}일 {pt:,}명"
        pcls = "" if pct >= 0 else "dn"
    else:
        prev_txt, prev_sub, pcls = "-", "전월 기록 없음", "na"
    yc = EXTRA.get("yday_comp", {})
    ycomp = sum(1 for v in yc.values() if v > 0)
    return height, f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:1080px;height:{height}px;background:#0e1014;font-family:"Apple SD Gothic Neo","Noto Sans CJK KR","Noto Sans KR",sans-serif;color:#f2f3f5;overflow:hidden;position:relative}}
.glow{{position:absolute;right:-220px;top:-260px;width:760px;height:760px;border-radius:50%;background:radial-gradient(circle,rgba(227,23,47,.32),rgba(227,23,47,0) 65%)}}
.wrap{{position:relative;padding:56px 60px 0}}
.top{{display:flex;align-items:center;justify-content:space-between}}
.top img{{height:84px;border-radius:12px}}
.tag{{text-align:right}}
.tag b{{display:block;font-size:22px;letter-spacing:6px;color:#ff3b50;font-weight:800}}
.tag span{{font-size:19px;color:#9aa1ad}}
.hero{{margin-top:46px;padding:38px 44px;border-radius:28px;background:linear-gradient(135deg,#1b1f27,#15181e);border:1px solid #262b34;display:flex;align-items:flex-end;justify-content:space-between}}
.hero .l small{{font-size:24px;color:#aab0ba;font-weight:600}}
.hero .l h1{{font-size:44px;font-weight:800;margin-top:8px;letter-spacing:-1px}}
.hero .r{{font-size:132px;font-weight:900;line-height:.9;color:#fff;letter-spacing:-4px}}
.hero .r em{{font-style:normal;font-size:40px;color:#ff3b50;margin-left:6px;letter-spacing:0}}
.kpi{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-top:20px}}
.k{{background:#171a21;border:1px solid #242933;border-radius:22px;padding:22px 22px}}
.k small{{font-size:19px;color:#9aa1ad;font-weight:600}}
.k b{{display:block;font-size:42px;font-weight:900;margin-top:6px}}
.k b em{{font-style:normal;font-size:22px;color:#9aa1ad;margin-left:4px;font-weight:700}}
.k p{{font-size:17px;color:#ff6a7a;margin-top:2px;font-weight:600;min-height:20px}}
.k p.dn{{color:#8fa3ff}}.k p.na{{color:#9aa1ad}}
.hero .l p{{font-size:20px;color:#ff6a7a;font-weight:700;margin-top:10px}}
.sec{{margin-top:34px;font-size:25px;font-weight:800;display:flex;align-items:center;gap:12px}}
.sec:before{{content:"";width:6px;height:26px;border-radius:3px;background:#e3172f}}
.sec span{{font-size:18px;color:#7d8490;font-weight:600;margin-left:auto}}
.chart{{margin-top:8px}}
.ax{{fill:#7d8490;font-size:19px;font-weight:600}}
.ax.cur{{fill:#ff3b50;font-weight:800}}
.vl{{fill:#fff;font-size:20px;font-weight:800}}
.note{{margin-top:34px;padding:22px 28px;border-radius:18px;background:#171a21;border:1px solid #242933;font-size:21px;color:#aab0ba;font-weight:600}}
.note b{{color:#ff3b50}}
.comp{{margin-top:16px;display:grid;grid-template-columns:1fr 1fr;gap:12px 40px}}
.cr{{display:flex;align-items:center;gap:14px;font-size:21px}}
.cn{{width:96px;color:#d7dae0;font-weight:700}}
.cb{{flex:1;height:12px;background:#1e222a;border-radius:6px;overflow:hidden}}
.cb i{{display:block;height:100%;background:#9aa1ad;border-radius:0 6px 6px 0}}
.cv{{width:52px;text-align:right;font-weight:800}}
.cy{{width:44px;font-size:16px;font-weight:800;color:#ff6a7a}}
.grid{{margin-top:16px;display:grid;grid-auto-flow:column;grid-template-columns:repeat(5,1fr);gap:8px 14px}}
.g{{display:flex;align-items:center;gap:8px;background:#161920;border:1px solid #22262f;border-radius:8px;padding:0 10px;font-size:16px}}
.gr{{width:24px;color:#6b7280;font-size:13px;font-weight:700}}
.gn{{flex:1;color:#d7dae0;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.gv{{font-weight:800;color:#fff}}
.foot{{position:absolute;left:60px;right:60px;bottom:46px;display:flex;align-items:center;justify-content:space-between;border-top:1px solid #242933;padding-top:26px}}
.foot .ch{{display:flex;gap:10px;flex-wrap:wrap}}
.foot .ch span{{font-size:16px;color:#c3c8d0;border:1px solid #333944;border-radius:30px;padding:7px 14px;font-weight:600}}
.foot b{{font-size:17px;color:#7d8490;font-weight:600}}
</style></head><body><div class="glow"></div><div class="wrap">
<div class="top"><img src="file://{HERE}/assets/logo_x4.png"><div class="tag"><b>PARTNERS REPORT</b><span>{day.year}.{m:02d}.{day.day:02d} 기준</span></div></div>
<div class="hero"><div class="l"><small>{m}월 1일 ~ {m}월 {day.day}일</small><h1>{m}월 누적 신규가입</h1><p>어제 {ycomp}개 업체에서 {yday:,}명 가입</p></div><div class="r">{total:,}<em>명</em></div></div>
<div class="kpi">
 <div class="k"><small>어제 ({m}/{day.day})</small><b>{yday:,}<em>명</em></b><p>{diff}</p></div>
 <div class="k"><small>하루 평균</small><b>{avg:.1f}<em>명</em></b><p>{len(days)}일 기준</p></div>
 <div class="k"><small>최고 기록</small><b>{best:,}<em>명</em></b><p>{best_txt}</p></div>
 <div class="k"><small>전월 같은 기간</small><b>{prev_txt}</b><p class="{pcls}">{prev_sub}</p></div>
</div>
<div class="sec">일자별 신규가입<span>단위: 명</span></div>
<div class="chart">{svg}</div>
<div class="note">업체별 하루 가입자는 다음 글 <b>업체별 인원보고</b>에서 확인하세요 ▶</div>
{full}
</div>
<div class="foot"><div class="ch"><span>Google Ads</span><span>Meta Ads</span><span>TikTok Ads</span><span>YouTube Ads</span><span>X</span><span>Telegram Ads</span></div><b>황소TV 파트너스</b></div>
</body></html>"""


def build_caption(day, days, per_comp):
    m = day.month
    total = sum(n for _, n in days)
    yday = days[-1][1] if days else 0
    lines = "\n".join(f"{d.month}월 {d.day}일 — {n:,}명" for d, n in reversed(days))
    contact = CFG.get("contact", "").strip()
    stats = links_block("stats")
    return (
        f"📊 황소TV {m}월 누적 신규가입 현황\n\n"
        f"👥 {m}월 총 신규 가입자 {total:,}명\n"
        f"━━━━━━━━━━━━━\n"
        f"일자별 신규 가입\n<blockquote expandable>{lines}</blockquote>\n"
        f"☝️탭하면 전체 보기\n"
        f"━━━━━━━━━━━━━\n\n"
        f"📡 유입 채널\n"
        f" · Google Ads · Meta Ads\n"
        f" · TikTok Ads · YouTube Ads\n"
        f" · X (Twitter) · Telegram Ads\n\n"
        f"매일 최선을 다하는 황소TV가 되겠습니다.\n"
        f"파트너 여러분의 믿음과 노고에 성과로 보답드리겠습니다 🙏\n\n"
        + footer()
    )


def footer():
    """두 글 공통 하단: 문의 + 공식 채널 + 정확한통계 링크."""
    contact = CFG.get("contact", "").strip()
    stats = links_block("stats")
    return ((f"💬 문의: {html.escape(contact)}\n\n" if contact else "")
            + f"\n📺 황소티비 공식 채널\n{links_block('links')}\n"
            + (f"\n📊 정확한통계 &amp; 투명한공개\n{stats}" if stats else ""))


def visible(t):
    """텔레그램이 세는 글자 수(태그 제외, UTF-16 기준)."""
    import re
    v = html.unescape(re.sub(r"<[^>]+>", "", t))
    return len(v.encode("utf-16-le")) // 2


def day_comps():
    """제휴 중인 업체 전부의 그날(전날) 인원, 많은 순 [(업체, 인원), ...]. 0명이어도 넣고, 제휴가 끝난 업체는 뺀다.
    끝난 업체라도 그날 가입이 있으면 넣는다 (빼면 일자별 글의 합계와 안 맞는다).
    같은 인원끼리는 최근 30일 가입이 많은 순. summarize() 다음에 쓴다."""
    yc, recent = EXTRA["yday_comp"], EXTRA["recent"]
    return sorted(((c, yc.get(c, 0)) for c in {*ACTIVE, *yc}), key=lambda x: (-x[1], -recent[x[0]], x[0]))


def build_comp_caption(day, per_comp):
    """업체별 인원보고 글 (전날 하루 가입자 기준). 사진 글 한도(1024자)에 맞춰 목록 길이를 맞춘다."""
    comps = day_comps()
    total = sum(v for _, v in comps)
    joined = [(c, v) for c, v in comps if v]
    medals = ["🥇", "🥈", "🥉"]
    top = "\n".join(f"{medals[i]} {html.escape(c)} — {v:,}명" for i, (c, v) in enumerate(joined[:3])) or "집계된 가입이 없습니다"
    head = (f"🏷 황소TV {day.month}월 {day.day}일 업체별 신규가입 현황\n\n"
            f"📅 {day.month}월 {day.day}일 하루 제휴업체 {len(comps)}곳 중 {len(joined)}곳에서 {total:,}명 가입\n"
            f"━━━━━━━━━━━━━\n{top}\n━━━━━━━━━━━━━\n")
    end = "\n파트너 여러분 덕분에 오늘도 성장합니다 🙏\n\n" + footer()
    if not comps:
        return head + end
    tail = "☝️탭하면 전체 보기\n━━━━━━━━━━━━━\n" + end
    lines = [f"{i + 1}. {html.escape(c)} {v:,}명" for i, (c, v) in enumerate(comps)]
    budget = 1010 - visible(head) - visible(tail) - 60
    shown = []
    for ln in lines:
        if sum(visible(x) + 1 for x in shown) + visible(ln) > budget:
            break
        shown.append(ln)
    more = len(lines) - len(shown)
    body = "\n".join(shown) + (f"\n… 외 {more}곳은 이미지 순위표 참고" if more else "")
    return head + f"👇 전체 업체 펼쳐보기\n<blockquote expandable>{body}</blockquote>\n" + tail


def links_block(key):
    """partners_channel.json 의 links/stats 중 주소가 있는 것만 • 링크 목록으로."""
    return "\n".join(f'• <a href="{html.escape(u)}">{html.escape(t)}</a>' for t, u in CFG.get(key, []) if u)


PER_PAGE = 40   # 업체표 한 장에 들어가는 업체 수 (2열 x 20줄)


def build_table_pages(day, per_comp):
    """업체별 전날 가입 순위표 (40곳씩 한 장). 0명인 날도 한 장은 만든다. [(height, html), ...]"""
    comps = day_comps()
    total = sum(v for _, v in comps)
    cmax = (comps[0][1] if comps else 0) or 1
    joined = sum(1 for _, v in comps if v)
    pages = []
    n_pages = max(1, -(-len(comps) // PER_PAGE))
    for pi in range(n_pages):
        chunk = list(enumerate(comps))[pi * PER_PAGE:(pi + 1) * PER_PAGE]
        rows_n = max(1, -(-len(chunk) // 2))
        cells = "".join(
            f'<div class="r{" t3" if i < 3 and v else ("" if v else " z")}"><span class="k">{i + 1}</span><span class="n">{html.escape(c)}</span>'
            f'<span class="b"><i style="width:{max(3, 100 * v / cmax) if v else 0:.1f}%"></i></span><span class="v">{v:,}<em>명</em></span></div>'
            for i, (c, v) in chunk) or '<div class="none">집계된 가입이 없습니다</div>'
        height = 330 + rows_n * 62
        pages.append((height, f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:1080px;height:{height}px;background:#0e1014;font-family:"Apple SD Gothic Neo","Noto Sans CJK KR","Noto Sans KR",sans-serif;color:#f2f3f5;overflow:hidden;position:relative}}
.glow{{position:absolute;right:-220px;top:-300px;width:700px;height:700px;border-radius:50%;background:radial-gradient(circle,rgba(227,23,47,.25),rgba(227,23,47,0) 65%)}}
.wrap{{position:relative;padding:50px 56px}}
.top{{display:flex;align-items:center;justify-content:space-between}}
.top img{{height:64px;border-radius:10px}}
.tag{{text-align:right}}.tag b{{display:block;font-size:20px;letter-spacing:5px;color:#ff3b50;font-weight:800}}.tag span{{font-size:18px;color:#9aa1ad}}
h2{{margin-top:34px;font-size:38px;font-weight:900;letter-spacing:-1px}}
h2 span{{font-size:22px;color:#9aa1ad;font-weight:700;margin-left:12px;letter-spacing:0}}
.grid{{margin-top:26px;display:grid;grid-auto-flow:column;grid-template-columns:1fr 1fr;grid-template-rows:repeat({rows_n},52px);gap:10px 22px}}
.r{{display:flex;align-items:center;gap:12px;background:#161920;border:1px solid #232831;border-radius:12px;padding:0 16px}}
.r.t3{{border-color:#5a1620;background:#1d1216}}
.k{{width:40px;font-size:20px;font-weight:800;color:#7d8490}}
.t3 .k{{color:#ff3b50}}
.n{{width:140px;font-size:24px;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.b{{flex:1;height:10px;background:#232831;border-radius:5px;overflow:hidden}}
.b i{{display:block;height:100%;background:#8b929e;border-radius:0 5px 5px 0}}
.t3 .b i{{background:#e3172f}}
.v{{width:84px;text-align:right;font-size:25px;font-weight:900}}
.z .n,.z .v{{color:#7d8490}}
.none{{grid-column:1/-1;font-size:24px;font-weight:700;color:#9aa1ad;line-height:52px}}
.v em{{font-style:normal;font-size:15px;color:#9aa1ad;margin-left:2px}}
.pg{{position:absolute;left:56px;right:56px;bottom:40px;display:flex;justify-content:space-between;font-size:18px;color:#7d8490;font-weight:700}}
</style></head><body><div class="glow"></div><div class="wrap">
<div class="top"><img src="file://{HERE}/assets/logo_x4.png"><div class="tag"><b>PARTNERS REPORT</b><span>{day.year}.{day.month:02d}.{day.day:02d} 기준</span></div></div>
<h2>{day.month}월 {day.day}일 업체별 인원보고<span>전체 {len(comps)}곳 중 {joined}곳 · 총 {total:,}명 가입</span></h2>
<div class="grid">{cells}</div></div>
<div class="pg"><span>{day.month}월 {day.day}일 하루 신규가입 · 많은 순</span><span>{pi + 1} / {n_pages}</span></div>
</body></html>"""))
    return pages


def render(built, png):
    height, page = built
    os.makedirs(OUT, exist_ok=True)
    hp = os.path.join(OUT, "report.html")
    open(hp, "w").write(page)
    extra = ["--no-sandbox"] if sys.platform.startswith("linux") else []
    subprocess.run([CHROME, *extra, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files",
                    f"--window-size=1080,{height}", "--virtual-time-budget=3000", f"--screenshot={png}", f"file://{hp}"],
                   check=True, capture_output=True, timeout=120)


def send_album(pngs, caption):
    """사진 여러 장을 한 묶음(앨범)으로. 글은 첫 장에 붙는다."""
    token = env("BOT_TOKEN")
    b = "----" + uuid.uuid4().hex
    media = [{"type": "photo", "media": f"attach://p{i}"} for i in range(len(pngs))]
    media[0].update({"caption": caption, "parse_mode": "HTML"})
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{CFG["chat_id"]}\r\n'.encode(),
             f'--{b}\r\nContent-Disposition: form-data; name="media"\r\n\r\n'.encode() + json.dumps(media, ensure_ascii=False).encode() + b"\r\n"]
    for i, pth in enumerate(pngs):
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="p{i}"; filename="p{i}.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
                     + open(pth, "rb").read() + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMediaGroup", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    r = json.load(urllib.request.urlopen(req, timeout=120))
    if r.get("ok"):
        r["result"] = r["result"][0]   # 첫 장(글이 붙은 사진)의 message_id
    return r


def edit_photo(message_id, png, caption=None):
    """이미 올린 글의 사진(과 글)을 바꾼다. 새 글은 올라가지 않는다."""
    b = "----" + uuid.uuid4().hex
    media = {"type": "photo", "media": "attach://p"}
    if caption is not None:
        media.update(caption=caption, parse_mode="HTML")
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in (("chat_id", CFG["chat_id"]), ("message_id", message_id), ("media", json.dumps(media, ensure_ascii=False)))]
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="p"; filename="report.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
                 + open(png, "rb").read() + f"\r\n--{b}--\r\n".encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{env('BOT_TOKEN')}/editMessageMedia", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        r = json.loads(e.read().decode("utf-8", "replace") or "{}")
        if "message is not modified" in r.get("description", ""):   # 이미 같은 내용이면 고쳐진 것으로 본다
            return {"ok": True, "result": {}}
        return {"ok": False, "description": r.get("description") or f"HTTP {e.code}"}


def make_images(day, days, per_comp, tag=""):
    """요약 1장 + (업체 10곳 초과 시) 업체 순위표 여러 장. png 경로 목록."""
    daily = os.path.join(OUT, f"partners_{day.isoformat()}{tag}_daily.png")
    render(build_html(day, days, per_comp), daily)
    comp_pngs = []
    for i, page in enumerate(build_table_pages(day, per_comp)):
        pth = os.path.join(OUT, f"partners_{day.isoformat()}{tag}_comp{i + 1}.png")
        render(page, pth)
        comp_pngs.append(pth)
    return daily, comp_pngs


def send_scheduled(daily, cap, comp_pngs, cap2, when):
    """회원관리팀 계정(hwangso.session 복사본)으로 두 글을 텔레그램 '예약 메시지'로 걸어 둔다.
    텔레그램 서버가 when(정각)에 그대로 게시한다. [(종류, 예약 message_id), ...] 반환."""
    import asyncio, shutil, tempfile
    from telethon import TelegramClient, types
    from telethon.extensions import html as thtml

    def parse(c):
        text, ents = thtml.parse(c)
        for e in ents:
            if isinstance(e, types.MessageEntityBlockquote):
                e.collapsed = True          # 접혀 있다가 탭하면 펼쳐짐
        return text, ents

    tmp = tempfile.mkdtemp()
    shutil.copy(os.path.join(HERE, "hwangso.session"), os.path.join(tmp, "s.session"))

    async def run():
        c = TelegramClient(os.path.join(tmp, "s"), int(env("API_ID")), env("API_HASH"))
        await c.connect()
        if not await c.is_user_authorized():
            raise SystemExit("회원관리팀 계정 로그인이 풀려 있습니다")
        ch = await c.get_entity(types.PeerChannel(int(str(CFG["chat_id"])[4:])))
        out = []
        t1, e1 = parse(cap)
        m1 = await c.send_file(ch, daily, caption=t1, formatting_entities=e1, schedule=when)
        out.append(("daily", m1.id))
        if comp_pngs:
            t2, e2 = parse(cap2)
            when2 = when + dt.timedelta(seconds=1)
            if len(comp_pngs) == 1:
                m2 = await c.send_file(ch, comp_pngs[0], caption=t2, formatting_entities=e2, schedule=when2)
                out.append(("comp", m2.id))
            else:   # 앨범: 사진마다 올린 뒤 한 묶음으로 예약 (글은 첫 장에)
                from telethon import functions, utils
                import random
                media = []
                for i, pth in enumerate(comp_pngs):
                    up = await c.upload_file(pth)
                    r = await c(functions.messages.UploadMediaRequest(ch, types.InputMediaUploadedPhoto(file=up)))
                    media.append(types.InputSingleMedia(media=utils.get_input_media(r.photo), random_id=random.getrandbits(63),
                                                        message=t2 if i == 0 else "", entities=e2 if i == 0 else None))
                res = await c(functions.messages.SendMultiMediaRequest(ch, multi_media=media, schedule_date=when2))
                ids = [u.id for u in res.updates if isinstance(u, types.UpdateMessageID)]
                out.append(("comp", min(ids) if ids else None))
        await c.disconnect()
        return out

    try:
        return asyncio.run(run())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def send_photo(png, caption):
    token = env("BOT_TOKEN")
    b = "----" + uuid.uuid4().hex
    parts = []
    for k, v in (("chat_id", str(CFG["chat_id"])), ("caption", caption), ("parse_mode", "HTML")):
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="report.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
                 + open(png, "rb").read() + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    return json.load(urllib.request.urlopen(req, timeout=60))


def main():
    if "--if-missing" in sys.argv:   # 맥 예비용: 깃허브가 못 올렸을 때만 대신 올림
        import partners_daily
        return partners_daily.backup()
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    if "--date" in sys.argv:
        day = dt.date.fromisoformat(sys.argv[sys.argv.index("--date") + 1])
        args = [a for a in args if a != day.isoformat()]
    else:
        day = dt.datetime.now(KST).date() - dt.timedelta(days=1)
    rows = load_rows(args[0]) if args else fetch_rows()
    days, per_comp = summarize(rows, day)
    os.makedirs(OUT, exist_ok=True)
    daily, comp_pngs = make_images(day, days, per_comp)
    cap = build_caption(day, days, per_comp)
    cap2 = build_comp_caption(day, per_comp)
    open(os.path.join(OUT, f"partners_{day.isoformat()}.txt"), "w").write(cap + "\n\n===== 업체별 =====\n\n" + cap2)
    print("기준일", day, "누적", sum(n for _, n in days), "어제", days[-1][1] if days else 0,
          "일자별 1장 + 업체별", len(comp_pngs), "장", daily)
    if dry:
        print("dry-run: 게시 안 함")
        return
    posted_path = os.path.join(OUT, "posted.json")
    posted = json.load(open(posted_path)) if os.path.exists(posted_path) else {}
    if day.isoformat() in posted and "--force" not in sys.argv:
        print("이미 게시됨:", day, "message_id", posted[day.isoformat()], "(다시 올리려면 --force)")
        return
    if "--at" in sys.argv:   # 예: --at 10:00  -> 오늘 10:00(한국시간) 정각에 텔레그램 예약 게시
        hh, mm = sys.argv[sys.argv.index("--at") + 1].split(":")
        now = dt.datetime.now(KST)
        when = now.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        if when - now > dt.timedelta(seconds=30):
            res = send_scheduled(daily, cap, comp_pngs, cap2, when)
            posted[day.isoformat()] = {"scheduled_for": when.isoformat(), **{k: v for k, v in res}}
            json.dump(posted, open(posted_path, "w"))
            print("예약 완료:", when.strftime("%m-%d %H:%M:%S"), res)
            return
        print("예약 시각이 이미 지났거나 30초 안이라 바로 올립니다")
    r1 = send_photo(daily, cap)                                   # ① 일자별 인원보고
    print("일자별 게시", r1.get("ok"), (r1.get("result") or {}).get("message_id"), r1.get("description", ""))
    if not r1.get("ok"):
        sys.exit(1)
    posted[day.isoformat()] = {"daily": r1["result"]["message_id"]}
    json.dump(posted, open(posted_path, "w"))
    if comp_pngs:                                                 # ② 업체별 인원보고
        r2 = send_album(comp_pngs, cap2) if len(comp_pngs) > 1 else send_photo(comp_pngs[0], cap2)
        print("업체별 게시", r2.get("ok"), (r2.get("result") or {}).get("message_id"), r2.get("description", ""))
        if not r2.get("ok"):
            sys.exit(1)
        posted[day.isoformat()]["comp"] = r2["result"]["message_id"]
        json.dump(posted, open(posted_path, "w"))


if __name__ == "__main__":
    main()
