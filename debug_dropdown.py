"""결제 페이지 드롭다운 구조 확인"""
import asyncio, re, sys
from playwright.async_api import async_playwright
from config import NAVER_ID, NAVER_PW

sys.stdout.reconfigure(encoding='utf-8')

PROFILE_DIR = r"C:\dev\edge-auto-profile"
SUAHADA_URL = "https://pcmap.place.naver.com/hairshop/1279848027/booking"

async def main():
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR, headless=False, channel="msedge",
            ignore_default_args=["--password-store=basic", "--use-mock-keychain"],
            args=["--start-maximized"],
        )
        page = await ctx.new_page()
        await page.goto(SUAHADA_URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)

        # 디자이너(지희) 클릭
        section = page.locator("li, article").filter(has_text="지희")
        btn = section.locator("a:has-text('예약'), button:has-text('예약')").first
        await btn.click()
        await page.wait_for_timeout(3000)
        cal = await page.locator("[class*='calendar_date']").count()
        if cal == 0:
            extra = page.locator("a:has-text('예약'), button:has-text('예약')").filter(has_text=re.compile(r'^예약$')).last
            await extra.click()
            await page.wait_for_timeout(3000)

        # 날짜 클릭
        await page.evaluate(r"""() => {
            const cells=[...document.querySelectorAll('[class*="calendar_date"]')];
            let m=0;
            for(const c of cells){
                const cls=c.className||'';
                if(cls.includes('unselectable')||c.disabled)continue;
                const t=(c.textContent||'').trim();
                if(!/^\d{1,2}$/.test(t))continue;
                const d=parseInt(t);
                if(m>20&&d<8)break;
                m=Math.max(m,d);
                c.click();
                return d;
            }
        }""")
        await page.wait_for_timeout(2000)

        # 시간 클릭
        await page.evaluate(r"""() => {
            const b=[...document.querySelectorAll('button[class*="btn_time"]')];
            for(const btn of b){
                if(btn.disabled)continue;
                if((btn.className||'').includes('unselectable'))continue;
                btn.click();
                return btn.textContent.trim();
            }
        }""")
        await page.wait_for_load_state("networkidle", timeout=8000)
        await page.wait_for_timeout(2000)

        # 첫 번째 메뉴 선택
        cat_btns = await page.locator("button.category_item").all()
        if len(cat_btns) > 1:
            await cat_btns[1].click()
            await page.wait_for_timeout(800)
            items = await page.locator("li.option_item").all()
            if items:
                await items[0].click()
                await page.wait_for_timeout(500)

        # 다음단계
        next_btn = page.locator("[data-click-code='nextbuttonview.request'], button:has-text('다음단계')").first
        await next_btn.wait_for(timeout=8000)
        await next_btn.click()
        await page.wait_for_timeout(4000)

        # 로그인 처리
        if "nid.naver.com" in page.url:
            await page.locator("#id").fill(NAVER_ID)
            await page.locator("#pw").fill(NAVER_PW)
            await page.wait_for_timeout(500)
            await page.locator("[id='log.login']").click()
            await page.wait_for_load_state("networkidle", timeout=15000)
            await page.wait_for_timeout(3000)

        print(f"현재 URL: {page.url}")

        # 결제 수단 선택
        payment_label = page.locator("label.label").filter(has_text="현금, 카드로 사장님께 결제하기").first
        if await payment_label.count() > 0:
            await payment_label.click()
            await page.wait_for_timeout(800)
            print("결제 수단 선택 완료")

        # 드롭다운 열기
        select_btn = page.locator("button.select_btn").first
        print(f"select_btn 개수: {await select_btn.count()}")
        await select_btn.click()
        await page.wait_for_timeout(1000)

        # 스크린샷
        await page.screenshot(path="debug_dropdown.png", full_page=True)
        print("스크린샷: debug_dropdown.png")

        # 1) form_select 내부 li
        result1 = await page.evaluate("""() => {
            const btn = document.querySelector('button.select_btn');
            if (!btn) return {error: 'select_btn not found'};
            const container = btn.closest('.form_select') || btn.parentElement;
            const all_li = [...container.querySelectorAll('li')].map(el => ({
                cls: el.className,
                text: el.textContent.trim().substring(0,100),
                visible: el.getBoundingClientRect().height > 0
            }));
            return {
                container_cls: container.className,
                container_html: container.outerHTML.substring(0, 600),
                li_count: all_li.length,
                li_items: all_li
            };
        }""")
        print("\n=== form_select 컨테이너 ===")
        print(f"container class: {result1.get('container_cls')}")
        print(f"li 개수: {result1.get('li_count')}")
        for item in result1.get('li_items', []):
            print(f"  visible={item['visible']} cls={item['cls'][:50]} | {item['text'][:80]}")
        print(f"\nHTML:\n{result1.get('container_html')}")

        # 2) 전체 페이지에서 visible li
        result2 = await page.evaluate("""() => {
            return [...document.querySelectorAll('li')]
                .filter(el => {
                    const r = el.getBoundingClientRect();
                    return r.height > 0 && r.width > 0;
                })
                .map(el => ({
                    cls: el.className,
                    text: el.textContent.trim().substring(0,80)
                }));
        }""")
        print(f"\n=== 전체 visible li ({len(result2)}개) ===")
        for item in result2:
            print(f"  cls={item['cls'][:50]} | {item['text'][:60]}")

        await ctx.close()

asyncio.run(main())
