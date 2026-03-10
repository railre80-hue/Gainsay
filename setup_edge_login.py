"""
최초 1회 실행 — 네이버 로그인 후 비밀번호 저장
이후 봇이 자동으로 이 프로필을 사용합니다.
"""
import asyncio
import sys
from playwright.async_api import async_playwright

sys.stdout.reconfigure(encoding='utf-8')

PROFILE_DIR = r"C:\dev\edge-auto-profile"
NAVER_LOGIN_URL = "https://nid.naver.com/nidlogin.login"


async def main():
    print("=" * 50)
    print("네이버 로그인 설정")
    print("=" * 50)
    print("1. Edge 브라우저가 열립니다.")
    print("2. 네이버 아이디/비밀번호를 입력하고 로그인해주세요.")
    print("3. '비밀번호 저장' 팝업이 뜨면 반드시 저장해주세요.")
    print("4. 로그인 완료 후 이 창으로 돌아와 Enter를 누르세요.")
    print("=" * 50)

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            channel="msedge",
            args=["--start-maximized"],
        )
        page = await ctx.new_page()
        await page.goto(NAVER_LOGIN_URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)

        print("\n브라우저에서 네이버 로그인을 완료해주세요...")
        input("로그인 완료 후 Enter를 누르세요: ")

        # 로그인 확인
        try:
            url = page.url
            body = await page.locator("body").inner_text()
            if "로그아웃" in body or "naver.com" in url and "nidlogin" not in url:
                print("\n✅ 로그인 성공! 이 프로필을 봇이 사용합니다.")
            else:
                print("\n⚠️ 로그인 상태를 확인해주세요.")
        except Exception:
            pass

        await ctx.close()

    print("\n설정 완료! 이제 main_bot.py를 실행해서 봇을 사용할 수 있습니다.")


asyncio.run(main())
