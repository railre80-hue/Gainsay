import asyncio
import sys
import re
from datetime import datetime
from playwright.async_api import async_playwright

sys.stdout.reconfigure(encoding='utf-8')

PROFILE_DIR = r"c:\dev\naver-salon-agent\profile"
SUAHADA_URL = "https://pcmap.place.naver.com/hairshop/1279848027/booking"
DESIGNER = "지희"


async def main():
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            args=["--start-maximized"],
        )
        page = await ctx.new_page()

        print("[1] 예약 페이지 이동...")
        await page.goto(SUAHADA_URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)

        print(f"[2] {DESIGNER} 섹션 예약 버튼 클릭...")
        section = page.locator("li, article").filter(has_text=DESIGNER)
        btn = section.locator("a:has-text('예약'), button:has-text('예약')").first
        await btn.wait_for(timeout=10000)
        await btn.click()
        await page.wait_for_timeout(3000)

        cal_count = await page.locator("[class*='calendar_date']").count()
        if cal_count == 0:
            print("[3] 달력 없음 → 예약 버튼 추가 클릭...")
            extra = page.locator(
                "a:has-text('예약'), button:has-text('예약')"
            ).filter(has_text=re.compile(r'^예약$')).last
            await extra.wait_for(timeout=5000)
            await extra.click()
            await page.wait_for_timeout(3000)

        # 첫 번째 예약 가능한 날짜 JS로 클릭
        clicked = await page.evaluate(r"""
            () => {
                const cells = [...document.querySelectorAll('[class*="calendar_date"]')];
                let maxSeen = 0;
                for (const cell of cells) {
                    const cls = cell.className || '';
                    if (cls.includes('unselectable') || cell.disabled) continue;
                    const text = (cell.textContent || '').trim();
                    if (!/^\d{1,2}$/.test(text)) continue;
                    const day = parseInt(text);
                    if (maxSeen > 20 && day < 8) break;
                    maxSeen = Math.max(maxSeen, day);
                    cell.click();
                    return day;
                }
                return null;
            }
        """)
        print(f"[4] 클릭한 날짜: {clicked}일")
        await page.wait_for_timeout(3000)
        await page.screenshot(path="debug_time_slots.png", full_page=True)
        print("[5] 스크린샷 저장: debug_time_slots.png")

        # 시간 슬롯 전체 HTML/CSS 캡처
        time_info = await page.evaluate(r"""
            () => {
                const all = [...document.querySelectorAll('*')];
                const result = [];
                const seen = new Set();
                for (const el of all) {
                    const text = (el.textContent || '').trim();
                    if (!text.match(/^\d{1,2}:\d{2}$/)) continue;
                    if (seen.has(text)) continue;
                    seen.add(text);
                    const style = window.getComputedStyle(el);
                    result.push({
                        time: text,
                        tag: el.tagName,
                        disabled: !!el.disabled,
                        ariaDisabled: el.getAttribute('aria-disabled'),
                        className: (el.className || '').substring(0, 120),
                        pointerEvents: style.pointerEvents,
                        cursor: style.cursor,
                        opacity: style.opacity,
                        color: style.color,
                        backgroundColor: style.backgroundColor,
                        outerHTML: el.outerHTML.substring(0, 200),
                    });
                }
                return result;
            }
        """)

        print(f"\n[6] 시간 슬롯 ({len(time_info)}개):")
        for t in time_info:
            print(f"\n  [{t['time']}] tag:{t['tag']} | disabled:{t['disabled']} | "
                  f"aria-disabled:{t['ariaDisabled']} | cursor:{t['cursor']} | "
                  f"opacity:{t['opacity']} | pointer-events:{t['pointerEvents']}")
            print(f"       class: {t['className']}")
            print(f"       html:  {t['outerHTML']}")

        await ctx.close()

asyncio.run(main())
