import asyncio
import re
import sys
from datetime import datetime
from playwright.async_api import async_playwright

sys.stdout.reconfigure(encoding='utf-8')

PROFILE_DIR = r"c:\dev\naver-salon-agent\profile"
SUAHADA_URL = "https://pcmap.place.naver.com/hairshop/1279848027/booking"
DESIGNER = "지희"


async def main():
    today = datetime.now()

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            args=["--start-maximized"],
        )
        page = await ctx.new_page()

        print(f"[1] 예약 페이지 이동 중...")
        await page.goto(SUAHADA_URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)

        # 페이지 전체 텍스트 확인
        body_text = await page.locator("body").inner_text()
        body_text = body_text.replace('\xa0', ' ')
        print(f"[2] 페이지 로딩 완료 (텍스트 길이: {len(body_text)})")

        # 디자이너 섹션의 예약 버튼 탐색
        print(f"[3] '{DESIGNER}' 섹션의 예약 버튼 탐색 중...")
        section = page.locator("li, article").filter(has_text=DESIGNER)
        btn = section.locator("a:has-text('예약'), button:has-text('예약')").first
        try:
            await btn.wait_for(timeout=10000)
            print(f"[4] 예약 버튼 찾음 → 클릭")
            await btn.click()
            await page.wait_for_timeout(3000)
        except Exception as e:
            print(f"[4] 예약 버튼 못 찾음: {e}")
            await page.screenshot(path="debug_jihee_nobtn.png")
            await ctx.close()
            return

        # 클릭 후 스크린샷
        await page.screenshot(path="debug_jihee_after_click.png")
        print("[5] 스크린샷 저장: debug_jihee_after_click.png")

        # 클릭 후 텍스트 파일로 저장
        body_text2 = await page.locator("body").inner_text()
        body_text2 = body_text2.replace('\xa0', ' ')
        with open("debug_jihee_text.txt", "w", encoding="utf-8") as f:
            f.write(body_text2)
        print("[6] 클릭 후 텍스트 -> debug_jihee_text.txt 저장")

        # 달력 셀 추출
        days = await page.evaluate(r"""
            () => {
                const cells = [...document.querySelectorAll('td, [role="gridcell"], button')];
                const result = [];
                for (const cell of cells) {
                    const text = (cell.textContent || '').trim();
                    if (!/^\d{1,2}$/.test(text)) continue;
                    const style = window.getComputedStyle(cell);
                    const disabled = cell.disabled
                        || cell.getAttribute('aria-disabled') === 'true'
                        || style.pointerEvents === 'none'
                        || style.cursor === 'not-allowed'
                        || parseFloat(style.opacity) < 0.6;
                    result.push({ day: parseInt(text), disabled });
                }
                return result;
            }
        """)
        print(f"[7] 달력 셀 전체: {days}")

        await ctx.close()

asyncio.run(main())
