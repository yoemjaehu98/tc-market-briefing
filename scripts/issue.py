"""
CNT 데일리 마켓 트렌드 - 주간 호 검사·발행 준비

원고: data/issues/vol-NN.json  (Claude가 초안 작성 → 담당자 검토 → 확정)

사용법
  python scripts/issue.py check vol-01   원고 검사만 (편집 원칙 위반, 빈칸, 글자 수)
  python scripts/issue.py build vol-01 --draft   초안 미리보기 (빈칸이 있어도 만들어 봄, 발행 금지)
  python scripts/issue.py build vol-01   검사 → 지난주 체크 자동 채점 → 페이지용 파일 생성 → 그룹웨어 메시지 출력
                                         (만든 파일을 GitHub에 올리는 순간이 '발행'입니다)
"""
import datetime as dt
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ISSUES = os.path.join(ROOT, "data", "issues")
LIVE_JSON = os.path.join(ROOT, "data", "live.json")
SITE_URL = "https://yoemjaehu98.github.io/tc-market-briefing/"

THREE_KEYS = ["시세", "업계", "영업 액션"]
TALK_TYPES = ["방어형", "선제형", "제안형"]
TAGS = ["🆕 출점", "💰 가격", "🔄 원두 교체", "⚠️ 리스크", "📈 트렌드"]
DIRS = ["상승", "보합", "하락"]
FLAT = 1.0  # 지난주 체크: ±1% 이내면 보합으로 채점
PLACEHOLDER = re.compile(r"확인 필요|TODO|XXX|\(샘플\)|샘플매체|입력 필요")
PRICE = re.compile(r"\d[\d,]*\s*원|₩\s*\d|(?<!객)단가")


HOLE = "[빈칸] "
RIVAL_KINDS = ["신제품", "가격", "프로모션", "채널 확대", "기타"]


def rival_names():
    """competitors.md 가 있으면 실명 목록과 표시 방식을 읽음 (담당자 PC에서만)"""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import competitors
        return competitors.names_only()
    except Exception:
        return [], True  # 초안 미리보기에서는 경고로만 처리


class Problem(Exception):
    pass


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_js(path, var_line, obj):
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("// 자동 생성 파일입니다. 원고는 data/issues/vol-NN.json 을 고치세요.\n")
        f.write(var_line.replace("{json}", text) + "\n")


def key_of(vol):
    return f"vol-{int(vol):02d}"


def label_of(I):
    return I.get("label") or f"Vol.{int(I['vol']):02d}"


# ---------------------------------------------------------------- 검사
def check(I):
    errors, warns = [], []

    def need(cond, msg):
        if not cond:
            errors.append(msg)

    for k in ["vol", "date", "basis", "verdict", "headline", "three", "why", "talks", "briefs", "bignum", "pick", "forecast", "sched", "voice", "keywords"]:
        need(k in I, f"'{k}' 항목이 없습니다.")
    if errors:
        return errors, warns

    try:
        d = dt.date.fromisoformat(I["date"])
        if d.weekday() != 0 and not I.get("label"):
            warns.append(f"발행일 {d}이 월요일이 아닙니다.")
        b = dt.date.fromisoformat(I["basis"])
        need(b.weekday() <= 4, f"기준일 {b}은 평일(금요일)이어야 합니다.")
    except ValueError:
        errors.append("date/basis 날짜 형식이 틀렸습니다. 예: 2026-12-07")

    v = I["verdict"]
    need(v.get("level") in (0, 1, 2), "원가 판단 level은 0(하락 압력)·1(보합)·2(상승 압력) 중 하나여야 합니다.")
    need(v.get("word") in ("하락 압력", "보합", "상승 압력"), "원가 판단 word는 '하락 압력'·'보합'·'상승 압력' 중 하나여야 합니다.")
    if v.get("level") in (0, 1, 2) and v.get("word") != ["하락 압력", "보합", "상승 압력"][v["level"]]:
        errors.append("원가 판단 word와 level이 서로 맞지 않습니다.")

    need([k for k, _ in I["three"]] == THREE_KEYS, "이번 주 3줄은 시세·업계·영업 액션 순서의 3줄이어야 합니다.")
    for k, t in I["three"]:
        need(len(t) <= 40, f"3줄 '{k}'이 {len(t)}자입니다 (40자 이내).")

    need(set(I["why"]) >= {"kc", "rc", "fx"}, "'왜 움직였나'에 kc·rc·fx 세 가지가 모두 있어야 합니다.")

    need([t.get("type") for t in I["talks"]] == TALK_TYPES, "영업 토크는 방어형·선제형·제안형 3개여야 합니다.")
    for t in I["talks"]:
        for f in ("situ", "say", "proof"):
            need((t.get(f) or "").strip(), f"영업 토크 {t.get('type')}의 '{f}'가 비어 있습니다.")
        need(not PRICE.search(t.get("prod", "")), f"영업 토크 {t.get('type')}의 연결 제품에 가격·단가가 있습니다. 제품명만 적어 주세요.")
        for f in t.get("followup", []):
            need(isinstance(f, dict) and (f.get("q") or "").strip() and (f.get("a") or "").strip(),
                 f"영업 토크 {t.get('type')}의 '점주가 되물으면'은 q(질문)·a(답)가 모두 필요합니다.")
        if not t.get("followup"):
            warns.append(f"영업 토크 {t.get('type')}에 '점주가 되물으면'(followup)이 없습니다.")

    n = 0
    for team in ("fc", "cnt"):
        for a in I["briefs"].get(team, []):
            n += 1
            where = f"{team.upper()} 브리핑 '{a.get('title', '')[:15]}'"
            need(a.get("tag") in TAGS, f"{where}: 태그는 {', '.join(TAGS)} 중 하나여야 합니다.")
            for f in ("title", "what", "mean", "src"):
                need((a.get(f) or "").strip(), f"{where}: '{f}'가 비어 있습니다 (모든 사실에 출처 표기).")
            if len(a.get("mean", "")) > 45:
                warns.append(f"{where}: '우리에게 의미'가 {len(a['mean'])}자입니다. 한 줄(45자 이내)을 권장합니다.")
            if not a.get("url"):
                warns.append(f"{where}: 기사 링크(url)가 없습니다.")
            if not a.get("use"):
                warns.append(f"{where}: '영업에서 이렇게'(use)가 없습니다.")
    need(n >= 1, "팀 브리핑 기사가 하나도 없습니다.")

    need(not PRICE.search(I["pick"].get("link", "")), "시즌 픽 '제안 방법'에 가격·단가가 있습니다.")

    # 경쟁사 동향 (선택): 공개 사실만, 단가 금지, 익명 모드면 실명 금지
    names, show = rival_names()
    for r in I.get("rivals", []):
        where = f"경쟁사 동향 '{r.get('title', '')[:15]}'"
        for f in ("who", "kind", "title", "what", "impact", "src"):
            need((r.get(f) or "").strip(), f"{where}: '{f}'가 비어 있습니다.")
        need(r.get("kind") in RIVAL_KINDS, f"{where}: 종류(kind)는 {', '.join(RIVAL_KINDS)} 중 하나여야 합니다.")
        need(r.get("source", "기사") in ("기사", "현장 제보"), f"{where}: source는 '기사' 또는 '현장 제보'여야 합니다.")
        blob_r = " ".join(str(r.get(f, "")) for f in ("who", "title", "what", "impact", "ask", "reply"))
        need(not PRICE.search(blob_r), f"{where}: 가격·단가 표기가 있습니다. 공식 발표 인상률(%)까지만 씁니다.")
        if not show:
            hit = [n for n in names if n in blob_r + " " + str(r.get("src", "")) + " " + str(r.get("url", ""))]
            need(not hit, f"{where}: 익명 모드인데 경쟁사 실명({', '.join(hit)})이 있습니다. 'A사(원두 납품)'처럼 바꿔 주세요.")
            need(not r.get("url"), f"{where}: 익명 모드에서는 원문 링크(url)를 넣지 않습니다 (링크 주소로 회사가 드러남). 출처는 매체·날짜만.")
        if r.get("source") != "현장 제보" and not r.get("url") and show:
            warns.append(f"{where}: 기사 링크(url)가 없습니다.")
    if not show and names:
        rest = json.dumps({k: v for k, v in I.items() if k != "rivals"}, ensure_ascii=False)
        hit = [n for n in names if len(n) >= 3 and n in rest]
        if hit:
            warns.append(f"익명 모드: 경쟁사 동향 밖에 경쟁사 실명({', '.join(hit)})이 있습니다. 일반 업계 기사라면 괜찮지만 한 번 확인해 주세요.")
    for where, im in (("대표 사진", I.get("cover")), ("시즌 픽 사진", I["pick"].get("img"))):
        if not im:
            continue
        src = im.get("src", "")
        need(bool(re.fullmatch(r"images/[\w.\-/]+", src)) and os.path.exists(os.path.join(ROOT, src)),
             f"{where} 파일이 없습니다: {src} (images/ 폴더에 넣어 주세요)")
        need((im.get("credit") or "").strip(), f"{where}에 출처(credit)가 없습니다. 예: 사진 Unsplash · 작가명")
        if not im.get("alt"):
            warns.append(f"{where}에 설명(alt)이 없습니다.")
    viz = I["bignum"].get("viz")
    if viz:
        need(isinstance(viz.get("items"), list) and len(viz["items"]) >= 2
             and all(isinstance(r, list) and len(r) == 2 and isinstance(r[1], (int, float)) for r in viz["items"]),
             "숫자 하나 그래프(viz.items)는 [이름, 숫자] 2개 이상이어야 합니다.")
    need((I["bignum"].get("src") or "").strip(), "숫자 하나에 출처가 없습니다.")

    for f in I["forecast"]:
        need(f.get("id") in ("kc", "rc", "fx") and f.get("expect") in DIRS and f.get("text"),
             "다음 주 예고는 id(kc/rc/fx)·expect(상승/보합/하락)·text가 모두 필요합니다.")

    blob = json.dumps(I, ensure_ascii=False)
    for m in sorted(set(PLACEHOLDER.findall(blob))):
        errors.append(HOLE + f"원고에 아직 채우지 않은 표시 '{m}'가 남아 있습니다.")
    if re.search(r"(?<!객)단가", blob):
        warns.append("원고에 '단가'라는 단어가 있습니다. 내부 단가가 아닌지 확인해 주세요.")
    return errors, warns


# ---------------------------------------------------------------- 지난주 체크 자동 채점
def series(live, ind):
    o = live.get(ind) or {}
    dates = o.get("dates") or (live.get("weeks") if ind == "fx" else None) or []
    return dates, o.get("weekly") or []


def grade(prev, I, live):
    rows = []
    for f in prev.get("forecast", []):
        dates, w = series(live, f["id"])
        if I["basis"] not in dates or dates.index(I["basis"]) == 0:
            rows.append({"forecast": f["text"], "actual": "데이터 없음", "result": "채점 보류"})
            continue
        i = dates.index(I["basis"])
        ch = (w[i] / w[i - 1] - 1) * 100
        got = "상승" if ch > FLAT else "하락" if ch < -FLAT else "보합"
        rows.append({"forecast": f["text"], "actual": f"{ch:+.1f}% ({got})", "result": "예고대로" if got == f["expect"] else "빗나감"})
    return rows


# ---------------------------------------------------------------- 발행 준비
def all_issues():
    out = []
    for p in glob.glob(os.path.join(ISSUES, "vol-*.json")):
        out.append(load_json(p))
    return sorted(out, key=lambda x: int(x["vol"]))


def search_text(x):
    """지난 호 검색용: 3줄·기사 제목·시즌 픽·숫자 하나"""
    parts = [t for _, t in x.get("three", [])]
    parts += [a.get("title", "") for team in ("fc", "cnt") for a in x.get("briefs", {}).get(team, [])]
    parts += [x.get("pick", {}).get("menu", ""), x.get("bignum", {}).get("c", "")]
    parts += [r.get("who", "") + " " + r.get("title", "") for r in x.get("rivals", [])]
    return " ".join(p for p in parts if p)


def build(key, draft=False):
    path = os.path.join(ISSUES, key + ".json")
    I = load_json(path)
    errors, warns = check(I)
    if draft:  # 초안 미리보기: 빈칸은 경고로만
        warns += [e for e in errors if e.startswith(HOLE)]
        errors = [e for e in errors if not e.startswith(HOLE)]
    if errors:
        raise Problem("\n".join("  - " + e for e in errors))

    live = load_json(LIVE_JSON)
    prev = [x for x in all_issues() if int(x["vol"]) < int(I["vol"]) and x.get("forecast")]
    I["check"] = grade(prev[-1], I, live) if prev else []
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(I, ensure_ascii=False, indent=2) + "\n")

    issues = [x for x in all_issues() if int(x["vol"]) <= int(I["vol"])] or [I]
    # 보관본 (지난 호 열람용)
    for x in issues:
        write_js(os.path.join(ISSUES, key_of(x["vol"]) + ".js"),
                 'window.ISSUES = window.ISSUES || {}; window.ISSUES["' + key_of(x["vol"]) + '"] = {json};', x)
    # 이번 호
    write_js(os.path.join(ROOT, "data", "issue.js"), "window.ISSUE_DATA = {json};", dict(I, draft=True) if draft else I)
    # 지난 호 목록
    arch = {"current": key, "issues": [{"vol": x["vol"], "label": x.get("label"), "date": x["date"],
                                         "headline": x["headline"], "keywords": x.get("keywords", []), "cover": (x.get("cover") or {}).get("src"),
                                         "text": search_text(x)}
                                        for x in sorted(issues, key=lambda x: -int(x["vol"]))]}
    with open(os.path.join(ROOT, "data", "archive.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(arch, ensure_ascii=False, indent=2) + "\n")
    write_js(os.path.join(ROOT, "data", "archive.js"), "window.ARCHIVE_DATA = {json};", arch)

    if draft:
        print("[초안 미리보기] PC에서 index.html을 열어 확인하세요. 빈칸을 채우기 전에는 발행할 수 없습니다.")
    for w in warns:
        print("확인:", w)
    for r in I["check"]:
        print(f"지난주 체크: {r['forecast']} → {r['actual']} · {r['result']}")
    d = dt.date.fromisoformat(I["date"])
    print("\n----- 그룹웨어 미리보기 메시지 -----")
    print(f"[CNT 데일리 마켓 트렌드 {label_of(I)} · {d.month}/{d.day}]")
    print(I["headline"])
    print(f"\n이번 주 원가 판단: {I['verdict']['word']}")
    for k, t in I["three"]:
        print(f"· {k}: {t}")
    print(f"\n▶ 전체 보기 (3분): {SITE_URL}")
    print("-----------------------------------")


def main():
    args = [a for a in sys.argv[1:] if a != "--draft"]
    if len(args) != 2 or args[0] not in ("check", "build"):
        sys.exit(__doc__)
    cmd, key = args
    try:
        if cmd == "check":
            errors, warns = check(load_json(os.path.join(ISSUES, key + ".json")))
            for w in warns:
                print("확인:", w)
            if errors:
                raise Problem("\n".join("  - " + e for e in errors))
            print("검사 통과")
        else:
            build(key, draft="--draft" in sys.argv)
    except Problem as e:
        sys.exit("[발행 불가] 고칠 곳:\n" + str(e))


if __name__ == "__main__":
    main()
