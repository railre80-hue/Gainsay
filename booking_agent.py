"""
수아하다 부천옥길점 예약 에이전트
Claude Code에서 자연어로 예약 조회/실행을 합니다.

사용 예시:
  python booking_agent.py "이번주 토요일 지희 원장 오전에 예약 가능한 시간 알려줘"
  python booking_agent.py "지희 원장 가장 빠르게 예약 가능한 날짜와 시간 알려줘"
  python booking_agent.py "지희 원장 2026-03-14 10:00 예약해줘"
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


# ── 날짜 파싱 ────────────────────────────────────
def get_this_weekday_date(weekday_name):
    """이번 주 특정 요일의 날짜 반환 (이미 지났으면 다음 주)"""
    target = WEEKDAY_MAP.get(weekday_name)
    if target is None:
        return None
    today = datetime.now()
    today_wd = today.weekday()
    diff = target - today_wd
    if diff <= 0:
        diff += 7
    result = today + timedelta(days=diff)
    return result.strftime("%Y-%m-%d")


def format_date(date_str):
    d = datetime.strptime(date_str, "%Y-%m-%d")
    return f"{d.month}/{d.day}({WEEKDAY_NAMES[d.weekday()]})"


# ── 자연어 파싱 ──────────────────────────────────
def parse_intent(text):
    """
    Returns:
        {
          "action": "check_times" | "find_earliest" | "book",
          "designer": str,
          "date": "YYYY-MM-DD" | None,
          "time": "HH:MM" | None,
          "ampm": "am" | "pm" | None,
        }
    """
    intent = {
        "action": None,
        "designer": None,
        "date": None,
        "time": None,
        "ampm": None,
    }

    # 디자이너 추출
    for name in DESIGNERS:
        if name in text:
            intent["designer"] = name
            break
    if not intent["designer"]:
        intent["designer"] = "지희"  # 기본값

    # 오전/오후 추출
    if re.search(r"오전|아침", text):
        intent["ampm"] = "am"
    elif re.search(r"오후|저녁", text):
        intent["ampm"] = "pm"

    # 날짜 추출 (YYYY-MM-DD)
    date_match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if date_match:
        intent["date"] = date_match.group(1)

    # 날짜 추출 (M/D 또는 M월 D일)
    if not intent["date"]:
        md_match = re.search(r"(\d{1,2})[월/](\d{1,2})", text)
        if md_match:
            m, d = int(md_match.group(1)), int(md_match.group(2))
            y = datetime.now().year
            try:
                intent["date"] = datetime(y, m, d).strftime("%Y-%m-%d")
            except ValueError:
                pass

    # 날짜 추출 (이번주/다음주 + 요일)
    if not intent["date"]:
        wd_match = re.search(r"(이번\s*주|다음\s*주|이번|다음)?([월화수목금토일])요일?", text)
        if wd_match:
            next_week = bool(re.search(r"다음", wd_match.group(0)))
            wday_name = wd_match.group(2)
            date = get_this_weekday_date(wday_name)
            if date and next_week:
                d = datetime.strptime(date, "%Y-%m-%d") + timedelta(days=7)
                date = d.strftime("%Y-%m-%d")
            intent["date"] = date

    # 시간 추출 (HH:MM)
    time_match = re.search(r"(\d{1,2}):(\d{2})", text)
    if time_match:
        intent["time"] = f"{int(time_match.group(1)):02d}:{time_match.group(2)}"

    # 시간 추출 (10시, 오전 10시)
    if not intent["time"]:
        hour_match = re.search(r"(\d{1,2})\s*시", text)
        if hour_match:
            h = int(hour_match.group(1))
            if intent["ampm"] == "pm" and h < 12:
                h += 12
            intent["time"] = f"{h:02d}:00"

    # 액션 결정
    if intent["time"] and intent["date"] and re.search(r"예약\s*해|예약\s*진행|예약\s*할게|예약\s*부탁", text):
        intent["action"] = "book"
    elif intent["date"] and re.search(r"가능|시간|언제|몇시", text):
        intent["action"] = "check_times"
    elif re.search(r"빠르|빨리|최대한|가장\s*빠|일찍", text):
        intent["action"] = "find_earliest"
    elif intent["date"]:
        intent["action"] = "check_times"
    else:
        intent["action"] = "find_earliest"

    return intent


# ── 응답 포맷 ────────────────────────────────────
def format_times_response(data, ampm=None):
    designer = data.get("designer", "")
    date_str = data.get("date", "")
    display = data.get("display", format_date(date_str) if date_str else "")
    times = data.get("times", [])

    if not times:
        return f"**{designer} 원장 {display}** — 예약 가능한 시간이 없습니다."

    if ampm == "am":
        times = [t for t in times if int(t.split(":")[0]) < 12]
    elif ampm == "pm":
        times = [t for t in times if int(t.split(":")[0]) >= 12]

    if not times:
        label = "오전" if ampm == "am" else "오후"
        return f"**{designer} 원장 {display}** — {label} 시간대 예약 가능한 시간이 없습니다."

    times_str = "  ".join(times)
    return (
        f"**{designer} 원장 {display}** 예약 가능 시간:\n\n"
        f"🕐 {times_str}\n\n"
        f"원하시는 시간을 말씀해 주시면 예약 진행해 드릴게요!"
    )


def format_earliest_response(data):
    designer = data.get("designer", "")
    results = data.get("results", [])
    ampm = data.get("ampm")

    if not results:
        return f"**{designer} 원장** — 현재 예약 가능한 시간이 없습니다."

    lines = [f"**{designer} 원장** 가장 빠른 예약 가능 시간:\n"]
    for r in results:
        times_str = "  ".join(r["times"][:6])
        lines.append(f"📅 **{r['display']}** — {times_str}")

    lines.append("\n원하시는 날짜와 시간을 말씀해 주시면 예약 진행해 드릴게요!")
    return "\n".join(lines)


def format_book_response(data):
    result = data.get("result", "")
    designer = data.get("designer", "")
    display = data.get("display", "")
    time = data.get("time", "")
    return f"**{designer} 원장 {display} {time}** — {result}"


# ── 메인 ─────────────────────────────────────────
def main():
    if len(sys.argv) < 2:
        print("사용법: python booking_agent.py \"자연어 요청\"")
        print("예시:")
        print('  python booking_agent.py "이번주 토요일 지희 원장 오전 예약 가능한 시간"')
        print('  python booking_agent.py "지희 원장 가장 빠른 예약 날짜 알려줘"')
        print('  python booking_agent.py "지희 원장 2026-03-14 10:00 예약해줘"')
        sys.exit(0)

    query = " ".join(sys.argv[1:])
    intent = parse_intent(query)

    print(f"[분석] 액션={intent['action']}, 디자이너={intent['designer']}, "
          f"날짜={intent['date']}, 시간={intent['time']}, 오전오후={intent['ampm']}")
    print()

    if intent["action"] == "check_times" and intent["date"]:
        data = run_cli("check-times", "--designer", intent["designer"],
                       "--date", intent["date"])
        if "error" in data:
            print(f"❌ 오류: {data['error']}")
        else:
            print(format_times_response(data, intent["ampm"]))

    elif intent["action"] == "find_earliest":
        args = ["find-earliest", "--designer", intent["designer"]]
        if intent["ampm"]:
            args += ["--ampm", intent["ampm"]]
        data = run_cli(*args, timeout=180)
        if "error" in data:
            print(f"❌ 오류: {data['error']}")
        else:
            print(format_earliest_response(data))

    elif intent["action"] == "book":
        print(f"🔄 예약 진행 중... {intent['designer']} 원장 "
              f"{format_date(intent['date'])} {intent['time']}")
        print("(완료까지 1~2분 소요될 수 있습니다)")
        print()
        data = run_cli("book", "--designer", intent["designer"],
                       "--date", intent["date"], "--time", intent["time"],
                       timeout=300)
        if "error" in data:
            print(f"❌ 오류: {data['error']}")
        else:
            print(format_book_response(data))

    else:
        print(f"❌ 요청을 이해하지 못했습니다. 다시 입력해 주세요.")
        print("예: '이번주 토요일 지희 원장 오전 가능한 시간', '지희 원장 가장 빠른 예약'")


if __name__ == "__main__":
    main()
