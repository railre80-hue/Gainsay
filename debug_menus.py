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

        print("[1] 예약 페이지 이동...")
        await page.goto(SUAHADA_URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)

        print(f"[2] {DESIGNER} 섹션 예약 버튼 클릭...")
        section = page.locator("li, article").filter(has_text=DESIGNER)
        btn = section.locator("a:has-text('예약'), button:has-text('예약')").first
        await btn.wait_for(timeout=10000)
        await btn.click()
        await page.wait_for_timeout(3000)

        # 달력이 없으면 추가 클릭
        cal_count = await page.locator("[class*='calendar_date']").count()
        if cal_count == 0:
            print("[3] 달력 없음 → 예약 버튼 추가 클릭...")
            extra = page.locator(
                "a:has-text('예약'), button:has-text('예약')"
            ).filter(has_text=re.compile(r'^예약$')).last
            await extra.wait_for(timeout=5000)
            await extra.click()
            await page.wait_for_timeout(3000)

        # 첫 번째 예약 가능한 날짜 클릭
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
        await page.wait_for_timeout(2000)

        # 첫 번째 활성 시간 클릭
        time_clicked = await page.evaluate(r"""
            () => {
                const btns = [...document.querySelectorAll('button[class*="btn_time"]')];
                for (const btn of btns) {
                    if (btn.disabled) continue;
                    const cls = btn.className || '';
                    if (cls.includes('unselectable')) continue;
                    const text = (btn.textContent || '').trim();
                    if (/\d{1,2}:\d{2}/.test(text)) {
                        btn.click();
                        return text;
                    }
                }
                return null;
            }
        """)
        print(f"[5] 클릭한 시간: {time_clicked}")
        await page.wait_for_load_state("networkidle", timeout=8000)
        await page.wait_for_timeout(2000)

        await page.screenshot(path="debug_menu_page.png", full_page=True)
        print("[6] 스크린샷: debug_menu_page.png")

        # 메뉴 페이지 전체 텍스트
        body_text = await page.locator("body").inner_text()
        with open("debug_menu_text.txt", "w", encoding="utf-8") as f:
            f.write(body_text)
        print("[7] 전체 텍스트 → debug_menu_text.txt")

        # 메뉴 관련 요소 상세 분석
        menu_info = await page.evaluate(r"""
            () => {
                const result = [];
                const tags = ['label', 'input', 'li', 'button', '[role="option"]', '[role="radio"]', '[role="listitem"]'];
                const seen = new Set();
                for (const tag of tags) {
                    const els = [...document.querySelectorAll(tag)];
                    for (const el of els) {
                        const text = (el.textContent || '').trim().substring(0, 80);
                        if (!text || text.length < 2) continue;
                        const key = tag + ':' + text;
                        if (seen.has(key)) continue;
                        seen.add(key);
                        const style = window.getComputedStyle(el);
                        result.push({
                            tag: el.tagName,
                            role: el.getAttribute('role'),
                            type: el.getAttribute('type'),
                            className: (el.className || '').substring(0, 100),
                            disabled: !!el.disabled,
                            ariaDisabled: el.getAttribute('aria-disabled'),
                            display: style.display,
                            visibility: style.visibility,
                            text: text,
                            outerHTML: el.outerHTML.substring(0, 250),
                        });
                        if (result.length >= 60) break;
                    }
                    if (result.length >= 60) break;
                }
                return result;
            }
        """)

        print(f"\n[8] 메뉴 후보 요소 ({len(menu_info)}개):")
        for item in menu_info:
            print(f"\n  [{item['tag']}] role:{item['role']} type:{item['type']} | disabled:{item['disabled']} | display:{item['display']}")
            print(f"       class: {item['className']}")
            print(f"       text:  {item['text']}")
            print(f"       html:  {item['outerHTML']}")

        await ctx.close()


asyncio.run(main())
