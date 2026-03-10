"""드롭다운 두번째 옵션 클릭 테스트"""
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

        section = page.locator("li, article").filter(has_text="지희")
        btn = section.locator("a:has-text('예약'), button:has-text('예약')").first
        await btn.click()
        await page.wait_for_timeout(3000)
        cal = await page.locator("[class*='calendar_date']").count()
        if cal == 0:
            extra = page.locator("a:has-text('예약'), button:has-text('예약')").filter(has_text=re.compile(r'^예약$')).last
            await extra.click()
            await page.wait_for_timeout(3000)

        await page.evaluate(r"""() => {
            const cells=[...document.querySelectorAll('[class*="calendar_date"]')];
            let m=0;
            for(const c of cells){
                if((c.className||'').includes('unselectable')||c.disabled)continue;
                const t=(c.textContent||'').trim();
                if(!/^\d{1,2}$/.test(t))continue;
                const d=parseInt(t);
                if(m>20&&d<8)break;
                m=Math.max(m,d); c.click(); return d;
            }
        }""")
        await page.wait_for_timeout(2000)

        await page.evaluate(r"""() => {
            const b=[...document.querySelectorAll('button[class*="btn_time"]')];
            for(const btn of b){
                if(btn.disabled)continue;
                if((btn.className||'').includes('unselectable'))continue;
                btn.click(); return btn.textContent.trim();
            }
        }""")
        await page.wait_for_load_state("networkidle", timeout=8000)
        await page.wait_for_timeout(2000)

        cat_btns = await page.locator("button.category_item").all()
        if len(cat_btns) > 1:
            await cat_btns[1].click()
            await page.wait_for_timeout(800)
            items = await page.locator("li.option_item").all()
            if items:
                await items[0].click()
                await page.wait_for_timeout(500)

        next_btn = page.locator("[data-click-code='nextbuttonview.request'], button:has-text('다음단계')").first
        await next_btn.wait_for(timeout=8000)
        await next_btn.click()
        await page.wait_for_timeout(4000)

        if "nid.naver.com" in page.url:
            await page.locator("#id").fill(NAVER_ID)
            await page.locator("#pw").fill(NAVER_PW)
            await page.wait_for_timeout(500)
            await page.locator("[id='log.login']").click()
            await page.wait_for_load_state("networkidle", timeout=15000)
            await page.wait_for_timeout(3000)

        # 결제 수단 선택
        payment_label = page.locator("label.label").filter(has_text="현금, 카드로 사장님께 결제하기").first
        if await payment_label.count() > 0:
            await payment_label.click()
            await page.wait_for_timeout(800)
            print("결제 수단 선택 완료")

        submit_btn = page.locator("[data-click-code='submitbutton.submit']").first

        # 드롭다운 열기
        select_btn = page.locator("button.select_btn").first
        await select_btn.click()
        await page.wait_for_timeout(800)

        opt_btns = page.locator(".form_select button.select_item")
        print(f"옵션 개수: {await opt_btns.count()}")
        for i in range(await opt_btns.count()):
            opt = opt_btns.nth(i)
            print(f"  [{i}] text='{(await opt.inner_text()).strip()}' visible={await opt.is_visible()} enabled={await opt.is_enabled()}")

        # 두 번째 옵션 직접 클릭 시도 1: Playwright click
        print("\n--- 시도1: Playwright click on nth(1) ---")
        second = opt_btns.nth(1)
        try:
            await second.click(timeout=3000)
            print("클릭 성공")
        except Exception as e:
            print(f"클릭 실패: {e}")

        await page.wait_for_timeout(500)
        cls = await submit_btn.get_attribute("class") or ""
        print(f"버튼 상태: {cls}")

        if "disabled" in cls:
            # 시도 2: JS click
            print("\n--- 시도2: JS click ---")
            await select_btn.click()
            await page.wait_for_timeout(800)
            result = await page.evaluate("""() => {
                const btns = [...document.querySelectorAll('.form_select button.select_item')];
                console.log('btns:', btns.length);
                if (btns[1]) {
                    btns[1].click();
                    return 'clicked: ' + btns[1].textContent.trim();
                }
                return 'not found';
            }""")
            print(f"JS 결과: {result}")
            await page.wait_for_timeout(500)
            cls = await submit_btn.get_attribute("class") or ""
            print(f"버튼 상태: {cls}")

        if "disabled" in cls:
            # 시도 3: dispatchEvent
            print("\n--- 시도3: dispatchEvent ---")
            await select_btn.click()
            await page.wait_for_timeout(800)
            result = await page.evaluate("""() => {
                const btns = [...document.querySelectorAll('.form_select button.select_item')];
                if (btns[1]) {
                    btns[1].dispatchEvent(new MouseEvent('click', {bubbles: true}));
                    return 'dispatched: ' + btns[1].textContent.trim();
                }
                return 'not found';
            }""")
            print(f"dispatchEvent 결과: {result}")
            await page.wait_for_timeout(500)
            cls = await submit_btn.get_attribute("class") or ""
            print(f"버튼 상태: {cls}")

        await page.screenshot(path="debug_dropdown2.png", full_page=True)
        print("\n스크린샷: debug_dropdown2.png")

        input("Enter로 종료...")
        await ctx.close()

asyncio.run(main())
