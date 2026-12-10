"""
CNT 데일리 마켓 트렌드 - 기사 요약 정리 (추가 설치 없이 파이썬 기본 기능만 사용)

하는 일
  기사 원문 페이지를 한 번 읽어 핵심 문장 4~5개를 골라 요약으로 만듭니다.
  - 앞부분(리드) 문장 + 숫자·계획이 담긴 문장 위주
  - 본문 전체는 저장하지 않고, 고른 문장만 저장합니다 (원문 링크·매체 표기 유지)
  - robots.txt 에서 수집을 막은 사이트는 읽지 않고, 네이버 요약문을 다듬어 씁니다
"""
import html
import re
import time
import urllib.parse
import urllib.request
import urllib.robotparser

UA = "Mozilla/5.0 (compatible; TCMarketBriefingBot/1.0; internal news digest)"
MAX_SENT = 5
MAX_CHARS = 480
_robots = {}

BOILER = re.compile(r"무단\s?전재|재배포|저작권|Copyright|ⓒ|©|기자\s*=|기자\]|@\w+\.|구독|댓글|관련\s?기사|많이 본|제보|좋아요|공유하기|"
                    r"사진\s?=|사진제공|그래픽\s?=|뉴스레터|광고|로그인|회원가입|바로가기|이 기사를|기사 원문|AI 요약|본문 글씨|"
                    r"AI가 자동|정확하지 않을 수|^!|^▲|모습\.$|(?:연합뉴스|뉴시스|뉴스1)\.$|\.\.\.|…|\?$")
SENT_END = re.compile(r"(?<=[다요음])\.(?=\s|$)|(?<=[다요]\.[\"'”’])\s")
KEY = re.compile(r"\d|계획|예정|추진|확대|출시|오픈|인상|인하|매출|매장|가맹|공급|계약|투자|밝혔|전망|목표")


def allowed(url):
    try:
        u = urllib.parse.urlparse(url)
        base = f"{u.scheme}://{u.netloc}"
        if base not in _robots:
            rp = urllib.robotparser.RobotFileParser()
            req = urllib.request.Request(base + "/robots.txt", headers={"User-Agent": UA})
            try:
                with urllib.request.urlopen(req, timeout=6) as r:
                    rp.parse(r.read().decode("utf-8", "ignore").splitlines())
            except Exception:
                rp.parse([])  # robots.txt 가 없으면 허용으로 봄
            _robots[base] = rp
        return _robots[base].can_fetch(UA, url)
    except Exception:
        return False


def fetch(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(1_500_000)
        cs = r.headers.get_content_charset()
    if not cs:
        m = re.search(rb"charset=[\"']?([\w-]+)", raw[:3000], re.I)
        cs = m.group(1).decode() if m else "utf-8"
    for enc in (cs, "utf-8", "euc-kr", "cp949"):
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "ignore")


def body_lines(page):
    """본문으로 보이는 긴 문장 줄만 남김"""
    page = re.sub(r"(?is)<(script|style|noscript|iframe|svg|header|footer|nav|aside|form|figure|figcaption)\b.*?</\1>", " ", page)
    page = re.sub(r"(?is)<!--.*?-->", " ", page)
    page = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", page)
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    out = []
    for line in text.split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        if len(line) < 30 or len(re.findall(r"[가-힣]", line)) < len(line) * 0.4:
            continue
        if not re.search(r"다\.|요\.|[.!?][\"'”’]?$", line):  # 문장으로 끝나지 않는 줄(메뉴·제목 목록)은 버림
            continue
        out.append(line)
    return out


def sentences(lines):
    seen, out = set(), []
    for line in lines:
        for s in SENT_END.split(line):
            s = s.strip()
            if not s:
                continue
            if not re.search(r"[.!?][\"'”’]?$", s):
                s += "."
            s = re.sub(r"^\[[^\]]{0,40}\]\s*|^\([^)]{0,25}=[^)]{0,25}\)\s*(\S{2,4}\s*(기자|특파원)\s*=)?\s*", "", s).strip()
            s = re.sub(r"^\|?\s*[^|]{0,30}(?:기자|특파원)\s*[|=]\s*|^\([^)]{0,30}(?:기자|특파원)\)\s*", "", s).strip()
            if len(s) < 18 or len(s) > 220 or BOILER.search(s):
                continue
            k = re.sub(r"\W", "", s)[:40]
            if k in seen:
                continue
            seen.add(k)
            out.append(s)
    return out


def pick(sents, title):
    """앞 3문장 + 숫자·계획 문장 2개 (원래 순서 유지)"""
    if not sents:
        return []
    tw = set(re.findall(r"[가-힣A-Za-z0-9]{2,}", title))
    # 본문 시작점: 제목 낱말이 2개 이상 나오는 첫 문장 (앞쪽 잡문장 건너뛰기)
    start = next((i for i, s in enumerate(sents[:15]) if len(tw & set(re.findall(r"[가-힣A-Za-z0-9]{2,}", s))) >= 2), 0)
    body = sents[start:start + 25]
    chosen = list(range(min(3, len(body))))
    W = lambda x: set(re.findall(r"[가-힣A-Za-z0-9]{2,}", x))
    ref = tw.union(*[W(body[i]) for i in chosen]) if chosen else tw
    for i, s in enumerate(body[3:15], start=3):  # 리드 근처에서만, 같은 주제(낱말 2개 이상 겹침)인 문장만
        if len(chosen) >= MAX_SENT:
            break
        if KEY.search(s) and len(W(s) & ref) >= 2:
            chosen.append(i)
    out, total = [], 0
    for i in sorted(chosen):
        if total + len(body[i]) > MAX_CHARS and out:
            break
        out.append(body[i])
        total += len(body[i])
    return out


def summarize(url, title, budget_end=None):
    """원문에서 요약 문장을 고름. 실패하면 빈 목록"""
    if budget_end and time.time() > budget_end:
        return []
    if not url.startswith("http") or not allowed(url):
        return []
    try:
        page = fetch(url)
    except Exception:
        return []
    return pick(sentences(body_lines(page)), title)
