"""
수아하다 Naver 예약 페이지 디버그 스크립트
- 각 단계마다 스크린샷 저장 + 프레임 목록 + 날짜 추출 결과 출력
"""
import asyncio
import json
from playwright.async_api import async_playwright

PROFILE_DIR = r"c:\dev\naver-salon-agent\profile"
DESIGNER = "혜리"
OUT_DIR = r"c:\dev\debug_screenshots"

import os
os.makedirs(OUT_DIR, exist_ok=True)

async def dump_frames(page, label):
    print(f"\n=== [{label}] 프레임 목록 ===")
    for i, f in enumerate(page.frames):
        print(f"  [{i}] name={f.name!r} url={f.url[:80]!r}")

async def screenshot(page, name):
    path = f"{OUT_DIR}\\{name}.png"
    await page.screenshot(path=path, full_page=False)
    print(f"  >> 스크린샷 저장: {path}")

async def main():
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            args=["--start-maximized"],
        )
        page = await ctx.new_page()

        print("[1] 네이버 지도 이동...")
        await page.goto("https://map.naver.com/v5/search/수아하다 옥길", wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)
        await screenshot(page, "1_search")
        await dump_frames(page, "검색 후")

        print("\n[2] 업체 클릭...")
        search_iframe = page.frame_locator("iframe#searchIframe")
        try:
            await search_iframe.locator(".place_bluelink").first.wait_for(timeout=10000)
            await search_iframe.locator(".place_bluelink").first.click()
            await page.wait_for_timeout(4000)
            await screenshot(page, "2_detail")
            await dump_frames(page, "업체 클릭 후")
        except Exception as e:
            print(f"  !! 업체 클릭 오류: {e}")

        print("\n[3] 예약 탭 클릭...")
        detail_iframe = page.frame_locator("iframe#entryIframe")
        try:
            booking_tab = detail_iframe.locator("a:has-text('예약'), button:has-text('예약')").first
            await booking_tab.wait_for(timeout=8000)
            await booking_tab.click()
            await page.wait_for_timeout(3000)
            await screenshot(page, "3_booking_tab")
            await dump_frames(page, "예약탭 클릭 후")
        except Exception as e:
            print(f"  !! 예약 탭 오류: {e}")

        print(f"\n[4] 디자이너 '{DESIGNER}' 클릭...")
        try:
            designer_btn = detail_iframe.locator(
                f"button:has-text('{DESIGNER}'), a:has-text('{DESIGNER}'), "
                f"li:has-text('{DESIGNER}'), span:has-text('{DESIGNER}')"
            ).first
            await designer_btn.wait_for(timeout=8000)
            await designer_btn.click()
            await page.wait_for_timeout(3000)
            await screenshot(page, "4_designer_clicked")
            await dump_frames(page, "디자이너 클릭 후")
        except Exception as e:
            print(f"  !! 디자이너 클릭 오류: {e}")

        print("\n[5] entryIframe frame 객체 탐색...")
        entry_frame = None

        # 방법 1: query_selector
        try:
            el = await page.query_selector("iframe#entryIframe")
            if el:
                f = await el.content_frame()
                if f:
                    print(f"  방법1 성공: url={f.url[:80]!r}")
                    entry_frame = f
        except Exception as e:
            print(f"  방법1 실패: {e}")

        # 방법 2: page.frame()
        if not entry_frame:
            f = page.frame(name="entryIframe")
            if f:
                print(f"  방법2 성공: url={f.url[:80]!r}")
                entry_frame = f
            else:
                print("  방법2 실패: frame not found")

        # 방법 3: URL로 탐색
        if not entry_frame:
            for f in page.frames:
                if "place.naver" in f.url or "pcmap" in f.url or "booking" in f.url:
                    print(f"  방법3 성공: url={f.url[:80]!r}")
                    entry_frame = f
                    break
            else:
                print("  방법3 실패")

        if not entry_frame:
            print("  !! entry frame을 찾지 못함")
            await ctx.close()
            return

        print("\n[6] 달력 날짜 추출 (JS)...")
        days = await entry_frame.evaluate(r"""
            () => {
                const cells = [...document.querySelectorAll('td, [role="gridcell"], button')];
                const result = [];
                for (const cell of cells) {
                    const text = (cell.textContent || '').trim();
                    if (!/^\d{1,2}$/.test(text)) continue;
                    result.push({
                        text,
                        disabled: cell.disabled || false,
                        ariaDisabled: cell.getAttribute('aria-disabled'),
                        pointerEvents: window.getComputedStyle(cell).pointerEvents,
                        cursor: window.getComputedStyle(cell).cursor,
                        opacity: window.getComputedStyle(cell).opacity,
                        className: cell.className,
                        tagName: cell.tagName,
                    });
                }
                return result;
            }
        """)
        print(f"  달력 셀 총 {len(days)}개 발견")
        for d in days[:30]:
            print(f"    {d}")

        print("\n[7] 페이지 내 텍스트 일부 덤프...")
        try:
            body_text = await entry_frame.locator("body").inner_text()
            # 처음 1000자만
            print(body_text[:1000])
        except Exception as e:
            print(f"  !! body text 오류: {e}")

        print("\n[완료] 브라우저는 수동으로 닫으세요.")
        await page.wait_for_timeout(60000)  # 60초 대기
        await ctx.close()

asyncio.run(main())
