"""
CNT 데일리 마켓 트렌드 - 원두 시세(아라비카·로부스타) 주간 입력 처리

담당자가 매주 금요일 종가를 data/coffee.csv 에 한 줄씩 넣으면
이 프로그램이 검사하고, 원화 환산값을 계산해 data/live.json · data/live.js 에 반영합니다.

사용법 (GitHub 입력 양식이 자동으로 실행하므로 직접 칠 일은 거의 없습니다)
  python scripts/coffee.py add --kc 385.20 --kc-month 2027-03 --rc 4850 --rc-month 2027-01 [--date 2026-11-27] [--confirm]
  python scripts/coffee.py build      장부 검사 후 숫자 보관함에 반영
  python scripts/coffee.py remind     월요일에 지난주 입력이 없으면 실패(=알림 메일)로 끝냄
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys

KST = dt.timezone(dt.timedelta(hours=9))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_PATH = os.path.join(ROOT, "data", "coffee.csv")
JSON_PATH = os.path.join(ROOT, "data", "live.json")
JS_PATH = os.path.join(ROOT, "data", "live.js")

WEEKS = 12        # 페이지에 보여줄 주 수
MIN_WEEKS = 5     # 이보다 적게 입력되면 샘플을 계속 보여줌 (4주 전 대비 계산에 5주 필요)
JUMP = 0.10       # 같은 월물인데 전주보다 10% 넘게 다르면 오타 의심
FIELDS = ["date", "kc", "kc_month", "rc", "rc_month"]
RANGE = {"kc": (50, 1000), "rc": (500, 15000)}
NAME = {"kc": "아라비카", "rc": "로부스타"}
SOURCE = {"kc": "ICE KC 근월물 · 금요일 종가 (담당자 입력)", "rc": "ICE RC 근월물 · 금요일 종가 (담당자 입력)"}

# 첫 입력 전까지 보여줄 샘플 (12주)
SAMPLE = {
    "kc": [341.5, 338.2, 344.0, 349.8, 346.1, 352.3, 349.0, 357.0, 355.1, 362.4, 370.0, 385.2],
    "rc": [4720, 4780, 4810, 4760, 4830, 4900, 4880, 4950, 4990, 4880, 4910, 4850],
}


class InputError(Exception):
    pass


# ---------------------------------------------------------------- 장부 읽기·쓰기
def parse_row(r):
    try:
        d = dt.date.fromisoformat((r.get("date") or "").strip())
    except ValueError:
        raise InputError(f"날짜 '{r.get('date')}' 형식이 틀렸습니다. 예: 2026-11-27")
    if d.weekday() > 4:
        raise InputError(f"{d}는 주말입니다. 그 주 금요일(휴장이면 마지막 거래일) 날짜를 넣어 주세요.")
    out = {"date": d}
    for k in ("kc", "rc"):
        raw = (r.get(k) or "").replace(",", "").strip()
        try:
            v = float(raw)
        except ValueError:
            raise InputError(f"{NAME[k]} 값 '{r.get(k)}'이 숫자가 아닙니다.")
        lo, hi = RANGE[k]
        if not lo <= v <= hi:
            raise InputError(f"{NAME[k]} 값 {v}이 상식적인 범위({lo}~{hi})를 벗어났습니다. 단위를 확인해 주세요.")
        m = (r.get(k + "_month") or "").strip()
        if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", m):
            raise InputError(f"{NAME[k]} 월물 '{m}' 형식이 틀렸습니다. 예: 2027-03 (2027년 3월물)")
        out[k] = v
        out[k + "_month"] = m
    return out


def read_rows():
    if not os.path.exists(CSV_PATH):
        return []
    with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
        raw = list(csv.DictReader(f))
    rows = []
    for i, r in enumerate(raw, start=2):
        if not any((v or "").strip() for v in r.values() if isinstance(v, str)):
            continue
        try:
            rows.append(parse_row(r))
        except InputError as e:
            raise InputError(f"coffee.csv {i}번째 줄: {e}")
    rows.sort(key=lambda r: r["date"])
    return rows


def write_rows(rows):
    with open(CSV_PATH, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(FIELDS)
        for r in rows:
            w.writerow([r["date"].isoformat(), f"{r['kc']:g}", r["kc_month"], f"{r['rc']:g}", r["rc_month"]])


def monday(d):
    return d - dt.timedelta(days=d.weekday())


def validate(rows, confirm=False):
    """장부 전체 검사. 문제가 있으면 InputError, 확인만 필요한 건 경고 목록으로 돌려줌."""
    warns = []
    seen = {}
    for r in rows:
        wk = monday(r["date"])
        if wk in seen:
            raise InputError(f"{seen[wk]}와 {r['date']}가 같은 주입니다. 한 주에 한 줄만 넣어 주세요.")
        seen[wk] = r["date"]
    for prev, cur in zip(rows, rows[1:]):
        for k in ("kc", "rc"):
            if prev[k + "_month"] != cur[k + "_month"]:
                continue  # 월물 교체 주는 가격이 뛰어 보일 수 있으므로 검사 제외
            ch = cur[k] / prev[k] - 1
            if abs(ch) > JUMP:
                msg = f"{cur['date']} {NAME[k]} {cur[k]:g} (전주 {prev[k]:g}, {ch * 100:+.1f}%)"
                if confirm:
                    warns.append(msg + " - 담당자 확인 완료")
                else:
                    raise InputError(msg + ": 같은 월물인데 10% 넘게 변했습니다. 오타가 아니라면 '확인했음'에 체크하고 다시 실행해 주세요.")
    return warns


# ---------------------------------------------------------------- 숫자 보관함
def load():
    with open(JSON_PATH, encoding="utf-8") as f:
        return json.load(f)


def save(data):
    text = json.dumps(data, ensure_ascii=False, indent=2)
    with open(JSON_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")
    with open(JS_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write("// 자동 생성 파일입니다. 직접 고치지 말고 data/coffee.csv 와 scripts/ 를 고치세요.\n")
        f.write("window.LIVE_DATA = " + text + ";\n")


def fx_on(d, fx_daily):
    """그 날짜(또는 그 이전 가장 가까운 영업일)의 환율"""
    best = None
    for p in fx_daily:
        if p["d"] <= d.isoformat():
            best = p["v"]
        else:
            break
    return best


def to_krw(k, v, fx):
    if fx is None:
        return None
    return round(v / 100 * 2.2046 * fx if k == "kc" else v / 1000 * fx)


def build(data, rows):
    """장부 → 숫자 보관함의 kc·rc 부분"""
    fx = data.get("fx") or {}
    fx_daily = fx.get("daily") or []
    fx_dates = fx.get("dates") or data.get("weeks") or []
    status = {"rows": len(rows), "needed": MIN_WEEKS, "latest": None, "expected": fx_dates[-1] if fx_dates else None, "stale": False}

    if len(rows) < MIN_WEEKS:
        dates = fx_dates[-WEEKS:]
        fxw = (fx.get("weekly") or [])[-WEEKS:]
        for k in ("kc", "rc"):
            vals = SAMPLE[k][-len(dates):]
            data[k] = {
                "sample": True, "dates": dates, "weekly": vals, "months": None, "roll": False,
                "krw": [to_krw(k, v, fxw[i] if i < len(fxw) else None) for i, v in enumerate(vals)],
                "source": SOURCE[k].replace(" (담당자 입력)", ""),
            }
        data["coffeeStatus"] = status
        return

    last = rows[-WEEKS:]
    for k in ("kc", "rc"):
        months = [r[k + "_month"] for r in last]
        data[k] = {
            "sample": False,
            "dates": [r["date"].isoformat() for r in last],
            "weekly": [r[k] for r in last],
            "months": months,
            "roll": months[-1] != months[-2],
            "krw": [to_krw(k, r[k], fx_on(r["date"], fx_daily)) for r in last],
            "source": SOURCE[k],
        }
    status["latest"] = last[-1]["date"].isoformat()
    if status["expected"]:
        status["stale"] = monday(last[-1]["date"]) < monday(dt.date.fromisoformat(status["expected"]))
    data["coffeeStatus"] = status


# ---------------------------------------------------------------- 명령
def default_friday(today):
    """가장 최근에 종가가 확정된 금요일 (금요일 당일에는 지난주 금요일)"""
    back = (today.weekday() - 4) % 7 or 7
    return today - dt.timedelta(days=back)


def cmd_add(a):
    today = dt.datetime.now(KST).date()
    date = (a.date or "").strip() or default_friday(today).isoformat()
    new = parse_row({"date": date, "kc": a.kc, "kc_month": a.kc_month, "rc": a.rc, "rc_month": a.rc_month})
    if new["date"] > today:
        raise InputError(f"{new['date']}는 미래 날짜입니다.")
    rows = [r for r in read_rows() if monday(r["date"]) != monday(new["date"])]  # 같은 주는 고쳐 쓰기
    replaced = len(rows) != len(read_rows())
    rows.append(new)
    rows.sort(key=lambda r: r["date"])
    warns = validate(rows, confirm=a.confirm)
    write_rows(rows)
    print(f"{'수정' if replaced else '입력'} 완료: {new['date']} 아라비카 {new['kc']:g} ({new['kc_month']}) / 로부스타 {new['rc']:g} ({new['rc_month']})")
    for w in warns:
        print("확인:", w)
    cmd_build(a)


def cmd_build(a):
    rows = read_rows()
    for w in validate(rows, confirm=True):
        print("확인:", w)
    data = load()
    build(data, rows)
    save(data)
    st = data["coffeeStatus"]
    if data["kc"]["sample"]:
        print(f"원두 시세 입력 {st['rows']}주 / 최소 {MIN_WEEKS}주 필요 - 그때까지 샘플을 보여줍니다.")
    else:
        for k in ("kc", "rc"):
            o = data[k]
            ch = (o["weekly"][-1] / o["weekly"][-2] - 1) * 100
            roll = " · 월물 교체 주" if o["roll"] else ""
            print(f"{NAME[k]} {o['dates'][-1]} {o['weekly'][-1]:g} (전주 대비 {ch:+.2f}%{roll}) 원화 환산 {o['krw'][-1]}원/kg")
        if st["stale"]:
            print(f"주의: 지난주({st['expected']}) 원두 시세가 아직 입력되지 않았습니다.")


def cmd_remind(a):
    data = load()
    st = data.get("coffeeStatus") or {}
    today = dt.datetime.now(KST).date()
    if today.weekday() == 0 and (st.get("stale") or data.get("kc", {}).get("sample")):
        sys.exit(f"[알림] 지난주({st.get('expected')}) 원두 금요일 종가가 입력되지 않았습니다. 08:30 발행 전에 입력해 주세요.")
    print("원두 시세 입력 상태 정상")


def main():
    p = argparse.ArgumentParser(description="원두 시세 주간 입력")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--date", default="")
    a.add_argument("--kc", required=True)
    a.add_argument("--kc-month", required=True)
    a.add_argument("--rc", required=True)
    a.add_argument("--rc-month", required=True)
    a.add_argument("--confirm", action="store_true")
    sub.add_parser("build")
    sub.add_parser("remind")
    args = p.parse_args()
    try:
        {"add": cmd_add, "build": cmd_build, "remind": cmd_remind}[args.cmd](args)
    except InputError as e:
        sys.exit("[입력 오류] " + str(e) + "\n저장하지 않았습니다. 페이지에는 이전 숫자가 그대로 남아 있습니다.")


if __name__ == "__main__":
    main()
