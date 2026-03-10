import asyncio
from playwright.async_api import async_playwright
from datetime import datetime
import re

async def check_reservation():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, slow_mo=500)
        context = await browser.new_context()
        page = await context.new_page()

        print("네이버 지도에서 수아하다 옥길 검색 중...")
        await page.goto("https://map.naver.com/v5/search/수아하다 옥길")
        await page.wait_for_timeout(4000)

        # 검색 결과 iframe에서 첫 번째 업체 클릭
        search_iframe = page.frame_locator("iframe#searchIframe")
        first_result = search_iframe.locator(".place_bluelink").first
        await first_result.wait_for(timeout=7000)
        place_name = await first_result.inner_text()
        print(f"업체 클릭: {place_name.strip()}")
        await first_result.click()
        await page.wait_for_timeout(3000)

        # 상세 페이지 iframe
        detail_iframe = page.frame_locator("iframe#entryIframe")

        # 예약 탭 클릭
        try:
            booking_tab = detail_iframe.locator("a:has-text('예약'), button:has-text('예약')").first
            await booking_tab.wait_for(timeout=5000)
            print("예약 탭 클릭...")
            await booking_tab.click()
            await page.wait_for_timeout(3000)
        except Exception as e:
            print(f"예약 탭 못 찾음: {e}")

        # '날짜, 시간으로 검색' 드롭다운 찾기
        print("'날짜, 시간으로 검색' 드롭다운 찾는 중...")
        date_dropdown = None
        selectors = [
            "text=날짜, 시간으로 검색",
            "text=날짜",
            "[placeholder*='날짜']",
            "select",
            "[class*='date']",
            "[class*='calendar']",
        ]

        for sel in selectors:
            try:
                el = detail_iframe.locator(sel).first
                if await el.is_visible():
                    print(f"드롭다운 발견: {sel}")
                    date_dropdown = el
                    break
            except:
                continue

        if date_dropdown:
            print("드롭다운 클릭...")
            await date_dropdown.click()
            await page.wait_for_timeout(2000)
            await page.screenshot(path="C:/dev/dropdown_open.png")

            # 오늘 날짜 선택
            today = datetime.now()
            today_str = str(today.day)  # 오늘 날짜 숫자
            print(f"오늘 날짜 선택: {today_str}일")

            try:
                # 달력에서 날짜 버튼 클릭 (td, button, span 등 시도)
                day_selectors = [
                    f"td:has-text('{today_str}')",
                    f"button:has-text('{today_str}')",
                    f"span:has-text('{today_str}')",
                    f"[class*='day']:has-text('{today_str}')",
                ]
                day_clicked = False
                for dsel in day_selectors:
                    try:
                        els = detail_iframe.locator(dsel)
                        count = await els.count()
                        print(f"{dsel} → {count}개 발견")
                        if count > 0:
                            # 클릭 가능한 것 중 첫 번째
                            await els.first.click()
                            day_clicked = True
                            print(f"{today_str}일 클릭 성공!")
                            break
                    except Exception as ex:
                        print(f"  {dsel} 실패: {ex}")
                if not day_clicked:
                    print("날짜 클릭 실패 - 스크린샷 확인 필요")
                await page.wait_for_timeout(3000)
            except Exception as e:
                print(f"날짜 선택 실패: {e}")

            await page.wait_for_timeout(4000)
            await page.screenshot(path="C:/dev/after_date_select.png")
            print("날짜 선택 후 스크린샷 저장됨")

            # iframe 내부 스크롤 후 텍스트 추출
            print("\n=== 예약 가능 시간 및 디자이너 ===")
            try:
                # iframe 내부 전체 텍스트 추출 (JavaScript 사용)
                entry_frame = None
                for frame in page.frames:
                    if "entry" in frame.url or "booking" in frame.url or frame.name == "entryIframe":
                        entry_frame = frame
                        break

                if entry_frame:
                    # 스크롤 다운 후 전체 텍스트 추출
                    await entry_frame.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    await page.wait_for_timeout(2000)
                    all_text = await entry_frame.locator("body").inner_text()
                else:
                    all_text = await detail_iframe.locator("body").inner_text()

                # 텍스트 파일로 저장 (UTF-8)
                all_text_clean = all_text.replace('\xa0', ' ')
                with open("C:/dev/page_text.txt", "w", encoding="utf-8") as f:
                    f.write(all_text_clean)
                print("텍스트 파일 저장: C:/dev/page_text.txt")

                times = re.findall(r'\d{1,2}:\d{2}', all_text_clean)
                times = list(dict.fromkeys(times))
                with open("C:/dev/result.txt", "w", encoding="utf-8") as f:
                    if times:
                        f.write("=== 오늘 예약 가능 시간 ===\n")
                        for t in times:
                            f.write(f"  {t}\n")
                    else:
                        f.write("시간 정보 없음\n")
                print("결과 파일 저장: C:/dev/result.txt")
            except Exception as e:
                print(f"텍스트 추출 실패: {e}")

            await page.screenshot(path="C:/dev/final_result.png", full_page=True)
            print("최종 스크린샷 저장됨")
        else:
            print("드롭다운을 찾지 못했습니다. 스크린샷을 확인하세요.")
            await page.screenshot(path="C:/dev/no_dropdown.png")

        print("\n20초 후 종료...")
        await page.wait_for_timeout(20000)
        await browser.close()

asyncio.run(check_reservation())
