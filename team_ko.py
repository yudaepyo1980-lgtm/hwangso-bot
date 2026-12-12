"""팀 이름 영어 -> 한글. 표에 없는 팀은 영어 그대로 보인다 (sports.py 가 모르는 이름을 로그에 남긴다)."""
RAW = """
Arsenal=아스널
Aston Villa=애스턴 빌라
AFC Bournemouth=본머스
Bournemouth=본머스
Brentford=브렌트퍼드
Brighton & Hove Albion=브라이턴
Brighton=브라이턴
Burnley=번리
Chelsea=첼시
Crystal Palace=크리스털 팰리스
Everton=에버턴
Fulham=풀럼
Leeds United=리즈
Leeds=리즈
Liverpool=리버풀
Manchester City=맨체스터 시티
Man City=맨시티
Manchester United=맨체스터 유나이티드
Man United=맨유
Newcastle United=뉴캐슬
Newcastle=뉴캐슬
Nottingham Forest=노팅엄 포레스트
Sunderland=선덜랜드
Tottenham Hotspur=토트넘
Tottenham=토트넘
West Ham United=웨스트햄
West Ham=웨스트햄
Wolverhampton Wanderers=울버햄튼
Wolves=울버햄튼
Alavés=알라베스
Athletic Club=아틀레틱 빌바오
Atlético Madrid=아틀레티코
Atletico Madrid=아틀레티코
Barcelona=바르셀로나
Celta Vigo=셀타 비고
Elche=엘체
Espanyol=에스파뇰
Getafe=헤타페
Girona=지로나
Levante=레반테
Mallorca=마요르카
Osasuna=오사수나
Rayo Vallecano=라요 바예카노
Real Betis=레알 베티스
Betis=베티스
Real Madrid=레알 마드리드
Real Oviedo=오비에도
Real Sociedad=레알 소시에다드
Sevilla=세비야
Valencia=발렌시아
Villarreal=비야레알
Augsburg=아우크스부르크
Bayer Leverkusen=레버쿠젠
Bayern Munich=바이에른 뮌헨
Borussia Dortmund=도르트문트
Dortmund=도르트문트
Borussia Mönchengladbach=묀헨글라트바흐
Eintracht Frankfurt=프랑크푸르트
FC Cologne=쾰른
1. FC Köln=쾰른
Freiburg=프라이부르크
Hamburg SV=함부르크
Hamburg=함부르크
Heidenheim=하이덴하임
Hoffenheim=호펜하임
Mainz=마인츠
RB Leipzig=라이프치히
St. Pauli=장크트파울리
Union Berlin=우니온 베를린
VfB Stuttgart=슈투트가르트
Stuttgart=슈투트가르트
VfL Wolfsburg=볼프스부르크
Wolfsburg=볼프스부르크
Werder Bremen=브레멘
Atalanta=아탈란타
Bologna=볼로냐
Cagliari=칼리아리
Como=코모
Cremonese=크레모네세
Fiorentina=피오렌티나
Genoa=제노아
Hellas Verona=베로나
Inter Milan=인터 밀란
Internazionale=인터 밀란
Juventus=유벤투스
Lazio=라치오
Lecce=레체
AC Milan=AC 밀란
Milan=AC 밀란
Monza=몬차
Napoli=나폴리
Parma=파르마
Pisa=피사
Roma=AS 로마
AS Roma=AS 로마
Sassuolo=사수올로
Torino=토리노
Udinese=우디네세
Angers=앙제
Auxerre=오세르
Brest=브레스트
Le Havre=르아브르
Lens=랑스
Lille=릴
Lorient=로리앙
Lyon=리옹
Olympique Lyonnais=리옹
Marseille=마르세유
Olympique Marseille=마르세유
Metz=메스
Monaco=모나코
Nantes=낭트
Nice=니스
Paris FC=파리 FC
Paris Saint-Germain=파리 생제르맹
Paris Saint Germain=파리 생제르맹
PSG=파리 생제르맹
Rennes=렌
Strasbourg=스트라스부르
Toulouse=툴루즈
AEK Athens=AEK 아테네
Ajax=아약스
Benfica=벤피카
Bodo/Glimt=보되/글림트
Bodø/Glimt=보되/글림트
Celtic=셀틱
Club Brugge=클뤼프 브뤼허
Copenhagen=코펜하겐
FC Copenhagen=코펜하겐
Feyenoord=페예노르트
FC Porto=포르투
Porto=포르투
Galatasaray=갈라타사라이
Kairat Almaty=카이라트 알마티
LASK Linz=LASK 린츠
LASK=LASK 린츠
Olympiacos=올림피아코스
Pafos=파포스
PSV Eindhoven=PSV 아인트호벤
PSV=PSV 아인트호벤
Qarabag=카라바흐
Sabah FK=사바흐
Shakhtar Donetsk=샤흐타르 도네츠크
Viking FK=바이킹
Braga=브라가
Maccabi Tel Aviv=마카비 텔아비브
Panathinaikos=파나티나이코스
Genk=헹크
Go Ahead Eagles=고 어헤드 이글스
Midtjylland=미트윌란
Red Bull Salzburg=잘츠부르크
Basel=바젤
Plzen=플젠
Viktoria Plzen=빅토리아 플젠
Stuttgart=슈투트가르트
Dinamo Zagreb=디나모 자그레브
Ludogorets=루도고레츠
Malmo=말뫼
Malmö FF=말뫼
Nice=니스
Roma=AS 로마
Bologna=볼로냐
Ferencvaros=페렌츠바로시
Ferencváros=페렌츠바로시
Legia Warsaw=레기아 바르샤바
Steaua Bucuresti=FCSB
FCSB=FCSB
Royale Union SG=위니옹 SG
Union Saint-Gilloise=위니옹 SG
S Bratislava=슬로반 브라티슬라바
Slavia Praha=슬라비아 프라하
Slavia Prague=슬라비아 프라하
Sporting CP=스포르팅
Sporting=스포르팅
Pafos FC=파포스
Fenerbahce=페네르바체
Fenerbahçe=페네르바체
Besiktas=베식타시
Rangers=레인저스
Red Star Belgrade=츠르베나 즈베즈다
Young Boys=영 보이스
Atlanta Hawks=애틀랜타 호크스
Hawks=호크스
Boston Celtics=보스턴 셀틱스
Celtics=셀틱스
Brooklyn Nets=브루클린 네츠
Nets=네츠
Charlotte Hornets=샬럿 호니츠
Hornets=호니츠
Chicago Bulls=시카고 불스
Bulls=불스
Cleveland Cavaliers=클리블랜드 캐벌리어스
Cavaliers=캐벌리어스
Dallas Mavericks=댈러스 매버릭스
Mavericks=매버릭스
Denver Nuggets=덴버 너기츠
Nuggets=너기츠
Detroit Pistons=디트로이트 피스톤스
Pistons=피스톤스
Golden State Warriors=골든스테이트 워리어스
Warriors=워리어스
Houston Rockets=휴스턴 로키츠
Rockets=로키츠
Indiana Pacers=인디애나 페이서스
Pacers=페이서스
LA Clippers=LA 클리퍼스
Clippers=클리퍼스
Los Angeles Lakers=LA 레이커스
Lakers=레이커스
Memphis Grizzlies=멤피스 그리즐리스
Grizzlies=그리즐리스
Miami Heat=마이애미 히트
Heat=히트
Milwaukee Bucks=밀워키 벅스
Bucks=벅스
Minnesota Timberwolves=미네소타 팀버울브스
Timberwolves=팀버울브스
New Orleans Pelicans=뉴올리언스 펠리컨스
Pelicans=펠리컨스
New York Knicks=뉴욕 닉스
Knicks=닉스
Oklahoma City Thunder=오클라호마시티 썬더
Thunder=썬더
Orlando Magic=올랜도 매직
Magic=매직
Philadelphia 76ers=필라델피아 세븐티식서스
76ers=세븐티식서스
Phoenix Suns=피닉스 선즈
Suns=선즈
Portland Trail Blazers=포틀랜드 트레일블레이저스
Trail Blazers=트레일블레이저스
Sacramento Kings=새크라멘토 킹스
Kings=킹스
San Antonio Spurs=샌안토니오 스퍼스
Spurs=스퍼스
Toronto Raptors=토론토 랩터스
Raptors=랩터스
Utah Jazz=유타 재즈
Jazz=재즈
Washington Wizards=워싱턴 위저즈
Wizards=위저즈
Arizona Diamondbacks=애리조나 다이아몬드백스
Atlanta Braves=애틀랜타 브레이브스
Baltimore Orioles=볼티모어 오리올스
Boston Red Sox=보스턴 레드삭스
Chicago Cubs=시카고 컵스
Chicago White Sox=시카고 화이트삭스
Cincinnati Reds=신시내티 레즈
Cleveland Guardians=클리블랜드 가디언스
Colorado Rockies=콜로라도 로키스
Detroit Tigers=디트로이트 타이거스
Houston Astros=휴스턴 애스트로스
Kansas City Royals=캔자스시티 로열스
Los Angeles Angels=LA 에인절스
Los Angeles Dodgers=LA 다저스
Miami Marlins=마이애미 말린스
Milwaukee Brewers=밀워키 브루어스
Minnesota Twins=미네소타 트윈스
New York Mets=뉴욕 메츠
New York Yankees=뉴욕 양키스
Athletics=애슬레틱스
Philadelphia Phillies=필라델피아 필리스
Pittsburgh Pirates=피츠버그 파이리츠
San Diego Padres=샌디에이고 파드리스
San Francisco Giants=샌프란시스코 자이언츠
Seattle Mariners=시애틀 매리너스
St. Louis Cardinals=세인트루이스 카디널스
Tampa Bay Rays=탬파베이 레이스
Texas Rangers=텍사스 레인저스
Toronto Blue Jays=토론토 블루제이스
Washington Nationals=워싱턴 내셔널스
"""
TEAM_KO = {}
for _l in RAW.strip().splitlines():
    if "=" in _l:
        _k, _v = _l.split("=", 1)
        TEAM_KO[_k.strip().lower()] = _v.strip()
UNKNOWN = set()
import json as _json, os as _os, re as _re, urllib.parse as _up, urllib.request as _ur
_AUTO_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "team_auto.json")
try:
    _AUTO = _json.load(open(_AUTO_FILE, encoding="utf-8"))
except Exception:
    _AUTO = {}


def machine_ko(text):
    """영어 이름을 한글로 (기계 번역/음역). 실패하면 None."""
    try:
        u = "https://translate.googleapis.com/translate_a/single?" + _up.urlencode({"client": "gtx", "sl": "en", "tl": "ko", "dt": "t", "q": text})
        r = _json.load(_ur.urlopen(_ur.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=15))
        out = "".join(x[0] for x in r[0]).strip()
        return out if _re.search(r"[가-힣]", out) else None
    except Exception:
        return None


def ko(*names):
    """주어진 이름 후보(전체 이름, 짧은 이름 순)로 한글 팀 이름을 찾는다. 없으면 첫 이름 그대로."""
    for n in names:
        if n and n.lower() in TEAM_KO:
            return TEAM_KO[n.lower()]
    UNKNOWN.add(names[0])
    key = names[0]
    if _AUTO.get(key):
        return _AUTO[key]
    k = machine_ko(key)
    if k:                                   # 성공한 번역만 저장한다 (실패는 다음에 다시 시도)
        _AUTO[key] = k
        try:
            _json.dump(_AUTO, open(_AUTO_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        except Exception:
            pass
    return k or key
