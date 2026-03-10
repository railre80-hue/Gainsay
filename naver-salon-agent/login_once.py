from playwright.sync_api import sync_playwright

PROFILE_DIR = "profile"

def main():
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            args=["--start-maximized"],
        )
        page = ctx.new_page()
        page.goto("https://www.naver.com", wait_until="domcontentloaded")

        print("\n브라우저가 열렸습니다.")
        print("1) 네이버 로그인(필요시 2단계/캡차 포함)까지 진행하세요.")
        print("2) 로그인 완료되면 이 창(터미널)로 돌아와 Enter를 누르세요.")
        print("   - 브라우저를 닫아도 되지만, 가능하면 닫지 말고 Enter로 종료가 가장 안정적입니다.")
        print("   - 혹시 브라우저가 먼저 닫혀도 에러 없이 종료되도록 처리해두었습니다.\n")

        try:
            input("로그인 완료 후 Enter: ")
        finally:
            # 이미 닫혔으면 예외가 날 수 있어서 안전하게 무시
            try:
                ctx.close()
            except Exception:
                pass
            print("프로필 저장(종료) 완료.")

if __name__ == "__main__":
    main()