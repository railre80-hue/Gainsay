from datetime import datetime
from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout

PROFILE_DIR = "profile"
URL = "https://pcmap.place.naver.com/hairshop/1279848027/stylist"

def pick_today_if_possible(page):
    """
    네이버 예약 UI는 종종 iframe/동적 렌더링이라 구조가 바뀝니다.
    여기선 '오늘' 버튼/텍스트가 보이면 눌러보는 정도의 '부드러운' 시도만 합니다.
    """
    candidates = [
        "text=오늘",
        "button:has-text('오늘')",
        "[aria-label*='오늘']",
    ]
    for sel in candidates:
        try:
            page.locator(sel).first.click(timeout=1500)
            return True
        except Exception:
            pass
    return False

def extract_time_slots(page):
    """
    시간 슬롯은 보통 버튼/리스트로 표시됩니다.
    가능한 넓게 잡아서 텍스트에서 'HH:MM' 패턴만 모읍니다.
    """
    import re
    time_re = re.compile(r"\b([01]\d|2[0-3]):[0-5]\d\b")

    # 페이지 전체에서 후보 텍스트를 넓게 수집
    texts = []
    # 흔히 시간 슬롯이 버튼으로 나옴
    for loc in [
        "button",
        "[role='button']",
        "a",
        "[class*='time']",
        "[data-testid*='time']",
        "[aria-label*=':']",
    ]:
        try:
            els = page.locator(loc)
            cnt = min(els.count(), 400)
            for i in range(cnt):
                t = (els.nth(i).inner_text(timeout=800) or "").strip()
                if t:
                    texts.append(t)
        except Exception:
            continue

    found = []
    for t in texts:
        for m in time_re.findall(t):
            found.append(m)

    # 중복 제거 + 정렬
    found = sorted(set(found), key=lambda x: (int(x.split(":")[0]), int(x.split(":")[1])))
    return found

def main():
    today = datetime.now().strftime("%Y-%m-%d")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            args=["--start-maximized"],
        )
        page = ctx.new_page()
        page.goto(URL, wait_until="domcontentloaded")

        # 페이지가 완전히 그려질 시간을 조금 줌
        page.wait_for_timeout(2000)

        # 가능하면 오늘 선택
        pick_today_if_possible(page)

        # 슬롯 로딩 기다렸다가 추출 시도
        try:
            page.wait_for_timeout(2500)
        except PwTimeout:
            pass

        slots = extract_time_slots(page)

        print(f"\n[수아하다] 오늘({today}) 예약 가능 시간(탐지된 항목)")
        if slots:
            print(" - " + ", ".join(slots))
        else:
            print(" - 시간을 자동으로 못 읽었습니다.")
            print("   브라우저에 표시된 '예약 시간' 영역을 스크롤해서 보이게 만든 뒤")
            print("   다시 이 스크립트를 실행해보세요. (UI가 iframe/동적이면 자동 추출이 어려울 수 있음)")

        # 창을 바로 닫지 않고 확인할 시간을 줌
        print("\n브라우저는 열린 상태로 둡니다(확인 후 닫아도 됨).")
        page.wait_for_timeout(10_000_000)

if __name__ == "__main__":
    main()