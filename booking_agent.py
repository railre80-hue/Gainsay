"""
수아하다 부천옥길점 예약 에이전트
Claude Code / Claude Desktop MCP에서 자연어로 예약 조회/실행을 합니다.

지원하는 표현 예시:
  "이번주 토요일 지희 원장 오전에 예약 가능한 시간 알려줘"
  "이번 주중에 14시 이후 가능한 날짜?"
  "이번 주말(토, 일) 14~15시 사이에 예약 가능한지?"
  "지희 원장 가장 빠르게 예약 가능한 날짜와 시간 알려줘"
  "지희 원장 2026-03-14 10:00 예약해줘"
"""

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta

# ── 설정 ─────────────────────────────────────────
DESIGNERS = ["혜리", "주형", "유진", "규리", "지희"]
WEEKDAY_MAP = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}
WEEKDAY_NAMES = ["월", "화", "수", "목", "금", "토", "일"]


# ── CLI 호출 헬퍼 ────────────────────────────────
def run_cli(*args, timeout=120):
    cmd = ["node", "booking_cli.js"] + list(args)
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd="/home/user/Gainsay",
        )
        if result.stdout.strip():
            return json.loads(result.stdout.strip())
        return {"error": result.stderr.strip() or "출력 없음"}
    except subprocess.TimeoutExpired:
        return {"error": "시간 초과 (브라우저 응답 없음)"}
    except json.JSONDecodeError as e:
        return {"error": f"JSON 파싱 오류: {e}", "raw": result.stdout}
    except Exception as e:
        return {"error": str(e)}


# ── 날짜 헬퍼 ────────────────────────────────────
def get_weekday_date(weekday_name, next_week=False):
    """이번 주(또는 다음 주) 특정 요일 날짜 반환"""
    target = WEEKDAY_MAP.get(weekday_name)
    if target is None:
        return None
    today = datetime.now()
    diff = target - today.weekday()
    if diff <= 0:
        diff += 7
    if next_week:
        diff += 7
    return (today + timedelta(days=diff)).strftime("%Y-%m-%d")


def get_this_weekdays():
    """이번 주 월~금 중 오늘 이후 날짜 목록 (정렬)"""
    today = datetime.now()
    result = []
    for wd in range(0, 5):  # 월=0 ~ 금=4
        diff = wd - today.weekday()
        if diff < 0:
            diff += 7  # 이미 지난 요일 → 다음 주
        d = today + timedelta(days=diff)
        result.append(d.strftime("%Y-%m-%d"))
    return sorted(result)


def get_this_weekend():
    """이번 주 토, 일 날짜 목록"""
    return [get_weekday_date("토"), get_weekday_date("일")]


def format_date(date_str):
    d = datetime.strptime(date_str, "%Y-%m-%d")
    return f"{d.month}/{d.day}({WEEKDAY_NAMES[d.weekday()]})"


# ── 시간 필터 헬퍼 ────────────────────────────────
def filter_times(times, time_from=None, time_to=None, ampm=None):
    """
    time_from: 이 시각 이후 (포함), int 시간
    time_to:   이 시각 이하 (포함), int 시간
    ampm:      'am'(오전 < 12) 또는 'pm'(오후 >= 12)
    """
    result = []
    for t in times:
        try:
            h = int(t.split(":")[0])
        except Exception:
            continue
        if ampm == "am" and h >= 12:
            continue
        if ampm == "pm" and h < 12:
            continue
        if time_from is not None and h < time_from:
            continue
        if time_to is not None and h > time_to:
            continue
        result.append(t)
    return result


# ── 자연어 파싱 ──────────────────────────────────
def parse_intent(text):
    """
    Returns:
        {
          "action":    "check_times" | "check_multi_dates" | "find_earliest" | "book",
          "designer":  str,
          "dates":     ["YYYY-MM-DD", ...],   # 단일 또는 복수
          "time":      "HH:MM" | None,        # 예약 실행 시 사용
          "time_from": int | None,            # 시 이후 (예: 14)
          "time_to":   int | None,            # 시 이하 (예: 15)
          "ampm":      "am" | "pm" | None,
        }
    """
    intent = {
        "action": None,
        "designer": None,
        "dates": [],
        "time": None,
        "time_from": None,
        "time_to": None,
        "ampm": None,
    }

    # ── 디자이너 추출 ──
    for name in DESIGNERS:
        if name in text:
            intent["designer"] = name
            break
    if not intent["designer"]:
        intent["designer"] = "지희"

    # ── 오전/오후 추출 ──
    if re.search(r"오전|아침", text):
        intent["ampm"] = "am"
    elif re.search(r"오후|저녁", text):
        intent["ampm"] = "pm"

    # ── 시간 범위 추출 (X~Y시, X-Y시, X시에서 Y시, X시부터 Y시) ──
    range_match = re.search(
        r"(\d{1,2})\s*(?:[~\-–]|시\s*(?:에서|부터|~))\s*(\d{1,2})\s*시", text
    )
    if range_match:
        h1, h2 = int(range_match.group(1)), int(range_match.group(2))
        # 오후 문맥이면 보정
        if intent["ampm"] == "pm":
            if h1 < 12: h1 += 12
            if h2 < 12: h2 += 12
        intent["time_from"] = min(h1, h2)
        intent["time_to"] = max(h1, h2)

    # ── 시간 이후/이전 추출 ──
    if intent["time_from"] is None:
        after_match = re.search(r"(\d{1,2})\s*시\s*(이후|부터|~)", text)
        if after_match:
            h = int(after_match.group(1))
            if intent["ampm"] == "pm" and h < 12:
                h += 12
            intent["time_from"] = h

    before_match = re.search(r"(\d{1,2})\s*시\s*(이전|까지)", text)
    if before_match:
        h = int(before_match.group(1))
        if intent["ampm"] == "pm" and h < 12:
            h += 12
        intent["time_to"] = h

    # ── 날짜 추출 우선순위 ──

    # 1) YYYY-MM-DD
    date_match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if date_match:
        intent["dates"] = [date_match.group(1)]

    # 2) M월 D일 또는 M/D
    if not intent["dates"]:
        md_match = re.search(r"(\d{1,2})[월/](\d{1,2})", text)
        if md_match:
            m, d = int(md_match.group(1)), int(md_match.group(2))
            y = datetime.now().year
            try:
                intent["dates"] = [datetime(y, m, d).strftime("%Y-%m-%d")]
            except ValueError:
                pass

    # 3) 주말 (토, 일 모두)
    if not intent["dates"] and re.search(r"주말", text):
        intent["dates"] = get_this_weekend()

    # 4) 주중 (월~금)
    if not intent["dates"] and re.search(r"주중|평일|평일중", text):
        intent["dates"] = get_this_weekdays()

    # 5) 복수 요일 (토, 일 / 토·일 / 토일)
    if not intent["dates"]:
        multi_wd = re.findall(r"([월화수목금토일])(?:요일)?", text)
        # 시간 숫자와 겹치는 것 제거 (단독 글자만)
        valid_wds = [w for w in multi_wd if w in WEEKDAY_MAP]
        if len(valid_wds) >= 2:
            next_week = bool(re.search(r"다음\s*주", text))
            dates = []
            for w in valid_wds:
                d = get_weekday_date(w, next_week=next_week)
                if d:
                    dates.append(d)
            if dates:
                intent["dates"] = sorted(set(dates))

    # 6) 단일 요일 (토요일, 토요, 토 모두 인식)
    if not intent["dates"]:
        wd_match = re.search(r"(이번\s*주|다음\s*주)?([월화수목금토일])(요일?)?", text)
        if wd_match:
            next_week = bool(re.search(r"다음", wd_match.group(0)))
            d = get_weekday_date(wd_match.group(2), next_week=next_week)
            if d:
                intent["dates"] = [d]

    # ── 예약 시간 추출 (HH:MM) ──
    time_match = re.search(r"(\d{1,2}):(\d{2})", text)
    if time_match:
        intent["time"] = f"{int(time_match.group(1)):02d}:{time_match.group(2)}"

    # ── 예약 시간 추출 (X시) — 범위가 없을 때만 ──
    if not intent["time"] and intent["time_from"] is None:
        hour_match = re.search(r"(\d{1,2})\s*시(?!\s*[이부~])", text)
        if hour_match:
            h = int(hour_match.group(1))
            if intent["ampm"] == "pm" and h < 12:
                h += 12
            intent["time"] = f"{h:02d}:00"

    # ── 액션 결정 ──
    if intent["time"] and intent["dates"] and re.search(
        r"예약\s*해|예약\s*진행|예약\s*할게|예약\s*부탁|예약\s*해줘", text
    ):
        intent["action"] = "book"
    elif len(intent["dates"]) > 1:
        intent["action"] = "check_multi_dates"
    elif intent["dates"]:
        intent["action"] = "check_times"
    elif re.search(r"빠르|빨리|최대한|가장\s*빠|일찍", text):
        intent["action"] = "find_earliest"
    else:
        intent["action"] = "find_earliest"

    return intent


# ── 응답 포맷 ────────────────────────────────────
def format_times_response(data, intent):
    designer = data.get("designer", "")
    date_str = data.get("date", "")
    display = data.get("display", format_date(date_str) if date_str else "")
    times = data.get("times", [])

    times = filter_times(times,
                         time_from=intent.get("time_from"),
                         time_to=intent.get("time_to"),
                         ampm=intent.get("ampm"))

    if not times:
        range_desc = _range_desc(intent)
        return f"**{designer} 원장 {display}** — {range_desc} 예약 가능한 시간이 없습니다."

    times_str = "  ".join(times)
    return (
        f"**{designer} 원장 {display}** 예약 가능 시간:\n\n"
        f"🕐 {times_str}\n\n"
        f"원하시는 시간을 말씀해 주시면 예약 진행해 드릴게요!"
    )


def format_multi_dates_response(results, intent):
    designer = intent["designer"]
    range_desc = _range_desc(intent)
    lines = [f"**{designer} 원장** {range_desc} 예약 가능한 시간:\n"]

    any_found = False
    for date_str, times in results:
        filtered = filter_times(times,
                                time_from=intent.get("time_from"),
                                time_to=intent.get("time_to"),
                                ampm=intent.get("ampm"))
        if filtered:
            any_found = True
            lines.append(f"📅 **{format_date(date_str)}** — {', '.join(filtered)}")
        else:
            lines.append(f"📅 **{format_date(date_str)}** — 없음")

    if not any_found:
        return f"**{designer} 원장** {range_desc} 예약 가능한 시간이 없습니다."

    lines.append("\n원하시는 날짜와 시간을 말씀해 주시면 예약 진행해 드릴게요!")
    return "\n".join(lines)


def format_earliest_response(data, intent):
    designer = data.get("designer", "")
    results = data.get("results", [])

    if not results:
        return f"**{designer} 원장** — 현재 예약 가능한 시간이 없습니다."

    lines = [f"**{designer} 원장** 가장 빠른 예약 가능 시간:\n"]
    for r in results:
        filtered = filter_times(r["times"],
                                time_from=intent.get("time_from"),
                                time_to=intent.get("time_to"),
                                ampm=intent.get("ampm"))
        if filtered:
            lines.append(f"📅 **{r['display']}** — {', '.join(filtered[:6])}")

    lines.append("\n원하시는 날짜와 시간을 말씀해 주시면 예약 진행해 드릴게요!")
    return "\n".join(lines)


def format_book_response(data):
    return (f"**{data.get('designer')} 원장 "
            f"{data.get('display', '')} {data.get('time', '')}** — {data.get('result', '')}")


def _range_desc(intent):
    """시간 조건 설명 문자열"""
    tf, tt, ampm = intent.get("time_from"), intent.get("time_to"), intent.get("ampm")
    if tf is not None and tt is not None:
        return f"{tf}시~{tt}시 사이"
    if tf is not None:
        return f"{tf}시 이후"
    if tt is not None:
        return f"{tt}시 이전"
    if ampm == "am":
        return "오전"
    if ampm == "pm":
        return "오후"
    return ""


# ── 메인 ─────────────────────────────────────────
def main():
    if len(sys.argv) < 2:
        print("사용법: python booking_agent.py \"자연어 요청\"")
        print("\n예시:")
        print('  python booking_agent.py "이번주 토요일 지희 원장 오전 예약 가능한 시간"')
        print('  python booking_agent.py "이번 주중에 14시 이후 가능한 날짜"')
        print('  python booking_agent.py "이번 주말 토일 14~15시 사이에 가능한지"')
        print('  python booking_agent.py "지희 원장 가장 빠른 예약 날짜 알려줘"')
        print('  python booking_agent.py "지희 원장 2026-03-14 10:00 예약해줘"')
        sys.exit(0)

    query = " ".join(sys.argv[1:])
    intent = parse_intent(query)

    print(f"[분석] 액션={intent['action']}, 디자이너={intent['designer']}, "
          f"날짜={intent['dates']}, 시간={intent['time']}, "
          f"시간범위={intent['time_from']}~{intent['time_to']}, 오전오후={intent['ampm']}")
    print()

    action = intent["action"]
    designer = intent["designer"]

    # ── 단일 날짜 시간 조회 ──
    if action == "check_times" and intent["dates"]:
        data = run_cli("check-times", "--designer", designer, "--date", intent["dates"][0])
        if "error" in data:
            print(f"❌ 오류: {data['error']}")
        else:
            print(format_times_response(data, intent))

    # ── 복수 날짜 시간 조회 (주말, 주중 등) ──
    elif action == "check_multi_dates":
        print(f"🔍 {len(intent['dates'])}개 날짜 조회 중...\n")
        results = []
        for date_str in intent["dates"]:
            print(f"  → {format_date(date_str)} 조회 중...", end=" ", flush=True)
            data = run_cli("check-times", "--designer", designer, "--date", date_str)
            times = data.get("times", []) if "error" not in data else []
            results.append((date_str, times))
            print("완료")
        print()
        print(format_multi_dates_response(results, intent))

    # ── 가장 빠른 예약 조회 ──
    elif action == "find_earliest":
        cli_args = ["find-earliest", "--designer", designer]
        # 오전/오후 필터가 있으면 전달 (세부 필터는 결과 후처리)
        if intent["ampm"] and intent["time_from"] is None:
            cli_args += ["--ampm", intent["ampm"]]
        data = run_cli(*cli_args, timeout=180)
        if "error" in data:
            print(f"❌ 오류: {data['error']}")
        else:
            print(format_earliest_response(data, intent))

    # ── 예약 실행 ──
    elif action == "book":
        date_str = intent["dates"][0]
        time_str = intent["time"]
        print(f"🔄 예약 진행 중... {designer} 원장 {format_date(date_str)} {time_str}")
        print("(완료까지 1~2분 소요될 수 있습니다)\n")
        data = run_cli("book", "--designer", designer,
                       "--date", date_str, "--time", time_str, timeout=300)
        if "error" in data:
            print(f"❌ 오류: {data['error']}")
        else:
            print(format_book_response(data))

    else:
        print("❌ 요청을 이해하지 못했습니다.")
        print("예: '이번주 토요일 지희 원장 오전 가능한 시간', '지희 원장 가장 빠른 예약'")


if __name__ == "__main__":
    main()
