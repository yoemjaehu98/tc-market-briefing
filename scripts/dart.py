"""
CNT 데일리 마켓 트렌드 - 경쟁사 공시 수집 로봇 (금융감독원 전자공시 OpenDART)

하는 일
  1) 경쟁사 목록(data/competitors.json)의 회사명·운영사명으로 DART 고유번호를 찾습니다.
  2) 회사별 최근 90일 공시 목록을 받아 data/live.json 의 dartFilings 에 저장합니다.
     (공시 제목·날짜·원문 링크만. 본문은 가져오지 않습니다)

인증키는 코드에 쓰지 않습니다. 환경변수 DART_API_KEY 로만 받습니다 (GitHub Secrets).
"""
import datetime as dt
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

import coffee  # 파일 읽기·저장 공용

KST = dt.timezone(dt.timedelta(hours=9))
DAYS = 90
PER = 6  # 회사당 최대 공시 수
BASE = "https://opendart.fss.or.kr/api/"
COMP_JSON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "competitors.json")

# 매번 나오는 지분·주식 관련 공시는 제외
SKIP = re.compile(r"소유상황보고서|대량보유상황보고서|증권발행실적|투자설명서|일괄신고|임원ㆍ주요주주|자기주식|주식등의|불성실|조회공시|기업설명회|풍문|대규모기업집단|동일인등|지급수단별|특수관계인|채무보증|채무증권|주식소각|자본으로인정")
# 영업에 의미 있는 공시 (나머지 정기보고서는 '정기'로 표시)
NOTABLE = re.compile(r"공급계약|판매계약|신규시설|시설투자|유형자산|타법인|출자|합병|분할|영업양수|영업양도|사업목적|최대주주변경|영업\(잠정\)실적|매출액또는손익|공장|생산중단|소송|회생")
ROUTINE = re.compile(r"사업보고서|반기보고서|분기보고서|감사보고서|연결감사보고서")


def get(path, **params):
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=60) as res:
            return res.read()
    except Exception as e:  # 주소에 인증키가 들어 있으므로 오류 메시지에 주소를 남기지 않음
        raise RuntimeError(f"DART 접속 실패 ({path}): {type(e).__name__}") from None


def corp_codes(key):
    """전체 회사 고유번호 목록 (zip 안의 CORPCODE.xml)"""
    raw = get("corpCode.xml", crtfc_key=key)
    if not raw.startswith(b"PK"):
        raise RuntimeError("DART 고유번호 목록을 받지 못했습니다 (인증키 확인): " + raw[:200].decode("utf-8", "ignore"))
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        root = ET.fromstring(z.read(z.namelist()[0]))
    out = {}
    for el in root.iter("list"):
        name = (el.findtext("corp_name") or "").strip()
        out.setdefault(name, []).append({"code": el.findtext("corp_code"), "stock": (el.findtext("stock_code") or "").strip()})
    return out


def pick(cands):
    """같은 이름이 여러 개면 상장사 하나만 확실할 때 고름. 애매하면 건너뜀"""
    if len(cands) == 1:
        return cands[0]
    listed = [c for c in cands if c["stock"]]
    return listed[0] if len(listed) == 1 else None


def filings(key, code, since, today):
    raw = get("list.json", crtfc_key=key, corp_code=code, bgn_de=since.strftime("%Y%m%d"),
              end_de=today.strftime("%Y%m%d"), page_count=100)
    d = json.loads(raw)
    if d.get("status") not in ("000", "013"):  # 013 = 조회된 데이터 없음
        raise RuntimeError(f"DART 오류 {d.get('status')}: {d.get('message')}")
    return d.get("list", [])


def main():
    key = os.environ.get("DART_API_KEY", "").strip()
    if not key:
        sys.exit("DART_API_KEY 환경변수가 없습니다. GitHub Secrets 설정을 확인하세요.")
    try:
        with open(COMP_JSON, encoding="utf-8") as f:
            track = json.load(f).get("track", [])
    except (OSError, ValueError):
        track = []
    if not track:
        sys.exit("경쟁사 목록(실명 모드)이 없어 공시 수집을 건너뜁니다.")

    now = dt.datetime.now(KST)
    today, since = now.date(), now.date() - dt.timedelta(days=DAYS)
    codes = corp_codes(key)
    result, found, unsure = {}, [], []
    for t in track:
        corp = None
        for n in t.get("corp", [t["name"]]):
            if n in codes:
                corp = pick(codes[n])
                if corp is None:
                    unsure.append(n)
                else:
                    corp = dict(corp, name=n)
                    break
        if not corp:
            continue
        found.append(f"{t['name']}→{corp['name']}{'(상장)' if corp['stock'] else ''}")
        items = []
        for x in filings(key, corp["code"], since, today):
            title = re.sub(r"\s+", " ", x.get("report_nm", "")).strip()
            if SKIP.search(title):
                continue
            d = x.get("rcept_dt", "")
            items.append({"t": title, "at": f"{d[:4]}-{d[4:6]}-{d[6:8]}", "corp": corp["name"],
                          "kind": "주요" if NOTABLE.search(title) else "정기" if ROUTINE.search(title) else "기타",
                          "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + x.get("rcept_no", "")})
        if items:
            items = sorted(items, key=lambda i: i["at"], reverse=True)[:PER]
            result[t["name"]] = items

    data = coffee.load()
    data["dartFilings"] = result
    data["dartAt"] = now.isoformat(timespec="minutes")
    coffee.save(data)
    print(f"DART 공시: 회사 확인 {len(found)}곳, 공시가 있는 곳 {len(result)}곳 (최근 {DAYS}일)")
    print("  찾은 회사: " + ", ".join(found))
    if unsure:
        print("  같은 이름이 여럿이라 건너뜀: " + ", ".join(sorted(set(unsure))))
    for k, v in result.items():
        print(f"  {k}: " + " / ".join(f"{i['at'][5:]} {i['t']}" for i in v[:3]))


if __name__ == "__main__":
    main()
