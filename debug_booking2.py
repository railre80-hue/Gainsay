"""
수아하다 Naver 예약 페이지 상세 디버그 - 파일로 출력
"""
import asyncio
import os
from playwright.async_api import async_playwright

PROFILE_DIR = r"c:\dev\naver-salon-agent\profile"
DESIGNER = "혜리"
OUT_DIR = r"c:\dev\debug_screenshots"
LOG_FILE = r"c:\dev\debug_booking2.log"

os.makedirs(OUT_DIR, exist_ok=True)
log = open(LOG_FILE, "w", encoding="utf-8")

def p(*args):
    msg = " ".join(str(a) for a in args)
    print(msg)
    log.write(msg + "\n")
    log.flush()

async def main():
    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            args=["--start-maximized"],
        )
        page = await ctx.new_page()

        p("[1] 네이버 지도 이동")
        await page.goto("https://map.naver.com/v5/search/수아하다 옥길", wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)
        p(f"  page URL: {page.url}")
        p(f"  frames: {[(f.name, f.url[:60]) for f in page.frames]}")

        p("\n[2] .place_bluelink 클릭")
        search_iframe = page.frame_locator("iframe#searchIframe")
        try:
            count = await search_iframe.locator(".place_bluelink").count()
            p(f"  .place_bluelink 개수: {count}")
            if count > 0:
                text = await search_iframe.locator(".place_bluelink").first.inner_text()
                p(f"  첫번째 텍스트: {text!r}")
                await search_iframe.locator(".place_bluelink").first.click()
                await page.wait_for_timeout(5000)
                p(f"  클릭 후 frames: {[(f.name, f.url[:60]) for f in page.frames]}")
        except Exception as e:
            p(f"  오류: {e}")

        await page.screenshot(path=f"{OUT_DIR}\\dbg2_after_click.png")

        p("\n[3] entryIframe 탐색")
        # iframe#entryIframe이 존재하는지
        entry_el = await page.query_selector("iframe#entryIframe")
        p(f"  iframe#entryIframe 존재: {entry_el is not None}")

        if entry_el:
            entry_frame = await entry_el.content_frame()
            p(f"  content_frame URL: {entry_frame.url if entry_frame else 'None'}")
            if entry_frame:
                try:
                    body = await entry_frame.locator("body").inner_text()
                    p(f"  body 텍스트 (처음 500자):\n{body[:500]}")
                except Exception as e:
                    p(f"  body 텍스트 오류: {e}")

        p("\n[4] 예약 탭 찾기")
        # searchIframe 안에서도 찾아보기
        search_frame = None
        for f in page.frames:
            if "search" in f.name.lower() or "search" in f.url.lower():
                search_frame = f
                break

        for frame in page.frames:
            p(f"\n  frame: name={frame.name!r} url={frame.url[:80]!r}")
            try:
                # 예약 관련 텍스트 검색
                elements = await frame.query_selector_all("a, button")
                texts = []
                for el in elements[:50]:
                    t = (await el.inner_text()).strip()
                    if t and len(t) < 20:
                        texts.append(t)
                if texts:
                    p(f"    버튼/링크 텍스트: {texts[:20]}")
            except Exception as e:
                p(f"    오류: {e}")

        p("\n[5] entryIframe 직접 접근 후 예약 탭 클릭 시도")
        detail_iframe = page.frame_locator("iframe#entryIframe")
        try:
            booking_tabs = detail_iframe.locator("a, button").filter(has_text="예약")
            cnt = await booking_tabs.count()
            p(f"  '예약' 텍스트 요소 개수: {cnt}")
            for i in range(min(cnt, 5)):
                el = booking_tabs.nth(i)
                t = await el.inner_text()
                p(f"    [{i}]: {t!r}")
        except Exception as e:
            p(f"  오류: {e}")

        p("\n[완료]")
        log.close()
        await ctx.close()

asyncio.run(main())
