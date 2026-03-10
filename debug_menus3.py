import asyncio
import re
import sys
from playwright.async_api import async_playwright

sys.stdout.reconfigure(encoding='utf-8')

PROFILE_DIR = r"c:\dev\naver-salon-agent\profile"
SUAHADA_URL = "https://pcmap.place.naver.com/hairshop/1279848027/booking"
DESIGNER = "지희"


async def main():
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR, headless=False, args=["--start-maximized"]
        )
        page = await ctx.new_page()
        await page.goto(SUAHADA_URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)

        section = page.locator("li, article").filter(has_text=DESIGNER)
        btn = section.locator("a:has-text('예약'), button:has-text('예약')").first
        await btn.click()
        await page.wait_for_timeout(3000)

        cal_count = await page.locator("[class*='calendar_date']").count()
        if cal_count == 0:
            extra = page.locator(
                "a:has-text('예약'), button:has-text('예약')"
            ).filter(has_text=re.compile(r'^예약$')).last
            await extra.click()
            await page.wait_for_timeout(3000)

        # 날짜 클릭
        await page.evaluate(r"""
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
        await page.wait_for_timeout(2000)

        # 시간 클릭
        await page.evaluate(r"""
            () => {
                const btns = [...document.querySelectorAll('button[class*="btn_time"]')];
                for (const btn of btns) {
                    if (btn.disabled) continue;
                    if ((btn.className || '').includes('unselectable')) continue;
                    btn.click();
                    return btn.textContent.trim();
                }
                return null;
            }
        """)
        await page.wait_for_load_state("networkidle", timeout=8000)
        await page.wait_for_timeout(2000)

        await page.screenshot(path="debug_menu3_before.png", full_page=True)
        print("[스크린샷] debug_menu3_before.png")

        # 탭/카테고리 구조 분석
        structure = await page.evaluate(r"""
            () => {
                const result = {};

                // 탭/카테고리 버튼 찾기
                const tabCandidates = [
                    ...document.querySelectorAll(
                        '[role="tab"], [class*="tab"], [class*="category"], [class*="menu_nav"], '
                        + '[class*="service_tab"], [class*="booking_nav"], nav button, .nav_item, '
                        + '[class*="nav"] button, [class*="category"] button, [class*="item_tab"]'
                    )
                ];
                result.tabs = tabCandidates
                    .filter(el => {
                        const style = window.getComputedStyle(el);
                        return style.display !== 'none' && style.visibility !== 'hidden';
                    })
                    .map(el => ({
                        tag: el.tagName,
                        role: el.getAttribute('role'),
                        cls: (el.className || '').substring(0, 100),
                        text: (el.textContent || '').trim().substring(0, 80),
                        outerHTML: el.outerHTML.substring(0, 300),
                    }))
                    .filter(el => el.text.length > 0)
                    .slice(0, 30);

                // btn_navigator 찾기
                result.navigators = [...document.querySelectorAll('.btn_navigator, [class*="navigator"]')]
                    .map(el => ({
                        text: (el.textContent || '').trim(),
                        cls: (el.className || '').substring(0, 80),
                        outerHTML: el.outerHTML.substring(0, 300),
                    }));

                // 전체 option/menu 구조 파악
                result.optionSections = [...document.querySelectorAll(
                    '[class*="option_list"], [class*="menu_list"], [class*="service_list"], '
                    + '[class*="booking_option"], [class*="item_list"]'
                )].map(el => ({
                    cls: (el.className || '').substring(0, 100),
                    childCount: el.children.length,
                    outerHTML: el.outerHTML.substring(0, 500),
                }));

                // 현재 보이는 모든 input (checkbox/radio)
                result.inputs = [...document.querySelectorAll('input[type="checkbox"], input[type="radio"]')]
                    .filter(el => {
                        const style = window.getComputedStyle(el.parentElement || el);
                        return style.display !== 'none';
                    })
                    .map(el => ({
                        type: el.type,
                        checked: el.checked,
                        name: el.name,
                        value: el.value,
                        parentText: (el.closest('li, label, div') || {}).textContent?.trim().substring(0, 100),
                    }));

                return result;
            }
        """)

        print("\n=== 탭/카테고리 요소 ===")
        for t in structure.get('tabs', []):
            print(f"  [{t['tag']}] role={t['role']} | {t['text'][:60]}")
            print(f"    class: {t['cls']}")
            print(f"    html: {t['outerHTML'][:200]}")

        print("\n=== navigator 버튼 ===")
        for n in structure.get('navigators', []):
            print(f"  text: {n['text']} | class: {n['cls']}")
            print(f"    html: {n['outerHTML'][:200]}")

        print("\n=== option/menu 섹션 ===")
        for s in structure.get('optionSections', []):
            print(f"  class: {s['cls']} | 자식: {s['childCount']}개")
            print(f"    html: {s['outerHTML'][:300]}")

        print("\n=== 체크박스/라디오 inputs ===")
        for inp in structure.get('inputs', []):
            print(f"  [{inp['type']}] checked={inp['checked']} name={inp['name']} value={inp['value']}")
            print(f"    부모텍스트: {inp['parentText']}")

        # 전체 텍스트
        body_text = await page.locator("body").inner_text()
        with open("debug_menu3_text.txt", "w", encoding="utf-8") as f:
            f.write(body_text)
        print("\n[텍스트] debug_menu3_text.txt 저장")

        input("계속하려면 Enter...")
        await ctx.close()


asyncio.run(main())
