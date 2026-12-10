"""
CNT 데일리 마켓 트렌드 - 경쟁사 목록 반영

원본: competitors.md (담당자 PC에만 있음. 공개 저장소에 올리지 않음)
결과: data/competitors.js   페이지용 목록 (익명 모드면 실명이 전혀 들어가지 않음)
      data/competitors.json 뉴스 로봇용 (실명 모드일 때만 검색 키워드가 들어감)

사용법
  python scripts/competitors.py          competitors.md 를 읽어 페이지용 파일을 만듭니다
  python scripts/competitors.py names    원고 검사용: 경쟁사 실명 목록만 출력
"""
import datetime as dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "competitors.md")
OUT_JS = os.path.join(ROOT, "data", "competitors.js")
OUT_JSON = os.path.join(ROOT, "data", "competitors.json")
INSIGHTS = os.path.join(ROOT, "data", "insights.json")  # 회사별 인사이트 (Claude 작성, 확인된 사실만)

SHORT = ["원두", "파우더·베이스", "시럽·소스", "머신·토탈케어", "유통몰"]  # md 표시 규칙의 칩 이름 (순서대로)
# md 기사 필터 규칙: 일반 단어와 겹치는 이름·대기업은 제목에 카페·원두·B2B 같은 단어가 함께 있어야 함
STRICT = {"타코", "쿠팡", "모닌", "CJ프레시웨이", "동서식품", "SPC삼립", "신세계푸드", "서울우유 등 유업체", "오뚜기", "1883", "기라델리"}
# 같은 회사의 브랜드가 다른 줄에 따로 있으면 한 회사로 묶음 (브랜드 → 회사)
SAME = {"아임요": "휴럼"}
DAILY_TOP = 3  # 매일 추적: 분야별 상위 3개사 (나머지는 월요일에만)
# 검색 키워드 끝의 일반 단어를 떼어 '회사 식별 이름'을 만듦 (예: "회사명 카페 B2B" → "회사명")
GENERIC = {"원두", "B2B", "카페", "시럽", "파우더", "베이스", "머신", "기계", "디스펜서", "렌탈", "쇼핑몰", "소스",
           "원액", "스무디", "아이스티", "흑당", "업소용", "카페솔루션", "카페재료", "슬러시", "커피머신", "음료"}


def letters(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def parse(text):
    m = re.search(r"^showCompetitorNames:\s*(true|false)\s*$", text, re.M)
    show = bool(m and m.group(1) == "true")
    fields = []
    for sec in re.split(r"^### ", text, flags=re.M)[1:]:
        head = sec.splitlines()[0]
        name = re.sub(r"^[①-⑳]\s*", "", head)
        name = re.sub(r"\s*\(\d+\)\s*$", "", name).strip()
        rows = []
        for line in sec.splitlines()[1:]:
            c = [x.strip() for x in line.strip().strip("|").split("|")]
            if len(c) < 6 or not c[0].isdigit():
                continue
            rank, comp, kw, point, status, prio = c[:6]
            if comp.startswith("(") or comp in ("–", "-"):
                continue  # (예비) 칸
            group = status == "유형"
            kws = [] if "필터 제외" in kw or kw in ("–", "-") else [k.strip() for k in kw.split(",") if k.strip()]
            rows.append({"rank": int(rank), "name": comp, "keywords": kws, "point": point,
                         "status": status, "top": prio == "최우선", "group": group})
        fields.append({"name": name, "rows": rows})
    for i, f in enumerate(fields):
        f["short"] = SHORT[i] if len(fields) == len(SHORT) else f["name"]
    return show, fields


def alias_of(kw):
    words = kw.split()
    while len(words) > 1 and words[-1] in GENERIC:
        words.pop()
    return " ".join(words)


def aliases(row):
    """실명 검사·기사 매칭용 이름들"""
    out = set()
    base = re.sub(r"\s*\(.*?\)", "", row["name"]).strip()
    if base and not row["group"]:
        out.add(base)
    for inner in re.findall(r"\((.*?)\)", row["name"]):
        if not re.search(r"유통|파트너|정보|운영|테마관", inner):  # "(○○ 유통)" 같은 설명은 제외
            out.add(inner.strip())
    for k in row["keywords"]:
        a = alias_of(k)
        if len(a) >= 2:
            out.add(a)
    return sorted(out, key=len, reverse=True)


def all_names(fields):
    names = set()
    for f in fields:
        for r in f["rows"]:
            if not r["group"]:
                names.update(aliases(r))
    return sorted(names, key=len, reverse=True)


def scrub(text, names):
    for n in names:
        text = text.replace(n, "○○")
    return text


def build():
    if not os.path.exists(SRC):
        sys.exit("competitors.md 가 없습니다. 프로젝트 폴더에 넣어 주세요.")
    text = open(SRC, encoding="utf-8").read()
    show, fields = parse(text)
    names = all_names(fields)
    page = {"showNames": show, "updated": dt.date.today().isoformat(),
            "note": "순위는 임시이며 영업팀장 검토 후 바뀔 수 있습니다.", "fields": []}
    track = []
    for f in fields:
        items, n = [], 0
        for r in sorted(f["rows"], key=lambda x: x["rank"]):
            if r["group"]:
                label = r["name"]
            elif show:
                label = r["name"]
            else:
                label = f"{letters(n)}사"
                n += 1
            items.append({"rank": r["rank"], "label": label,
                          "point": r["point"] if show else scrub(r["point"], names),
                          "status": r["status"], "top": r["top"], "group": r["group"]})
            if show and not r["group"] and r["status"] == "확인됨" and r["keywords"]:
                daily = sum(1 for x in f["rows"] if not x["group"] and x["status"] == "확인됨" and x["rank"] < r["rank"]) < DAILY_TOP
                base = re.sub(r"\s*\(.*?\)", "", r["name"]).strip()
                track.append({"name": SAME.get(base, base), "field": f["short"], "strict": base in STRICT,
                              "aliases": aliases(r), "queries": r["keywords"], "daily": daily,
                              "corp": [base] + [x.strip() for x in re.findall(r"\((.*?)\)", r["name"])]})
        page["fields"].append({"name": f["name"], "short": f["short"], "items": items})

    # 같은 회사가 여러 분야에 있으면 로봇은 한 번만 (매일 추적이 하나라도 있으면 매일)
    merged = {}
    for t in track:
        m = merged.setdefault(t["name"], {"name": t["name"], "fields": [], "aliases": [], "queries": [], "daily": False, "strict": False})
        m["strict"] = m["strict"] or t["strict"]
        m["fields"].append(t["field"])
        m["aliases"] = sorted(set(m["aliases"]) | set(t["aliases"]), key=len, reverse=True)
        m["queries"] = list(dict.fromkeys(m["queries"] + t["queries"]))
        m["daily"] = m["daily"] or t["daily"]
        m["corp"] = list(dict.fromkeys(m.get("corp", []) + t["corp"]))  # 공시 검색용 법인명 후보 (운영사 포함)
    robot = {"showNames": show, "track": list(merged.values()) if show else []}

    # 회사별 카드 (실명 모드): 여러 분야에 나오는 회사는 하나로 합치고, 인사이트를 붙임
    if show:
        try:
            with open(INSIGHTS, encoding="utf-8") as fp:
                notes = json.load(fp)
        except (OSError, ValueError):
            notes = {}
        comps = {}
        for f in fields:
            for r in f["rows"]:
                if r["group"] or r["status"] != "확인됨":
                    continue
                key = re.sub(r"\s*\(.*?\)", "", r["name"]).strip()
                key = SAME.get(key, key)
                c = comps.setdefault(key, {"name": key, "full": r["name"], "fields": [], "rank": 99, "top": False, "points": []})
                c["fields"].append(f["short"])
                c["rank"] = min(c["rank"], r["rank"])
                c["top"] = c["top"] or r["top"]
                c["points"].append(f"{f['short']}: {r['point']}")
                if len(r["name"]) > len(c["full"]):
                    c["full"] = r["name"]
        for c in comps.values():
            if c["name"] in notes:
                c["insight"] = notes[c["name"]]
        unknown = [k for k in notes if k not in comps]
        if unknown:
            print("확인: insights.json 에 목록에 없는 회사가 있습니다:", ", ".join(unknown))
        page["companies"] = list(comps.values())

    with open(OUT_JS, "w", encoding="utf-8", newline="\n") as fp:
        fp.write("// 자동 생성 파일입니다. 원본은 competitors.md (담당자 PC) 입니다.\n")
        fp.write("window.COMP_DATA = " + json.dumps(page, ensure_ascii=False, indent=2) + ";\n")
    with open(OUT_JSON, "w", encoding="utf-8", newline="\n") as fp:
        fp.write(json.dumps(robot, ensure_ascii=False, indent=2) + "\n")

    if not show:  # 익명 모드: 만든 파일에 실명이 새지 않았는지 한 번 더 확인
        blob = open(OUT_JS, encoding="utf-8").read() + open(OUT_JSON, encoding="utf-8").read()
        leak = [n for n in names if n in blob]
        if leak:
            sys.exit(f"[중단] 익명 모드인데 실명이 남았습니다: {', '.join(leak)}")
    total = sum(len(f["items"]) for f in page["fields"])
    print(f"경쟁사 목록 반영: {len(fields)}개 분야, {total}개 항목, 표시 방식 {'실명' if show else '익명'}")
    if show:
        print(f"뉴스 로봇 추적: 매일 {sum(t['daily'] for t in robot['track'])}곳, 월요일 {len(robot['track'])}곳")


def names_only():
    if not os.path.exists(SRC):
        return [], False
    show, fields = parse(open(SRC, encoding="utf-8").read())
    return all_names(fields), show


if __name__ == "__main__":
    if sys.argv[1:] == ["names"]:
        n, show = names_only()
        print(("실명 모드" if show else "익명 모드") + ": " + ", ".join(n))
    else:
        build()
