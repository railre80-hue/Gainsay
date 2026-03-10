import asyncio
from playwright.async_api import async_playwright

LOG = open("C:/dev/debug_log.txt", "w", encoding="utf-8")
def log(msg): LOG.write(msg + "\n"); LOG.flush()

async def debug():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=False, slow_mo=300)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        await page.goto("https://map.naver.com/v5/search/수아하다 옥길", wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)

        search_iframe = page.frame_locator("iframe#searchIframe")
        first_result = search_iframe.locator(".place_bluelink").first
        await first_result.wait_for(timeout=15000)
        await first_result.click()
        await page.wait_for_timeout(3000)

        detail_iframe = page.frame_locator("iframe#entryIframe")
        booking_tab = detail_iframe.locator("a:has-text('예약'), button:has-text('예약')").first
        await booking_tab.wait_for(timeout=5000)
        await booking_tab.click()
        await page.wait_for_timeout(3000)

        date_dropdown = detail_iframe.locator("text=날짜, 시간으로 검색").first
        await date_dropdown.wait_for(timeout=5000)
        await date_dropdown.click()
        await page.wait_for_timeout(2000)

        # iframe에서 HTML 추출 및 셀렉터 테스트
        for frame in page.frames:
            if "entry" in frame.url or frame.name == "entryIframe":
                html = await frame.locator("body").inner_html()
                with open("C:/dev/calendar_html.txt", "w", encoding="utf-8") as f:
                    f.write(html[:15000])
                log("HTML 저장됨")

                selectors_to_try = [
                    "text=다음 달",
                    "text=다음달",
                    "[aria-label='다음 달']",
                    "[aria-label='다음달']",
                    "a:has-text('다음')",
                    "span:has-text('다음')",
                    "[class*='next']",
                    "[class*='Next']",
                    "[class*='btn_next']",
                ]
                for sel in selectors_to_try:
                    try:
                        el = frame.locator(sel).first
                        visible = await el.is_visible()
                        log(f"{sel} → visible: {visible}")
                    except Exception as e:
                        log(f"{sel} → 오류: {str(e)[:100]}")
                break

        await page.screenshot(path="C:/dev/calendar_debug.png")
        log("스크린샷 저장됨")
        log("15초 후 종료...")
        await page.wait_for_timeout(15000)
        await browser.close()

asyncio.run(debug())
LOG.close()
