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

        # 첫 번째 예약 가능한 날짜 클릭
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

        # 첫 번째 활성 시간 클릭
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

        # option_item 전체 HTML 출력
        items = await page.evaluate(r"""
            () => {
                const items = [...document.querySelectorAll('li.option_item, [class*="option_item"]')];
                return items.map(li => {
                    const input = li.querySelector('input[type="checkbox"], input[type="radio"]');
                    const children = [...li.querySelectorAll('*')].map(el => ({
                        tag: el.tagName,
                        cls: (el.className || '').substring(0, 80),
                        ownText: [...el.childNodes]
                            .filter(n => n.nodeType === 3)
                            .map(n => n.textContent.trim())
                            .filter(t => t.length > 0)
                            .join(' | '),
                    })).filter(el => el.ownText.length > 0);
                    return {
                        fullHTML: li.outerHTML.substring(0, 1000),
                        inputChecked: input ? input.checked : null,
                        childTexts: children,
                    };
                });
            }
        """)

        print(f"\noption_item 개수: {len(items)}")
        for i, item in enumerate(items):
            print(f"\n{'='*60}")
            print(f"[{i+1}] checked={item['inputChecked']}")
            print(f"[HTML]\n{item['fullHTML']}")
            print(f"[자식 텍스트 노드들]:")
            for child in item['childTexts']:
                print(f"  <{child['tag']} class='{child['cls']}'> → {child['ownText'][:100]}")

        await ctx.close()


asyncio.run(main())
