"""
CNT 데일리 마켓 트렌드 - 뉴스 후보 수집 로봇 (NAVER API HUB 검색 API · 뉴스)

하는 일
  1) 커피 원가·업계 키워드로 최근 7일 뉴스를 검색합니다.
  2) 중복과 엉뚱한 결과(카페24, 네이버 카페 등)를 거르고, 태그·팀을 추정합니다.
  3) data/live.json 의 news 부분만 고쳐 씁니다. (주간 브리핑 초안을 쓸 때 고르는 '후보' 목록)

인증 정보는 코드에 쓰지 않습니다. 환경변수 NAVER_CLIENT_ID, NAVER_CLIENT_SECRET 으로만 받습니다.
(네이버 클라우드 콘솔 > NAVER API HUB > Application > 인증 정보 에서 발급)
제목·요약·링크만 저장합니다. 요약용으로 원문을 한 번 읽어 핵심 문장 4~5개만 저장하고, 본문 전체는 저장하지 않습니다
(robots.txt 로 막은 사이트는 읽지 않음, scripts/summarize.py).
"""
import datetime as dt
import time
import email.utils
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request

import coffee  # 파일 읽기·저장 공용
import summarize  # 원문에서 핵심 문장 고르기

KST = dt.timezone(dt.timedelta(hours=9))
DAYS = 7
KEEP = 40
API = "https://naverapihub.apigw.ntruss.com/search/v1/news?query={q}&display=100&start=1&sort={sort}&format=json"

QUERIES = [
    "원두 가격", "커피 원두", "커피 생두", "아라비카", "로부스타",
    "커피 프랜차이즈", "커피전문점", "커피 가격", "저가 커피", "카페 신메뉴",
    "카페 창업", "카페 폐업", "카페 자영업", "커피 수입",
]
# 제목에 커피 관련 단어가 있어야 하고, 엉뚱한 '카페'는 제외, 사업 관련 단어가 있어야 후보로 남김
TITLE_MUST = re.compile(r"커피|원두|카페(?!인)|아라비카|로부스타|생두|바리스타|라떼|라테|에스프레소|빽다방|메가MGC|메가커피|컴포즈|스타벅스|이디야|투썸|할리스|폴\s?바셋|파스쿠찌|더벤티|매머드|커피빈|탐앤탐스|엔제리너스|공차")
NOISE = re.compile(r"카페24|네이버\s?카페|다음\s?카페|맘카페|스터디\s?카페|팝업\s?카페|고양이\s?카페|키즈\s?카페|애견\s?카페|보드게임|만화\s?카페|북\s?카페|카페\s?와이파이|코인|가상자산|♥|열애|결혼|아이돌|배우|가수|팬미팅|드라마|예능|크리스마스\s?카페|가볼\s?만한|들러야\s?할|명소|배달\s?기사|자격증|선불카드|관광객|화재|미각기행|작가|여행")
BIZ = re.compile(r"가격|원두|매장|가맹|출점|인상|인하|시장|업계|메뉴|브랜드|수입|관세|창업|폐업|매출|소비|시세|원가|점주|사장|자영업|프랜차이즈|수출|생산|출시|호점|선물")

TAG_RULES = [
    ("⚠️ 리스크", r"폐업|적자|규제|소송|위기|원산지\s?(?:미표기|비공개)|미표기|논란|급등|부족|감소|하락세|철수|파산"),
    ("🔄 원두 교체", r"원두\s?(?:교체|변경|바꿔|바꾼)|블렌드\s?(?:교체|변경)|스페셜티\s?전환"),
    ("💰 가격", r"가격|인상|인하|원두값|시세|선물|원가|관세|값\s|비싸|저렴"),
    ("🆕 출점", r"출점|오픈|개점|매장\s?수|가맹점|입점|1호점|확장|진출"),
    ("📈 트렌드", r"신메뉴|트렌드|출시|시즌|인기|유행|한정"),
]
FC = re.compile(r"프랜차이즈|가맹|본사|메가|컴포즈|빽다방|이디야|스타벅스|투썸|할리스|폴바셋|파스쿠찌|더벤티|매머드|커피빈|공차|탐앤탐스|엔제리너스|저가\s?커피")
CNT = re.compile(r"개인\s?카페|동네\s?카페|자영업|소상공인|창업|로스터리|1인\s?카페|카페\s?사장")

PRESS = {
    "hankyung.com": "한국경제", "mk.co.kr": "매일경제", "chosun.com": "조선일보", "biz.chosun.com": "조선비즈",
    "joongang.co.kr": "중앙일보", "donga.com": "동아일보", "yna.co.kr": "연합뉴스", "newsis.com": "뉴시스",
    "news1.kr": "뉴스1", "edaily.co.kr": "이데일리", "mt.co.kr": "머니투데이", "sedaily.com": "서울경제",
    "fnnews.com": "파이낸셜뉴스", "asiae.co.kr": "아시아경제", "heraldcorp.com": "헤럴드경제", "etoday.co.kr": "이투데이",
    "segye.com": "세계일보", "hani.co.kr": "한겨레", "khan.co.kr": "경향신문", "kmib.co.kr": "국민일보",
    "seoul.co.kr": "서울신문", "newspim.com": "뉴스핌", "ajunews.com": "아주경제", "dt.co.kr": "디지털타임스",
    "etnews.com": "전자신문", "inews24.com": "아이뉴스24", "ytn.co.kr": "YTN", "kbs.co.kr": "KBS",
    "imbc.com": "MBC", "sbs.co.kr": "SBS", "foodnews.co.kr": "식품저널", "thinkfood.co.kr": "씽크푸드",
    "foodbank.co.kr": "식품음료신문", "asiatime.co.kr": "아시아타임즈", "hankooki.com": "한국일보",
    "nocutnews.co.kr": "노컷뉴스", "ohmynews.com": "오마이뉴스", "sisajournal-e.com": "시사저널e",
    "bizwatch.co.kr": "비즈워치", "businesspost.co.kr": "비즈니스포스트", "the-pr.co.kr": "더피알",
    "wikitree.co.kr": "위키트리", "insight.co.kr": "인사이트", "consumernews.co.kr": "소비자가만드는신문",
    "hankookilbo.com": "한국일보", "ekn.kr": "에너지경제", "mtn.co.kr": "머니투데이방송", "megaeconomy.co.kr": "메가경제",
    "fntoday.co.kr": "파이낸셜투데이", "shinailbo.co.kr": "신아일보", "sisunnews.co.kr": "시선뉴스",
    "weeklytrade.co.kr": "주간무역", "whosaeng.com": "후생신보", "beyondpost.co.kr": "비욘드포스트",
    "autodaily.co.kr": "오토데일리", "esquirekorea.co.kr": "에스콰이어",
    "ppss.kr": "ㅍㅍㅅㅅ",
    "kwnews.co.kr": "강원일보", "busan.com": "부산일보", "imaeil.com": "매일신문", "news.naver.com": "네이버뉴스",
}


def clean(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


ENT = ("starnewskorea.com", "spotvnews.co.kr", "xportsnews.com", "isplus.com", "tvdaily.co.kr", "newsen.com",
       "sportschosun.com", "celuvmedia.com", "mhnse.com", "topstarnews.net", "osen.co.kr", "sportsseoul.com",
       "mydaily.co.kr", "tenasia.co.kr", "dispatch.co.kr", "sports.khan.co.kr", "stoo.com", "sportsworldi.com")


def is_ent(url):
    host = urllib.parse.urlparse(url).netloc.lower()
    return any(host == d or host.endswith("." + d) for d in ENT)


def press_of(url):
    host = urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    host = re.sub(r"^(www|m|mobile|news|biz|v)\.", "", host) if host.count(".") > 1 else host
    for dom, name in PRESS.items():
        if host == dom or host.endswith("." + dom):
            return name
    return host


def norm(title):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", title)[:24]


def words(title):
    """비슷한 기사 묶기용: 제목의 2글자 이상 낱말"""
    return {w for w in re.findall(r"[0-9A-Za-z가-힣]{2,}", title)}


def similar(a, b):
    if not a or not b:
        return False
    common = len(a & b)
    return common >= 2 and common / min(len(a), len(b)) >= 0.4


# ---------------------------------------------------------------- 요약 정리 (네이버 요약문을 다듬기만 함. 본문은 가져오지 않음)
JUNK = [re.compile(r"\[[^\]]{0,40}\]"),                                  # [그래픽=아주경제], [사진=...]
        re.compile(r"\([^)]{0,20}=[^)]{0,20}\)\s*(?:\S{2,4}\s*)?(?:기자|특파원)?\s*=?"),  # (서울=뉴스1) 홍길동 기자 =
        re.compile(r"\S{2,4}\s*(?:기자|특파원)\s*="),                      # 홍길동 기자 =
        re.compile(r"^[a-z]{1,6}\s")]                                        # 앞에 잘려 붙은 'com ' 같은 조각
NUM = re.compile(r"\d[\d,.]*\s?(?:%|퍼센트|억\s?원|조\s?원|억\s?달러|만\s?달러|달러|만\s?명|명|만\s?개|개|곳|호점|종|배|만\s?t|만\s?톤|톤|t\b|위)")


def nums_of(text):
    nums = []
    for m in NUM.finditer(text):
        v = re.sub(r"\s+", "", m.group(0))
        if v not in nums and not re.fullmatch(r"[01](?:개|명|곳|위|배|종)", v):  # '1개' 같은 의미 없는 숫자 제외
            nums.append(v)
    return nums[:5]


SUM_BUDGET = 240  # 원문 읽기에 쓰는 최대 시간(초). 넘으면 나머지는 네이버 요약문으로


def enrich(items, old_items):
    """기사마다 요약(원문 핵심 문장 4~5개)과 핵심 숫자를 붙임. 이전에 정리한 기사는 그대로 재사용"""
    prev = {x.get("url"): x for x in old_items if x.get("sumSrc") == "body"}
    end = time.time() + SUM_BUDGET
    done = 0
    for n in items:
        p = prev.get(n["url"])
        if p:
            n["sum"], n["nums"], n["sumSrc"] = p["sum"], p.get("nums", []), "body"
            continue
        sents = summarize.summarize(n["url"], n["t"], end)
        if sents:
            n["sum"], n["sumSrc"] = sents, "body"
            n["nums"] = nums_of(n["t"] + " " + " ".join(sents))
            done += 1
        else:
            n.update(digest(n["t"], n.get("d", "")))
            n["sumSrc"] = "snippet"
    return done


def digest(title, desc):
    """요약 1~2문장(완결된 문장만) + 핵심 숫자"""
    t = desc
    for rx in JUNK:
        t = rx.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()
    parts = re.split(r"(?<=다\.)\s+|(?<=[.!?])\s+(?=[가-힣A-Z\"'“‘(])", t)
    full = [x.strip() for x in parts if re.search(r"(?:다|요|음|함)\.$|[!?]$|[다요]\.[\"'”’]$|\.[\"'”’]$", x.strip())]
    full = [x for x in full if 18 <= len(x) <= 160]
    if not full:  # 완결된 문장이 없으면 잘린 부분을 표시하고 그대로
        frag = re.sub(r"\.{2,}$|…$", "", t).strip()
        full = [frag + "…"] if frag else []
    nums = []
    for m in NUM.finditer(title + " " + " ".join(full)):
        v = re.sub(r"\s+", "", m.group(0))
        if v not in nums and not re.fullmatch(r"[01](?:개|명|곳|위|배|종)", v):  # '1개' 같은 의미 없는 숫자 제외
            nums.append(v)
    return {"sum": full[:2], "nums": nums[:4]}


def search(q, cid, secret, sort="date"):
    req = urllib.request.Request(API.format(q=urllib.parse.quote(q), sort=sort),
                                 headers={"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": secret})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return json.load(res).get("items", [])
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"네이버 API 오류 {e.code} (401=인증 정보 확인, 429=하루 한도 초과)") from None
    except Exception as e:
        raise RuntimeError(f"네이버 API 접속 실패: {type(e).__name__}") from None


def classify(text):
    tag = next((t for t, rx in TAG_RULES if re.search(rx, text)), "📈 트렌드")
    fc, cnt = bool(FC.search(text)), bool(CNT.search(text))
    team = "fc" if fc and not cnt else "cnt" if cnt and not fc else "all"
    return tag, team


def collect(cid, secret, now):
    since = now - dt.timedelta(days=DAYS)
    seen_t, seen_u, kept_words, out = set(), set(), [], []
    items = []
    for q in QUERIES:  # 최신순 + 정확도순을 함께 받아 7일치를 고르게
        items += [(q, it) for it in search(q, cid, secret, "date")]
        items += [(q, it) for it in search(q, cid, secret, "sim")]
    for q, it in items:
        title, desc = clean(it.get("title")), clean(it.get("description"))
        url = it.get("originallink") or it.get("link") or ""
        try:
            at = email.utils.parsedate_to_datetime(it.get("pubDate", "")).astimezone(KST)
        except (TypeError, ValueError):
            continue
        text = title + " " + desc
        if at < since or is_ent(url) or not TITLE_MUST.search(title) or NOISE.search(title) or not BIZ.search(text):
            continue
        key, ws = norm(title), words(title)
        if not key or key in seen_t or url in seen_u or any(similar(ws, k) for k in kept_words):
            continue  # 같은 사건을 다룬 비슷한 기사는 1건만
        seen_t.add(key)
        seen_u.add(url)
        kept_words.append(ws)
        tag, team = classify(text)
        out.append(dict({"t": title, "d": desc[:300], "url": url, "src": press_of(url),
                         "at": at.isoformat(timespec="minutes"), "tag": tag, "team": team, "q": q}, **digest(title, desc)))
    out.sort(key=lambda x: x["at"], reverse=True)
    return out[:KEEP]


# ---------------------------------------------------------------- 경쟁사 기사 (실명 모드일 때만)
COMP_JSON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "competitors.json")
RIVAL_CTX = re.compile(r"카페|원두|커피|시럽|파우더|베이스|B2B|머신|프랜차이즈|음료|디저트|베이커리")
STRICT_CTX = re.compile(r"카페|원두|커피|B2B|시럽|파우더|아이스티|에이드")


def rival_match(t, title, desc):
    if not any(a in title for a in t.get("aliases", [])):
        return False
    if t.get("strict"):  # 대기업·일반 단어 이름: 제목에 카페·원두 같은 단어가 있어야
        return bool(STRICT_CTX.search(title))
    return bool(RIVAL_CTX.search(title + " " + desc))
RIVAL_DAYS = 30
RIVAL_PER = 6  # 회사당 최대 기사 수


def load_track():
    try:
        with open(COMP_JSON, encoding="utf-8") as f:
            d = json.load(f)
        return d.get("track", []) if d.get("showNames") else []
    except (OSError, ValueError):
        return []


def collect_rivals(cid, secret, now, track, old):
    """회사별 최근 30일 기사. 분야별 상위 3개사는 매일, 나머지는 월요일(또는 첫 실행)에만 새로 검색하고 이전 결과를 이어 씀.
    제목에 회사 이름 + 제목·요약에 카페·원두 같은 단어가 있어야 함"""
    since = now - dt.timedelta(days=RIVAL_DAYS)
    full = now.weekday() == 0 or not old
    out = {}
    for t in track:
        prev = [x for x in old.get(t["name"], []) if x.get("at", "") >= since.isoformat(timespec="minutes")
                and rival_match(t, x.get("t", ""), x.get("d", ""))]
        if not (t.get("daily") or full):
            if prev:
                out[t["name"]] = prev
            continue
        got = []
        for q in t.get("queries", []):
            for it in search(q, cid, secret, "date"):
                title, desc = clean(it.get("title")), clean(it.get("description"))
                url = it.get("originallink") or it.get("link") or ""
                try:
                    at = email.utils.parsedate_to_datetime(it.get("pubDate", "")).astimezone(KST)
                except (TypeError, ValueError):
                    continue
                if at < since or is_ent(url) or NOISE.search(title):
                    continue
                if not rival_match(t, title, desc):
                    continue
                tag, team = classify(title + " " + desc)
                got.append(dict({"t": title, "d": desc[:300], "url": url, "src": press_of(url),
                                 "at": at.isoformat(timespec="minutes"), "tag": tag}, **digest(title, desc)))
        items, urls, kept = [], set(), []
        for x in sorted(got + prev, key=lambda x: x["at"], reverse=True):  # 같은 기사·비슷한 제목은 1건만
            ws = words(x["t"])
            if x["url"] in urls or any(similar(ws, k) for k in kept):
                continue
            urls.add(x["url"])
            kept.append(ws)
            items.append(x)
        if items:
            out[t["name"]] = items[:RIVAL_PER]
    return out


def merge_rivals(news, rivals, now):
    """최근 7일 경쟁사 기사는 '최신 기사' 탭에도 넣음 (경쟁사 필터용)"""
    since = (now - dt.timedelta(days=DAYS)).isoformat(timespec="minutes")
    by_url = {n["url"]: n for n in news}
    for name, items in rivals.items():
        for r in items:
            if r["at"] < since:
                continue
            if r["url"] in by_url:
                by_url[r["url"]].setdefault("rival", name)
            else:
                n = dict(r, team="all", q="경쟁사", rival=name, rivalOnly=True)
                news.append(n)
                by_url[r["url"]] = n
    news.sort(key=lambda x: x["at"], reverse=True)
    return news


def main():
    cid = os.environ.get("NAVER_CLIENT_ID", "").strip()
    secret = os.environ.get("NAVER_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        sys.exit("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 환경변수가 없습니다. GitHub Secrets 설정을 확인하세요.")
    now = dt.datetime.now(KST)
    news = collect(cid, secret, now)
    if not news:
        sys.exit("검색된 뉴스가 없습니다. 이전 목록을 유지합니다.")
    data = coffee.load()
    old = list(data.get("news") or []) + [x for v in (data.get("rivalNews") or {}).values() for x in v]  # 이전 요약 재사용
    track = load_track()
    if track:
        rivals = collect_rivals(cid, secret, now, track, data.get("rivalNews") or {})
        news = merge_rivals(news, rivals, now)
        data["rivalNews"] = rivals
        data["rivalNewsAt"] = now.isoformat(timespec="minutes")
        print(f"경쟁사 기사: {len(rivals)}곳, {sum(len(v) for v in rivals.values())}건 (최근 {RIVAL_DAYS}일, 추적 {len(track)}곳)")
    else:
        data.pop("rivalNews", None)
    n1 = enrich(news, old)
    n2 = sum(enrich(v, old + news) for v in (data.get("rivalNews") or {}).values()) if track else 0
    print(f"요약 정리: 새로 원문을 읽은 기사 {n1 + n2}건")
    data["news"] = news
    data["newsUpdatedAt"] = now.isoformat(timespec="minutes")
    data["newsSource"] = "네이버 뉴스 검색"
    coffee.save(data)
    counts = {}
    for n in news:
        counts[n["tag"]] = counts.get(n["tag"], 0) + 1
    print(f"뉴스 후보 {len(news)}건 저장 (최근 {DAYS}일): " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    for n in news[:5]:
        print(f"  {n['at'][5:16]} [{n['tag']}·{n['team']}] {n['t']} ({n['src']})")


if __name__ == "__main__":
    main()
