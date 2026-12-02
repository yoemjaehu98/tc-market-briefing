"""
TC 마켓 브리핑 - LIVE 데이터 수집 로봇

하는 일
  1) 한국은행 ECOS에서 원/달러 환율(매매기준율)을 받아옵니다.
  2) 최근 12주의 '주간 종가'(각 주 마지막 영업일 값)를 계산합니다.
  3) data/live.json 과 data/live.js 의 환율 부분만 고쳐 씁니다.
     (원두 시세·뉴스 등 다른 부분은 건드리지 않습니다)

인증키는 코드에 쓰지 않습니다. 환경변수 ECOS_API_KEY 로만 받습니다.
(GitHub에서는 Settings > Secrets 에 저장한 값이 자동으로 들어옵니다)

실패하면 파일을 고치지 않고 멈춥니다. 페이지에는 직전 데이터가 그대로 남습니다.
"""
import datetime as dt
import json
import os
import sys
import urllib.request

KST = dt.timezone(dt.timedelta(hours=9))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSON_PATH = os.path.join(ROOT, "data", "live.json")
JS_PATH = os.path.join(ROOT, "data", "live.js")
WEEKS = 12

# ECOS 통계 코드: 731Y001 주요국 통화의 대원화환율 / 0000001 원/미국달러(매매기준율)
ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/1000/731Y001/D/{start}/{end}/0000001"


def fetch_fx(key, start, end):
    url = ECOS_URL.format(key=key, start=start.strftime("%Y%m%d"), end=end.strftime("%Y%m%d"))
    try:
        with urllib.request.urlopen(url, timeout=30) as res:
            body = json.load(res)
    except Exception as e:  # 오류 메시지에 인증키가 들어가지 않도록 종류만 표시
        raise RuntimeError(f"ECOS 접속 실패: {type(e).__name__}") from None
    if "StatisticSearch" not in body:
        raise RuntimeError(f"ECOS 응답 오류: {body.get('RESULT', '알 수 없음')}")
    rows = body["StatisticSearch"]["row"]
    out = [(dt.datetime.strptime(r["TIME"], "%Y%m%d").date(), float(r["DATA_VALUE"])) for r in rows]
    return sorted(out)


def weekly_closes(daily, today):
    """각 주(월~일)의 마지막 영업일 값. 금요일이 지난 주만 '마감'으로 봅니다."""
    by_week = {}
    for d, v in daily:
        monday = d - dt.timedelta(days=d.weekday())
        by_week[monday] = (d, v)  # 날짜순이므로 마지막 값이 남음
    closed = [by_week[m] for m in sorted(by_week) if m + dt.timedelta(days=4) < today]
    return closed[-WEEKS:]


def check(daily):
    """이상치 확인: 담당자가 볼 수 있도록 경고만 남깁니다."""
    warns = []
    for (d0, v0), (d1, v1) in zip(daily, daily[1:]):
        if not 500 < v1 < 3000:
            warns.append(f"환율 {d1:%m/%d} 값 {v1}이 정상 범위를 벗어남")
        elif abs(v1 / v0 - 1) > 0.03:
            warns.append(f"환율 {d1:%m/%d} 하루 변동 {((v1 / v0 - 1) * 100):+.1f}% (확인 필요)")
    return warns


def main():
    key = os.environ.get("ECOS_API_KEY", "").strip()
    if not key:
        sys.exit("ECOS_API_KEY 환경변수가 없습니다. GitHub Secrets 설정을 확인하세요.")

    now = dt.datetime.now(KST)
    today = now.date()
    daily = fetch_fx(key, today - dt.timedelta(days=WEEKS * 7 + 40), today)
    weeks = weekly_closes(daily, today)
    if len(weeks) < WEEKS:
        sys.exit(f"주간 종가가 {len(weeks)}주뿐입니다 ({WEEKS}주 필요). 수집을 멈춥니다.")

    first = weeks[0][0]
    kept = [(d, v) for d, v in daily if d >= first]

    with open(JSON_PATH, encoding="utf-8") as f:
        data = json.load(f)

    data["updatedAt"] = now.isoformat(timespec="minutes")
    data["weeks"] = [d.isoformat() for d, _ in weeks]
    data["fx"] = {
        "weekly": [v for _, v in weeks],
        "daily": [{"d": d.isoformat(), "v": v} for d, v in kept],
        "latest": {"d": kept[-1][0].isoformat(), "v": kept[-1][1]},
        "source": "한국은행 ECOS 731Y001 원/미국달러(매매기준율)",
    }
    data["warnings"] = check(kept)

    text = json.dumps(data, ensure_ascii=False, indent=2)
    with open(JSON_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")
    with open(JS_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write("// 자동 생성 파일입니다. 직접 고치지 말고 data/live.json 과 scripts/update_live.py 를 고치세요.\n")
        f.write("window.LIVE_DATA = " + text + ";\n")

    w = data["fx"]["weekly"]
    print(f"환율 갱신 완료: 주간 종가 {weeks[-1][0]} {w[-1]:,.1f}원 (전주 대비 {(w[-1] / w[-2] - 1) * 100:+.2f}%)")
    print(f"최근 영업일 {kept[-1][0]} {kept[-1][1]:,.1f}원")
    for msg in data["warnings"]:
        print("경고:", msg)


if __name__ == "__main__":
    main()
