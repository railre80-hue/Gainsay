import re
import json
from datetime import datetime, timedelta
from config import NAVER_ID, NAVER_PW
from telegram import Update
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ConversationHandler, filters, ContextTypes,
)
from playwright.async_api import async_playwright

BOT_TOKEN = "8531379737:AAEw3odz3pxQDpI2R8IGMsUIdZEkBqu7KpY"
PROFILE_DIR = r"C:\dev\edge-auto-profile"
SUAHADA_URL = "https://pcmap.place.naver.com/hairshop/1279848027/booking"

# 수아하다 디자이너 목록
DESIGNERS = [
    ("혜리", "수석 디자이너"),
    ("주형", "수석 디자이너"),
    ("유진", "수석 디자이너"),
    ("규리", "실장"),
    ("지희", "원장"),
]

# ConversationHandler 상태
SELECT_DESIGNER, SELECT_DATE, SELECT_TIME, SELECT_MENU, BOOK_CONFIRM = range(5)

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]

# ─────────────────────────────────────────────
# 날짜/시간 파싱
# ─────────────────────────────────────────────

def parse_date(text):
    today = datetime.now()
    if "내일" in text:
        return today + timedelta(days=1)
    m_md = re.search(r'(\d{1,2})월\s*(\d{1,2})일', text)
    if m_md:
        month, day = int(m_md.group(1)), int(m_md.group(2))
        year = today.year
        if (month, day) < (today.month, today.day):
            year += 1
        try:
            return datetime(year, month, day)
        except ValueError:
            return None
    m_d = re.search(r'(\d{1,2})일', text)
    if m_d:
        day = int(m_d.group(1))
        if day < today.day:
            if today.month == 12:
                return datetime(today.year + 1, 1, day)
            else:
                return datetime(today.year, today.month + 1, day)
        else:
            return datetime(today.year, today.month, day)
    return None


def parse_time(text):
    m = re.search(r'\b(\d{1,2}):(\d{2})\b', text)
    if m:
        return f"{m.group(1)}:{m.group(2)}"
    m = re.search(r'오후\s*(\d{1,2})시', text)
    if m:
        h = int(m.group(1))
        return f"{h + 12 if h < 12 else h}:00"
    m = re.search(r'오전\s*(\d{1,2})시', text)
    if m:
        return f"{int(m.group(1))}:00"
    m = re.search(r'(\d{1,2})시', text)
    if m:
        return f"{int(m.group(1))}:00"
    return None


def format_date_label(dt):
    return f"{dt.month}월 {dt.day}일({WEEKDAYS[dt.weekday()]})"


# ─────────────────────────────────────────────
# 공통 Naver 예약 페이지 탐색 (로그인 프로필)
# ─────────────────────────────────────────────

async def _navigate_to_designer(page, designer_name):
    """수아하다 예약 페이지 직접 이동 후 디자이너 섹션의 예약 버튼 클릭"""
    await page.goto(SUAHADA_URL, wait_until="domcontentloaded")
    await page.wait_for_timeout(4000)

    # 디자이너 이름을 포함하는 섹션 내의 '예약' 버튼 클릭
    section = page.locator("li, article").filter(has_text=designer_name)
    booking_btn = section.locator("a:has-text('예약'), button:has-text('예약')").first
    await booking_btn.wait_for(timeout=10000)
    await booking_btn.click()
    await page.wait_for_timeout(3000)

    # 달력이 보이지 않으면 프로필 페이지 경유 → 예약 버튼 한 번 더 클릭
    calendar_count = await page.locator("td, [role='gridcell']").count()
    if calendar_count == 0:
        try:
            extra_btn = page.locator(
                "a:has-text('예약'), button:has-text('예약')"
            ).filter(has_text=re.compile(r'^예약$')).last
            await extra_btn.wait_for(timeout=5000)
            await extra_btn.click()
            await page.wait_for_timeout(3000)
        except Exception:
            pass


async def _extract_enabled_times(page):
    """페이지에서 활성화된 시간 슬롯만 JS로 추출
    - Naver 예약: btn_time 클래스 버튼 기준, unselectable/disabled 제외
    """
    try:
        times = await page.evaluate(r"""
            () => {
                // btn_time 클래스를 가진 실제 시간 버튼만 타겟
                const btns = [...document.querySelectorAll('button[class*="btn_time"]')];
                const times = [];
                const seen = new Set();
                for (const btn of btns) {
                    if (btn.disabled) continue;
                    const cls = btn.className || '';
                    if (cls.includes('unselectable')) continue;
                    const text = (btn.textContent || '').trim();
                    const m = text.match(/\b(\d{1,2}:\d{2})\b/);
                    if (m && !seen.has(m[1])) {
                        seen.add(m[1]);
                        times.push(m[1]);
                    }
                }
                // btn_time 클래스가 없는 경우 폴백
                if (times.length === 0) {
                    const els = [...document.querySelectorAll('button, li, [role="option"]')];
                    for (const el of els) {
                        if (el.disabled) continue;
                        const cls = (el.className || '');
                        if (cls.includes('unselectable') || cls.includes('disabled')) continue;
                        const style = window.getComputedStyle(el);
                        if (style.pointerEvents === 'none' || style.cursor === 'not-allowed') continue;
                        if (parseFloat(style.opacity) < 0.6) continue;
                        const text = (el.textContent || '').trim();
                        if (!text || text.length > 15) continue;
                        const m = text.match(/\b(\d{1,2}:\d{2})\b/);
                        if (m && !seen.has(m[1])) {
                            seen.add(m[1]);
                            times.push(m[1]);
                        }
                    }
                }
                return times;
            }
        """)
        return times or []
    except Exception:
        return []


async def _extract_enabled_dates(page, current_month, current_year, today):
    """달력에서 활성화된 날짜만 JS로 추출
    - Naver 예약 달력: calendar_date 클래스 버튼 기준, unselectable 제외
    - 달력 마지막 줄에 표시되는 다음 달 날짜(overflow) 자동 제외
    """
    try:
        days = await page.evaluate(r"""
            () => {
                const cells = [...document.querySelectorAll('[class*="calendar_date"]')];
                const result = [];
                let maxDaySeen = 0;
                for (const cell of cells) {
                    const cls = cell.className || '';
                    if (cls.includes('unselectable')) continue;
                    if (cell.disabled) continue;
                    const text = (cell.textContent || '').trim();
                    if (!/^\d{1,2}$/.test(text)) continue;
                    const day = parseInt(text);
                    // 20 이상을 봤다가 8 미만이 나오면 다음 달 overflow → 중단
                    if (maxDaySeen > 20 && day < 8) break;
                    maxDaySeen = Math.max(maxDaySeen, day);
                    result.push(day);
                }
                return [...new Set(result)].sort((a, b) => a - b);
            }
        """)
        # 오늘 이전 날짜 제외
        available = []
        for day in (days or []):
            try:
                dt = datetime(current_year, current_month, day)
                if dt.date() >= today.date():
                    available.append(dt)
            except ValueError:
                continue
        return available
    except Exception:
        return []


# ─────────────────────────────────────────────
# 디자이너별 예약 가능 날짜 조회
# ─────────────────────────────────────────────

async def fetch_available_dates(designer_name):
    """디자이너의 예약 가능 날짜 목록 반환 (최대 2주치)"""
    today = datetime.now()
    available_dates = []

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            channel="msedge",
            ignore_default_args=["--password-store=basic", "--use-mock-keychain"],
            args=["--start-maximized"],
        )
        page = await ctx.new_page()

        try:
            await _navigate_to_designer(page, designer_name)

            # 현재 달 + 다음 달 체크
            for month_offset in range(2):
                check_month = today.month + month_offset
                check_year = today.year
                if check_month > 12:
                    check_month -= 12
                    check_year += 1

                if month_offset > 0:
                    # 다음 달로 이동
                    try:
                        next_btn = page.locator(
                            "button[aria-label*='다음'], button:has-text('다음 달'), "
                            "button:has-text('>'), [class*='next']"
                        ).first
                        await next_btn.wait_for(timeout=5000)
                        await next_btn.click()
                        await page.wait_for_timeout(2000)
                    except Exception:
                        break

                dates = await _extract_enabled_dates(page, check_month, check_year, today)
                print(f"[dates] month={check_month} extracted={dates}")
                available_dates.extend(dates)

        except Exception as e:
            print(f"fetch_available_dates error: {e}")
        finally:
            await ctx.close()

    # 최대 31일(한 달) 이내
    cutoff = today + timedelta(days=31)
    available_dates = [d for d in available_dates if d.date() <= cutoff.date()]
    return sorted(set(available_dates), key=lambda d: d.date())[:31]


# ─────────────────────────────────────────────
# 디자이너 + 날짜에 대한 예약 가능 시간 조회
# ─────────────────────────────────────────────

async def fetch_available_times(designer_name, target_date):
    """디자이너 + 날짜 선택 후 가능한 시간 반환"""
    today = datetime.now()
    valid_times = []

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            channel="msedge",
            ignore_default_args=["--password-store=basic", "--use-mock-keychain"],
            args=["--start-maximized"],
        )
        page = await ctx.new_page()

        try:
            await _navigate_to_designer(page, designer_name)

            # 달력 이동
            months_diff = (
                (target_date.year - today.year) * 12
                + (target_date.month - today.month)
            )
            for _ in range(months_diff):
                next_btn = page.locator(
                    "button[aria-label*='다음'], button:has-text('다음 달'), "
                    "button:has-text('>'), [class*='next']"
                ).first
                await next_btn.wait_for(timeout=5000)
                await next_btn.click()
                await page.wait_for_timeout(2000)

            # 날짜 클릭
            day_btn = page.locator("[class*='calendar_date']").filter(
                has_text=re.compile(rf'^\s*{target_date.day}\s*$')
            ).first
            await day_btn.wait_for(timeout=8000)
            await day_btn.click()
            await page.wait_for_load_state("networkidle", timeout=8000)
            await page.wait_for_timeout(2000)

            # 시간 추출
            valid_times = await _extract_enabled_times(page)
            print(f"[times] extracted={valid_times}")

        except Exception as e:
            print(f"fetch_available_times error: {e}")
        finally:
            await ctx.close()

    return valid_times


# ─────────────────────────────────────────────
# 디자이너 + 날짜 + 시간에 대한 시술 메뉴 조회
# ─────────────────────────────────────────────

async def fetch_available_menus(designer_name, target_date, time_str):
    """디자이너 + 날짜 + 시간 선택 후 시술 메뉴 목록 반환"""
    today = datetime.now()
    menus = []

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            channel="msedge",
            ignore_default_args=["--password-store=basic", "--use-mock-keychain"],
            args=["--start-maximized"],
        )
        page = await ctx.new_page()

        try:
            await _navigate_to_designer(page, designer_name)

            # 달력 이동
            months_diff = (
                (target_date.year - today.year) * 12
                + (target_date.month - today.month)
            )
            for _ in range(months_diff):
                next_btn = page.locator(
                    "button[aria-label*='다음'], button:has-text('다음 달'), "
                    "button:has-text('>'), [class*='next']"
                ).first
                await next_btn.wait_for(timeout=5000)
                await next_btn.click()
                await page.wait_for_timeout(2000)

            # 날짜 클릭
            day_btn = page.locator("[class*='calendar_date']").filter(
                has_text=re.compile(rf'^\s*{target_date.day}\s*$')
            ).first
            await day_btn.wait_for(timeout=8000)
            await day_btn.click()
            await page.wait_for_load_state("networkidle", timeout=8000)
            await page.wait_for_timeout(2000)

            # 시간 클릭 (btn_time 클래스 버튼만 대상)
            time_btn = page.locator(
                f"button[class*='btn_time']:has-text('{time_str}')"
            ).first
            await time_btn.wait_for(timeout=8000)
            await time_btn.click()
            await page.wait_for_load_state("networkidle", timeout=8000)
            await page.wait_for_timeout(2000)

            # 카테고리 탭별 메뉴 추출
            menus = []
            cat_btns = await page.locator("button.category_item").all()
            if cat_btns:
                for cat_btn in cat_btns:
                    cat_name = (await cat_btn.inner_text()).strip()
                    await cat_btn.click()
                    await page.wait_for_timeout(800)
                    cat_menus = await page.evaluate(r"""
                        () => {
                            const items = [...document.querySelectorAll('li.option_item, li[class*="option_item"]')];
                            const result = [];
                            for (const li of items) {
                                const input = li.querySelector('input[type="checkbox"], input[type="radio"]');
                                if (input && input.checked) continue;
                                const checkIcon = li.querySelector('.checkbox_icon');
                                if (checkIcon && !checkIcon.classList.contains('type_square')) continue;
                                const titleEl = li.querySelector('.title, [class*="title"]');
                                if (!titleEl) continue;
                                const title = (titleEl.textContent || '').trim();
                                const priceEl = li.querySelector('.price');
                                const price = priceEl
                                    ? (priceEl.textContent || '').replace(/\s+/g, ' ').trim()
                                    : '';
                                if (title) result.push({ title, price });
                            }
                            return result;
                        }
                    """)
                    for m in cat_menus:
                        menus.append({"category": cat_name, "title": m["title"], "price": m["price"]})
            else:
                # 카테고리 탭이 없는 경우 폴백
                raw = await page.evaluate(r"""
                    () => {
                        const items = [...document.querySelectorAll('li.option_item, li[class*="option_item"]')];
                        const result = [];
                        for (const li of items) {
                            const input = li.querySelector('input[type="checkbox"], input[type="radio"]');
                            if (input && input.checked) continue;
                            const checkIcon = li.querySelector('.checkbox_icon');
                            if (checkIcon && !checkIcon.classList.contains('type_square')) continue;
                            const titleEl = li.querySelector('.title, [class*="title"]');
                            if (!titleEl) continue;
                            const title = (titleEl.textContent || '').trim();
                            if (title) result.push({ title, price: '' });
                        }
                        return result;
                    }
                """)
                menus = [{"category": "메뉴", "title": m["title"], "price": m["price"]} for m in raw]
            print(f"[menus] extracted={len(menus)}개")

        except Exception as e:
            print(f"fetch_available_menus error: {e}")
        finally:
            await ctx.close()

    return menus or []


# ─────────────────────────────────────────────
# 실제 예약 실행
# ─────────────────────────────────────────────

async def make_reservation(designer_name, target_date, time_str, menu_names=None):
    """디자이너 선택 → 날짜 → 시간 → 예약 완료"""
    today = datetime.now()

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            channel="msedge",
            ignore_default_args=["--password-store=basic", "--use-mock-keychain"],
            args=["--start-maximized"],
        )
        page = await ctx.new_page()

        try:
            await _navigate_to_designer(page, designer_name)

            # 달력 이동
            months_diff = (
                (target_date.year - today.year) * 12
                + (target_date.month - today.month)
            )
            for _ in range(months_diff):
                next_btn = page.locator(
                    "button[aria-label*='다음'], button:has-text('다음 달'), "
                    "button:has-text('>'), [class*='next']"
                ).first
                await next_btn.wait_for(timeout=5000)
                await next_btn.click()
                await page.wait_for_timeout(2000)

            # 날짜 클릭
            day_btn = page.locator("[class*='calendar_date']").filter(
                has_text=re.compile(rf'^\s*{target_date.day}\s*$')
            ).first
            await day_btn.wait_for(timeout=8000)
            await day_btn.click()
            await page.wait_for_load_state("networkidle", timeout=8000)
            await page.wait_for_timeout(2000)

            # 시간 클릭 (btn_time 클래스 버튼만 대상)
            time_btn = page.locator(
                f"button[class*='btn_time']:has-text('{time_str}')"
            ).first
            await time_btn.wait_for(timeout=8000)
            await time_btn.click()
            await page.wait_for_load_state("networkidle", timeout=8000)
            await page.wait_for_timeout(2000)

            # 시술 메뉴 선택 (카테고리 탭 클릭 → 메뉴 항목 클릭, 다중 선택 지원)
            if menu_names:
                items = menu_names if isinstance(menu_names, list) else [menu_names]
                for item in items:
                    try:
                        # dict 형식: {"category": ..., "title": ...}
                        if isinstance(item, dict):
                            cat_name = item.get("category", "")
                            title = item.get("title", "")
                        else:
                            cat_name = ""
                            title = str(item)

                        # 카테고리 탭 클릭
                        if cat_name:
                            cat_btn = page.locator("button.category_item").filter(
                                has_text=re.compile(rf'^{re.escape(cat_name)}$')
                            ).first
                            try:
                                await cat_btn.wait_for(timeout=3000)
                                await cat_btn.click()
                                await page.wait_for_timeout(800)
                            except Exception:
                                pass

                        # 메뉴 항목 클릭
                        menu_item = page.locator(
                            "li.option_item, li[class*='option_item']"
                        ).filter(has_text=title).first
                        await menu_item.wait_for(timeout=5000)
                        await menu_item.click()
                        await page.wait_for_timeout(500)
                    except Exception as e:
                        print(f"menu click error for '{item}': {e}")

            # "다음단계" 버튼 클릭 (data-click-code="nextbuttonview.request")
            next_btn = page.locator(
                "[data-click-code='nextbuttonview.request'], "
                "button.NextButton__btn_next__kfLFW, "
                "button:has-text('다음단계')"
            ).first
            await next_btn.wait_for(timeout=8000)
            await next_btn.click()
            await page.wait_for_timeout(3000)

            # 로그인 페이지 감지 → 로그인 버튼 자동 클릭 → 예약 완료 대기
            result = "⚠️ 5분이 지났습니다. 브라우저에서 예약 결과를 직접 확인해주세요."
            login_clicked = False
            payment_done = False

            for _ in range(60):  # 5초 × 60 = 5분
                await page.wait_for_timeout(5000)
                try:
                    url = page.url
                    body = await page.locator("body").inner_text()

                    # 네이버 로그인 페이지 감지
                    if not login_clicked and "nid.naver.com" in url:
                        print(f"[login] 로그인 페이지 감지: {url}")
                        await page.wait_for_timeout(1500)
                        try:
                            # 아이디/비번 직접 입력
                            id_input = page.locator("#id, input[name='id'], input[placeholder*='아이디']").first
                            pw_input = page.locator("#pw, input[name='pw'], input[type='password']").first
                            await id_input.wait_for(timeout=5000)
                            await id_input.fill(NAVER_ID)
                            await pw_input.fill(NAVER_PW)
                            await page.wait_for_timeout(500)
                            # 로그인 버튼 클릭 (id="log.login")
                            login_btn = page.locator(
                                "[id='log.login'], "
                                "button.btn_login.next_step, "
                                "button:has-text('로그인'):not(:has-text('패스키'))"
                            ).first
                            await login_btn.wait_for(timeout=5000)
                            await login_btn.scroll_into_view_if_needed()
                            await login_btn.click()
                            print("[login] 로그인 완료")
                            login_clicked = True
                        except Exception as e:
                            print(f"[login] 로그인 실패: {e}")
                        continue

                    # 결제 방법 선택 페이지 (m.booking.naver.com)
                    if "m.booking.naver.com" in url and not payment_done:
                        try:
                            # 결제 수단 선택: "현금, 카드로 사장님께 결제하기"
                            payment_label = page.locator("label.label").filter(
                                has_text="현금, 카드로 사장님께 결제하기"
                            ).first
                            if await payment_label.count() > 0:
                                await payment_label.click()
                                await page.wait_for_timeout(800)
                                print("[payment] 결제 수단 선택 완료")

                            # 추가정보 드롭다운 열기 → 옵션 순서대로 시도, 버튼 활성화되면 클릭
                            submit_btn = page.locator(
                                "[data-click-code='submitbutton.submit'], "
                                "button.btn_request:has-text('동의하고 예약하기')"
                            ).first
                            select_btn = page.locator("button.select_btn").first
                            if await select_btn.count() > 0:
                                await select_btn.click()
                                await page.wait_for_timeout(800)

                                # 두 번째 옵션(양해해 주셔서 감사합니다:)) 직접 클릭
                                opt_btns = page.locator(".form_select button.select_item")
                                second_opt = opt_btns.nth(1)
                                opt_text = (await second_opt.inner_text()).strip()
                                await second_opt.click()
                                await page.wait_for_timeout(700)
                                print(f"[payment] 드롭다운 선택: '{opt_text}'")

                            await submit_btn.scroll_into_view_if_needed()
                            await submit_btn.click()
                            print("[payment] 동의하고 예약하기 클릭")
                            payment_done = True
                            # 제출 후 바로 성공 페이지 대기
                            await page.wait_for_timeout(4000)
                            after_url = page.url
                            after_body = await page.locator("body").inner_text()
                            print(f"[payment] 제출 후 URL: {after_url}")
                            success_kw = ["예약 완료", "예약이 완료", "예약확정", "예약되었",
                                          "예약이 접수", "예약번호", "신청이 완료", "접수되었"]
                            if any(kw in after_body for kw in success_kw) or \
                               any(k in after_url for k in ["complete", "done", "result", "confirm"]):
                                result = "✅ 예약이 완료되었습니다!"
                                print("[payment] 예약 완료 감지!")
                                break
                        except Exception as e:
                            print(f"[payment] 오류: {e}")
                            payment_done = True  # 반복 방지
                        continue

                    # 예약 완료 감지
                    success_kw = ["예약 완료", "예약이 완료", "예약확정", "예약되었",
                                  "예약이 접수", "예약번호", "신청이 완료", "접수되었"]
                    if any(kw in body for kw in success_kw) or \
                       any(k in url for k in ["complete", "done", "result", "confirm"]):
                        result = "✅ 예약이 완료되었습니다!"
                        break

                    if "예약 실패" in body or "오류가 발생" in body:
                        result = "❌ 예약에 실패했습니다. 네이버에서 직접 확인해주세요."
                        break

                except Exception as e:
                    print(f"[wait loop] 오류: {e}")
                    break

        except Exception as e:
            result = f"❌ 예약 중 오류가 발생했습니다:\n{str(e)[:300]}"
        finally:
            await ctx.close()

    return result


# ─────────────────────────────────────────────
# ConversationHandler: 예약 흐름
# ─────────────────────────────────────────────

def _designer_list_msg():
    lines = ["💇 디자이너를 선택해주세요:\n"]
    for i, (name, role) in enumerate(DESIGNERS, 1):
        lines.append(f"{i}. {name} {role}")
    return "\n".join(lines)


def _match_designer(text):
    """텍스트에서 디자이너 이름 매칭 → (name, role) 또는 None"""
    # 번호 선택
    m = re.search(r'^(\d+)', text.strip())
    if m:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(DESIGNERS):
            return DESIGNERS[idx]
    # 이름 직접 매칭
    for name, role in DESIGNERS:
        if name in text:
            return name, role
    return None


async def start_booking(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(_designer_list_msg())
    return SELECT_DESIGNER


async def booking_select_designer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    match = _match_designer(text)
    if match is None:
        await update.message.reply_text(
            "디자이너를 인식하지 못했습니다.\n번호나 이름으로 입력해주세요.\n\n"
            + _designer_list_msg()
        )
        return SELECT_DESIGNER

    name, role = match
    context.user_data["designer_name"] = name
    context.user_data["designer_role"] = role

    await update.message.reply_text(
        f"🔍 {name} {role}의 예약 가능 날짜를 확인 중입니다... 잠시만 기다려 주세요!"
    )

    try:
        dates = await fetch_available_dates(name)
    except Exception as e:
        await update.message.reply_text(f"❌ 날짜 조회 중 오류가 발생했습니다:\n{str(e)[:200]}")
        return ConversationHandler.END

    if not dates:
        await update.message.reply_text(
            f"❌ {name} {role}의 예약 가능한 날짜가 없습니다."
        )
        return ConversationHandler.END

    context.user_data["available_dates"] = [(d.year, d.month, d.day) for d in dates]

    lines = [f"📅 {name} {role} 예약 가능한 날짜:\n"]
    for i, dt in enumerate(dates, 1):
        lines.append(f"{i}. {format_date_label(dt)}")
    lines.append("\n날짜를 선택해주세요.\n예: '1' 또는 '3월 5일'")
    await update.message.reply_text("\n".join(lines))
    return SELECT_DATE


async def booking_select_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    available_dates = [
        datetime(y, m, d)
        for y, m, d in context.user_data.get("available_dates", [])
    ]

    target_date = None

    # 번호 선택
    m_num = re.match(r'^(\d+)$', text)
    if m_num:
        idx = int(m_num.group(1)) - 1
        if 0 <= idx < len(available_dates):
            target_date = available_dates[idx]

    # 날짜 직접 입력
    if target_date is None:
        target_date = parse_date(text)

    if target_date is None or not any(
        d.date() == target_date.date() for d in available_dates
    ):
        lines = ["해당 날짜는 예약이 불가능합니다. 아래 날짜 중 선택해주세요:\n"]
        for i, dt in enumerate(available_dates, 1):
            lines.append(f"{i}. {format_date_label(dt)}")
        await update.message.reply_text("\n".join(lines))
        return SELECT_DATE

    context.user_data["target_date"] = (target_date.year, target_date.month, target_date.day)
    designer_name = context.user_data["designer_name"]
    designer_role = context.user_data["designer_role"]
    date_label = format_date_label(target_date)

    await update.message.reply_text(
        f"🔍 {designer_name} {designer_role} {date_label} 예약 가능 시간을 확인 중입니다..."
    )

    try:
        times = await fetch_available_times(designer_name, target_date)
    except Exception as e:
        await update.message.reply_text(f"❌ 시간 조회 중 오류가 발생했습니다:\n{str(e)[:200]}")
        return ConversationHandler.END

    if not times:
        await update.message.reply_text(
            f"❌ {date_label}에 {designer_name} {designer_role}의 예약 가능한 시간이 없습니다.\n"
            "다른 날짜를 선택해주세요."
        )
        return SELECT_DATE

    context.user_data["available_times"] = times

    lines = [f"⏰ {date_label} 예약 가능 시간:\n"]
    for i, t in enumerate(times, 1):
        lines.append(f"{i}. {t}")
    lines.append("\n시간을 선택해주세요.\n예: '1' 또는 '14시' 또는 '2:00'")
    await update.message.reply_text("\n".join(lines))
    return SELECT_TIME


async def booking_select_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    available_times = context.user_data.get("available_times", [])

    selected_time = None

    # 번호 선택
    m_num = re.match(r'^(\d+)$', text)
    if m_num:
        idx = int(m_num.group(1)) - 1
        if 0 <= idx < len(available_times):
            selected_time = available_times[idx]

    # 직접 시간 입력
    if selected_time is None:
        parsed = parse_time(text)
        if parsed and parsed in available_times:
            selected_time = parsed

    if selected_time is None:
        lines = ["시간을 인식하지 못했습니다. 아래에서 선택해주세요:\n"]
        for i, t in enumerate(available_times, 1):
            lines.append(f"{i}. {t}")
        await update.message.reply_text("\n".join(lines))
        return SELECT_TIME

    context.user_data["selected_time"] = selected_time

    y, m, d = context.user_data["target_date"]
    target_date = datetime(y, m, d)
    designer_name = context.user_data["designer_name"]
    designer_role = context.user_data["designer_role"]
    date_label = format_date_label(target_date)

    await update.message.reply_text(
        f"🔍 시술 메뉴를 확인 중입니다... 잠시만 기다려 주세요!"
    )

    try:
        menus = await fetch_available_menus(designer_name, target_date, selected_time)
    except Exception as e:
        await update.message.reply_text(f"❌ 메뉴 조회 중 오류가 발생했습니다:\n{str(e)[:200]}")
        return ConversationHandler.END

    if not menus:
        await update.message.reply_text(
            "⚠️ 메뉴 목록을 가져오지 못했습니다. 직접 메뉴명을 입력해주세요."
        )
        context.user_data["available_menus"] = []
        return SELECT_MENU

    context.user_data["available_menus"] = menus

    lines = ["💇 시술 메뉴를 선택해주세요:\n"]
    current_cat = None
    for i, m in enumerate(menus, 1):
        if m["category"] != current_cat:
            current_cat = m["category"]
            lines.append(f"\n[{current_cat}]")
        price_str = f" ({m['price']})" if m.get("price") else ""
        lines.append(f"{i}. {m['title']}{price_str}")
    lines.append("\n번호로 선택하세요. 여러 개: '4,7' 또는 '4 7'")
    await update.message.reply_text("\n".join(lines))
    return SELECT_MENU


async def booking_select_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    available_menus = context.user_data.get("available_menus", [])

    selected_menus = []

    # 번호 다중 선택 파싱 (예: "1,2" / "1 3" / "1")
    nums = re.findall(r'\d+', text)
    if nums:
        for n in nums:
            idx = int(n) - 1
            if 0 <= idx < len(available_menus):
                menu = available_menus[idx]
                if menu not in selected_menus:
                    selected_menus.append(menu)

    # 번호 선택이 안 되면 텍스트로 직접 매칭 (dict 형식)
    if not selected_menus and text:
        for menu in available_menus:
            title = menu["title"] if isinstance(menu, dict) else menu
            if text in title or title in text:
                if menu not in selected_menus:
                    selected_menus.append(menu)
        if not selected_menus:
            selected_menus = [{"category": "기타", "title": text, "price": ""}]

    if not selected_menus:
        lines = ["메뉴를 인식하지 못했습니다. 다시 선택해주세요:\n"]
        current_cat = None
        for i, m in enumerate(available_menus, 1):
            cat = m["category"] if isinstance(m, dict) else ""
            title = m["title"] if isinstance(m, dict) else m
            if cat != current_cat:
                current_cat = cat
                lines.append(f"\n[{cat}]")
            lines.append(f"{i}. {title}")
        lines.append("\n※ 여러 개 선택: '4,7' 또는 '4 7'")
        await update.message.reply_text("\n".join(lines))
        return SELECT_MENU

    context.user_data["selected_menus"] = selected_menus

    y, m, d = context.user_data["target_date"]
    target_date = datetime(y, m, d)
    designer_name = context.user_data["designer_name"]
    designer_role = context.user_data["designer_role"]
    selected_time = context.user_data["selected_time"]
    date_label = format_date_label(target_date)

    def _menu_label(m):
        if isinstance(m, dict):
            return f"[{m['category']}] {m['title']}"
        return str(m)

    menus_label = "\n  ".join(f"• {_menu_label(m)}" for m in selected_menus)
    summary = (
        f"📋 예약 정보 확인\n"
        f"• 디자이너: {designer_name} {designer_role}\n"
        f"• 날짜: {date_label}\n"
        f"• 시간: {selected_time}\n"
        f"• 시술:\n  {menus_label}\n\n"
        f"예약을 진행할까요? (예 / 아니오)"
    )
    await update.message.reply_text(summary)
    return BOOK_CONFIRM


async def booking_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if "예" in text or "ㅇ" in text or "ok" in text.lower():
        y, m, d = context.user_data["target_date"]
        target_date = datetime(y, m, d)
        designer_name = context.user_data["designer_name"]
        designer_role = context.user_data["designer_role"]
        selected_time = context.user_data["selected_time"]
        selected_menus = context.user_data.get("selected_menus", [])
        date_label = format_date_label(target_date)

        await update.message.reply_text(
            f"⏳ {designer_name} {designer_role} {date_label} {selected_time} 예약을 진행합니다..."
        )
        result = await make_reservation(designer_name, target_date, selected_time, selected_menus)
        await update.message.reply_text(result)
    else:
        await update.message.reply_text("❌ 예약이 취소되었습니다.")

    context.user_data.clear()
    return ConversationHandler.END


async def booking_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("❌ 예약이 취소되었습니다.")
    return ConversationHandler.END


# ─────────────────────────────────────────────
# 일반 핸들러 (예약 조회는 디자이너 선택 흐름으로 유도)
# ─────────────────────────────────────────────

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "예약을 원하시면 '예약해줘'라고 말씀해주세요.\n"
        "디자이너 선택부터 시작해서 예약까지 진행해 드립니다."
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "안녕하세요! 수아하다 부천옥길점 예약 봇입니다.\n\n"
        "✅ 예약 진행:\n"
        "  '예약해줘' → 디자이너 선택 → 날짜 → 시간 → 예약 완료\n\n"
        "취소: /cancel"
    )


# ─────────────────────────────────────────────
# 봇 등록
# ─────────────────────────────────────────────

def get_handlers():
    """main_bot.py에서 핸들러를 가져가기 위한 함수"""
    booking_conv = ConversationHandler(
        entry_points=[MessageHandler(
            filters.Regex(r'미용실|수아하다'),
            start_booking,
        )],
        states={
            SELECT_DESIGNER: [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_select_designer)],
            SELECT_DATE:     [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_select_date)],
            SELECT_TIME:     [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_select_time)],
            SELECT_MENU:     [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_select_menu)],
            BOOK_CONFIRM:    [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_confirm)],
        },
        fallbacks=[CommandHandler("cancel", booking_cancel)],
    )
    return [booking_conv]


def main():
    print("수아하다 예약 봇 시작!")

    app = Application.builder().token(BOT_TOKEN).build()

    booking_conv = ConversationHandler(
        entry_points=[MessageHandler(
            filters.Regex(r'미용실|수아하다'),
            start_booking,
        )],
        states={
            SELECT_DESIGNER: [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_select_designer)],
            SELECT_DATE:     [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_select_date)],
            SELECT_TIME:     [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_select_time)],
            SELECT_MENU:     [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_select_menu)],
            BOOK_CONFIRM:    [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_confirm)],
        },
        fallbacks=[CommandHandler("cancel", booking_cancel)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(booking_conv)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    app.run_polling()


if __name__ == "__main__":
    main()
