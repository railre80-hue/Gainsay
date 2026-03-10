from playwright.sync_api import sync_playwright

PROFILE_DIR = "profile"

def main():
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(PROFILE_DIR, headless=False)
        page = ctx.new_page()
        page.goto("https://www.naver.com", wait_until="domcontentloaded")
        print("네이버 메인이 열렸습니다. 우측 상단에 '로그인'이 보이면 아직 미로그인입니다.")
        input("확인 후 Enter를 누르면 종료합니다: ")
        try:
            ctx.close()
        except Exception:
            pass

if __name__ == "__main__":
    main()