import re
import math
from datetime import datetime, timedelta
from telegram import Update
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ConversationHandler, filters, ContextTypes,
)
from playwright.async_api import async_playwright

BOT_TOKEN = "8531379737:AAEw3odz3pxQDpI2R8IGMsUIdZEkBqu7KpY"
CHAT_ID = 63236936
PROFILE_DIR = r"c:\dev\naver-salon-agent\profile"

CATEGORY_KEYWORDS = ["한식", "중식", "일식", "양식", "분식", "카페", "치킨", "피자", "버거", "족발", "보쌈"]

# ConversationHandler 상태
BOOK_DATE, BOOK_TIME, BOOK_PEOPLE, BOOK_CONFIRM = range(4)


# ─────────────────────────────────────────────
# 날짜/시간/인원 파싱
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


def parse_people(text):
    m = re.search(r'(\d+)', text)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 20:
            return n
    return None


# ─────────────────────────────────────────────
# 예약 가능 시간 조회 (범용, 로그인 불필요)
# ─────────────────────────────────────────────

async def check_avail_for(place_name, target_date):
    """네이버 지도에서 place_name의 예약 가능 시간 조회"""
    result_lines = []
    today = datetime.now()
    target_day = target_date.day
    target_month = target_date.month
    target_year = target_date.year
    date_label = f"{target_month}월 {target_day}일"

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        await page.goto(f"https://map.naver.com/v5/search/{place_name}", wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)

        search_iframe = page.frame_locator("iframe#searchIframe")
        first_result = search_iframe.locator(".place_bluelink").first
        await first_result.wait_for(timeout=15000)
        await first_result.click()
        await page.wait_for_timeout(4000)

        detail_iframe = page.frame_locator("iframe#entryIframe")

        try:
            booking_tab = detail_iframe.locator("a:has-text('예약'), button:has-text('예약')").first
            await booking_tab.wait_for(timeout=5000)
            await booking_tab.click()
            await page.wait_for_timeout(3000)
        except:
            result_lines.append(f"⚠️ {place_name}의 예약 페이지를 찾지 못했습니다.")
            await browser.close()
            return "\n".join(result_lines)

        # 날짜 드롭다운 (있는 경우)
        try:
            date_dropdown = detail_iframe.locator("text=날짜, 시간으로 검색").first
            await date_dropdown.wait_for(timeout=4000)
            await date_dropdown.click()
            await page.wait_for_timeout(2000)

            months_diff = (target_year - today.year) * 12 + (target_month - today.month)
            for _ in range(months_diff):
                try:
                    next_btn = detail_iframe.locator("text=다음 달").first
                    await next_btn.wait_for(timeout=3000)
                    await next_btn.click()
                    await page.wait_for_timeout(2000)
                except:
                    break

            day_btn = detail_iframe.locator("td").filter(
                has_text=re.compile(rf'^\s*{target_day}\s*$')
            ).first
            await day_btn.click()
            await page.wait_for_timeout(4000)
        except:
            pass  # 날짜 드롭다운 없는 업체는 그냥 진행

        for frame in page.frames:
            if "entry" in frame.url or frame.name == "entryIframe":
                all_text = await frame.locator("body").inner_text()
                all_text = all_text.replace('\xa0', ' ')

                if "예약이 불가능합니다" in all_text:
                    result_lines.append(f"❌ {date_label}은 예약이 모두 마감되었습니다.")
                else:
                    # 활성화된 시간 슬롯만 추출 (JS computed style로 정확히 판별)
                    try:
                        valid_times = await frame.evaluate(r"""
                            () => {
                                const els = [...document.querySelectorAll('button, li, [role="option"]')];
                                const times = [];
                                const seen = new Set();
                                for (const el of els) {
                                    if (el.disabled) continue;
                                    if (el.getAttribute('aria-disabled') === 'true') continue;
                                    const style = window.getComputedStyle(el);
                                    if (style.pointerEvents === 'none') continue;
                                    if (style.cursor === 'not-allowed') continue;
                                    if (parseFloat(style.opacity) < 0.6) continue;
                                    const text = (el.textContent || '').trim();
                                    if (!text || text.length > 20) continue;
                                    const m = text.match(/\b(\d{1,2}:\d{2})\b/);
                                    if (m) {
                                        const h = parseInt(m[1].split(':')[0]);
                                        if (h >= 0 && h <= 23 && !seen.has(m[1])) {
                                            seen.add(m[1]);
                                            times.push(m[1]);
                                        }
                                    }
                                }
                                return times;
                            }
                        """)
                    except Exception:
                        valid_times = []

                    if valid_times:
                        result_lines.append(f"✅ {date_label} 예약 가능 시간:")
                        for t in valid_times:
                            result_lines.append(f"  • {t}")
                    else:
                        result_lines.append(f"❌ {date_label}은 예약 가능한 시간이 없습니다.")
                        result_lines.append("원하시는 시간을 직접 입력하거나 다른 날짜를 시도해보세요.")
                break

        await browser.close()

    return "\n".join(result_lines) if result_lines else "정보를 가져오지 못했습니다."


# ─────────────────────────────────────────────
# 실제 예약 실행 (범용, 네이버 로그인 프로필 사용)
# ─────────────────────────────────────────────

async def make_reservation(place_name, target_date, time_str, num_people):
    """저장된 네이버 로그인 프로필로 place_name 예약 실행"""
    today = datetime.now()
    target_day = target_date.day
    target_month = target_date.month
    target_year = target_date.year

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            args=["--start-maximized"],
        )
        page = await context.new_page()

        await page.goto(f"https://map.naver.com/v5/search/{place_name}", wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)

        search_iframe = page.frame_locator("iframe#searchIframe")
        first_result = search_iframe.locator(".place_bluelink").first
        await first_result.wait_for(timeout=15000)
        await first_result.click()
        await page.wait_for_timeout(4000)

        detail_iframe = page.frame_locator("iframe#entryIframe")

        # 예약 탭
        booking_tab = detail_iframe.locator("a:has-text('예약'), button:has-text('예약')").first
        await booking_tab.wait_for(timeout=8000)
        await booking_tab.click()
        await page.wait_for_timeout(3000)

        # 날짜 드롭다운 (있는 경우)
        try:
            date_dropdown = detail_iframe.locator("text=날짜, 시간으로 검색").first
            await date_dropdown.wait_for(timeout=5000)
            await date_dropdown.click()
            await page.wait_for_timeout(2000)

            months_diff = (target_year - today.year) * 12 + (target_month - today.month)
            for _ in range(months_diff):
                next_btn = detail_iframe.locator("text=다음 달").first
                await next_btn.wait_for(timeout=3000)
                await next_btn.click()
                await page.wait_for_timeout(2000)

            day_btn = detail_iframe.locator("td").filter(
                has_text=re.compile(rf'^\s*{target_day}\s*$')
            ).first
            await day_btn.click()
            await page.wait_for_timeout(3000)
        except:
            # 날짜 드롭다운 없는 업체: 달력 직접 탐색
            try:
                months_diff = (target_year - today.year) * 12 + (target_month - today.month)
                for _ in range(months_diff):
                    next_btn = detail_iframe.locator("text=다음 달").first
                    await next_btn.wait_for(timeout=3000)
                    await next_btn.click()
                    await page.wait_for_timeout(2000)
                day_btn = detail_iframe.locator("td").filter(
                    has_text=re.compile(rf'^\s*{target_day}\s*$')
                ).first
                await day_btn.click()
                await page.wait_for_timeout(3000)
            except:
                pass

        # 시간 선택
        time_btn = detail_iframe.locator(
            f"button:has-text('{time_str}'), li:has-text('{time_str}'), span:has-text('{time_str}')"
        ).first
        await time_btn.wait_for(timeout=8000)
        await time_btn.click()
        await page.wait_for_timeout(2000)

        # 인원 수 설정 (기본 1명, + 버튼 반복)
        for _ in range(num_people - 1):
            try:
                plus_btn = detail_iframe.locator("button:has-text('+')").first
                await plus_btn.wait_for(timeout=3000)
                await plus_btn.click()
                await page.wait_for_timeout(500)
            except:
                break

        # 다음 / 예약하기
        next_btn = detail_iframe.locator(
            "button:has-text('다음'), button:has-text('예약하기'), button:has-text('예약 신청')"
        ).first
        await next_btn.wait_for(timeout=8000)
        await next_btn.click()
        await page.wait_for_timeout(4000)

        # 최종 확인
        try:
            confirm_btn = detail_iframe.locator(
                "button:has-text('예약 완료'), button:has-text('확인'), button:has-text('완료')"
            ).first
            await confirm_btn.wait_for(timeout=5000)
            await confirm_btn.click()
            await page.wait_for_timeout(2000)
        except:
            pass

        result = "예약이 완료되었습니다! ✅"
        try:
            for frame in page.frames:
                if "entry" in frame.url or frame.name == "entryIframe":
                    body = await frame.locator("body").inner_text()
                    if "완료" not in body and "예약되" not in body:
                        result = "⚠️ 예약 처리가 완료된 것 같지만 네이버에서 직접 확인해보세요."
                    break
        except:
            pass

        await context.close()

    return result


# ─────────────────────────────────────────────
# ConversationHandler: 예약 흐름
# ─────────────────────────────────────────────

async def start_booking(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """예약해줘 → 업체 확인 후 날짜 질문"""
    text = update.message.text.strip()

    place_name = None

    # "N번 예약해줘" → 이전 검색 결과에서 N번째 업체
    m_num = re.search(r'(\d+)\s*번', text)
    if m_num:
        idx = int(m_num.group(1)) - 1
        last_results = context.user_data.get("last_results", [])
        if 0 <= idx < len(last_results):
            place_name = last_results[idx]["name"]

    # "XX 예약해줘" → XX를 업체명으로 사용
    if place_name is None:
        m_place = re.search(r'^(.+?)\s*예약해', text)
        if m_place:
            candidate = m_place.group(1).strip()
            # 숫자+번 패턴이 아닌 경우에만
            if candidate and not re.fullmatch(r'\d+번?', candidate):
                place_name = candidate

    # 수아하다 키워드
    if place_name is None and "수아하다" in text:
        place_name = "수아하다 옥길"

    if place_name is None:
        # 이전 검색 결과가 있으면 목록 보여주기
        last_results = context.user_data.get("last_results", [])
        if last_results:
            lines = ["어느 곳을 예약할까요? 번호로 입력해주세요:\n"]
            for i, r in enumerate(last_results, 1):
                lines.append(f"{i}. {r['name']}")
            await update.message.reply_text("\n".join(lines))
        else:
            await update.message.reply_text("예약할 업체 이름을 알려주세요.\n예: '옥길장터식당 예약해줘' 또는 먼저 맛집 검색 후 '1번 예약해줘'")
        return ConversationHandler.END

    context.user_data["book_place"] = place_name
    await update.message.reply_text(
        f"📍 {place_name}\n\n📅 날짜를 알려주세요.\n예: 내일 / 3월 5일 / 15일"
    )
    return BOOK_DATE


async def booking_get_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    target_date = parse_date(text)
    if target_date is None:
        await update.message.reply_text("날짜를 인식하지 못했습니다. 다시 입력해주세요.\n예: 내일 / 3월 5일 / 15일")
        return BOOK_DATE

    context.user_data["book_date"] = target_date
    place_name = context.user_data["book_place"]
    date_label = f"{target_date.month}월 {target_date.day}일"

    await update.message.reply_text(f"🔍 {place_name} {date_label} 예약 가능 시간 확인 중...")
    try:
        avail = await check_avail_for(place_name, target_date)
        await update.message.reply_text(avail)
    except Exception as e:
        await update.message.reply_text(f"시간 조회 중 오류가 발생했습니다: {str(e)[:150]}\n원하시는 시간을 직접 입력해주세요.")

    await update.message.reply_text("⏰ 몇 시로 예약할까요? (예: 12시 / 오후 2시 / 14:30)")
    return BOOK_TIME


async def booking_get_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    time_str = parse_time(text)
    if time_str is None:
        await update.message.reply_text("시간을 인식하지 못했습니다. 다시 입력해주세요.\n예: 12시 / 오후 2시 / 14:30")
        return BOOK_TIME

    context.user_data["book_time"] = time_str
    await update.message.reply_text("👥 인원 수를 알려주세요.\n예: 1명 / 2 / 4명")
    return BOOK_PEOPLE


async def booking_get_people(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    num = parse_people(text)
    if num is None:
        await update.message.reply_text("인원 수를 인식하지 못했습니다. 숫자로 입력해주세요.\n예: 1명 / 2")
        return BOOK_PEOPLE

    context.user_data["book_people"] = num

    place_name = context.user_data["book_place"]
    target_date = context.user_data["book_date"]
    time_str = context.user_data["book_time"]
    date_label = f"{target_date.month}월 {target_date.day}일"

    summary = (
        f"📋 예약 정보 확인\n"
        f"• 업체: {place_name}\n"
        f"• 날짜: {date_label}\n"
        f"• 시간: {time_str}\n"
        f"• 인원: {num}명\n\n"
        f"예약을 진행할까요? (예 / 아니오)"
    )
    await update.message.reply_text(summary)
    return BOOK_CONFIRM


async def booking_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if "예" in text or "ㅇ" in text or "ok" in text.lower():
        place_name = context.user_data["book_place"]
        target_date = context.user_data["book_date"]
        time_str = context.user_data["book_time"]
        num_people = context.user_data["book_people"]
        date_label = f"{target_date.month}월 {target_date.day}일"

        await update.message.reply_text(f"⏳ {place_name} {date_label} {time_str} 예약을 진행합니다...")
        try:
            result = await make_reservation(place_name, target_date, time_str, num_people)
            await update.message.reply_text(result)
        except Exception as e:
            await update.message.reply_text(f"❌ 예약 중 오류가 발생했습니다:\n{str(e)[:300]}")
    else:
        await update.message.reply_text("❌ 예약이 취소되었습니다.")

    context.user_data.clear()
    return ConversationHandler.END


async def booking_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("❌ 예약이 취소되었습니다.")
    return ConversationHandler.END


# ─────────────────────────────────────────────
# 맛집/카페 검색 크롤러
# ─────────────────────────────────────────────

async def crawl_okgil_restaurants(location="옥길동", search_keyword="맛집"):
    restaurants = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        await page.goto(f"https://map.naver.com/v5/search/{location} {search_keyword}", wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)

        search_iframe = page.frame_locator("iframe#searchIframe")

        try:
            await search_iframe.locator(".place_bluelink").first.wait_for(timeout=15000)
        except:
            await browser.close()
            return restaurants

        items = search_iframe.locator("li.UEzoS")
        count = await items.count()

        SKIP_LINES = {"예약", "톡톡", "저장", "더보기", "광고", "영업 종료", "영업 중", "별점", "주간 인기 많은 메뉴", "휠체어 출입 가능", "네이버페이", "주문", "배달"}

        for i in range(min(count, 20)):
            item = items.nth(i)
            try:
                raw = await item.inner_text(timeout=5000)
                raw = raw.replace('\xa0', ' ').strip()
            except:
                continue

            raw = re.sub(r'저장\n.*?더보기', '저장\n더보기', raw, flags=re.DOTALL)
            lines = [l.strip() for l in raw.splitlines() if l.strip()]
            if not lines:
                continue

            name = lines[0]
            has_reservation = "예약" in lines[1:6]

            category = ""
            for line in lines[1:8]:
                if line in SKIP_LINES:
                    continue
                if re.search(r'리뷰|별점|\d+\.\d+', line):
                    continue
                if len(line) <= 20:
                    category = line
                    break

            rating_str = ""
            rating_float = 0.0
            total_reviews = 0
            m = re.search(r'(\d+\.\d+)리뷰\s*([\d,]+)', raw)
            if m:
                rating_str = m.group(1)
                rating_float = float(rating_str)
                total_reviews = int(m.group(2).replace(',', ''))
            else:
                m = re.search(r'리뷰\s*([\d,]+)', raw)
                if m:
                    total_reviews = int(m.group(1).replace(',', ''))

            tagline = ""
            found_category = False
            for line in lines[1:12]:
                if line == category:
                    found_category = True
                    continue
                if not found_category:
                    continue
                if line in SKIP_LINES or re.search(r'리뷰|별점|\d+\.\d+', line):
                    continue
                if re.search(r'(요|네요|어요|해요|세요|ㅎ+|ㅋ+)\s*$', line):
                    continue
                if len(line) > 40:
                    continue
                if len(line) >= 8 and not line.startswith('[단품]'):
                    tagline = line
                    break

            popular_menus = ""
            menu_idx = raw.find('주간 인기 많은 메뉴')
            if menu_idx >= 0:
                after = raw[menu_idx + len('주간 인기 많은 메뉴'):].strip()
                menu_line = after.splitlines()[0].strip() if after else ""
                items_raw = [x.strip() for x in menu_line.split(',')]
                clean_items = [re.sub(r'\[.*?\]', '', x).strip() for x in items_raw if x.strip()]
                clean_items = [x for x in clean_items if x][:3]
                popular_menus = ", ".join(clean_items)

            if name:
                restaurants.append({
                    "name": name,
                    "category": category,
                    "rating_str": rating_str,
                    "rating_float": rating_float,
                    "total_reviews": total_reviews,
                    "has_reservation": has_reservation,
                    "tagline": tagline,
                    "popular_menus": popular_menus,
                })

        await browser.close()

    for r in restaurants:
        r["score"] = round((r["rating_float"] / 5.0) * 40 + math.log10(r["total_reviews"] + 1) * 60, 2)

    restaurants.sort(key=lambda x: x["score"], reverse=True)

    if search_keyword == "맛집":
        restaurants = [r for r in restaurants if "카페" not in r["category"] and "카페" not in r["name"]]

    seen_names = set()
    unique = []
    for r in restaurants:
        if r["name"] not in seen_names:
            seen_names.add(r["name"])
            unique.append(r)

    return unique


def format_restaurants(restaurants, location="옥길동", search_keyword="맛집"):
    if not restaurants:
        return f"'{location} {search_keyword}' 검색 결과가 없습니다."

    top = restaurants[:10]
    lines = [f"🍽️ {location} {search_keyword} TOP {len(top)}\n"]

    for idx, r in enumerate(top, 1):
        rating = f"⭐{r['rating_str']}" if r['rating_str'] else "⭐-"
        reviews = f"💬{r['total_reviews']:,}" if r['total_reviews'] else "💬-"
        reservation = "📅예약" if r['has_reservation'] else ""
        category = f"📂{r['category']}" if r['category'] else ""
        stats = "  |  ".join(filter(None, [category, rating, reviews, reservation]))

        lines.append(f"{idx}. {r['name']}")
        lines.append(f"   {stats}")
        if r['tagline']:
            lines.append(f"   💡 {r['tagline']}")
        if r['popular_menus']:
            lines.append(f"   🍴 인기: {r['popular_menus']}")
        lines.append("")

    lines.append("💡 예약하려면: '1번 예약해줘' 또는 '업체명 예약해줘'")
    return "\n".join(lines)


# ─────────────────────────────────────────────
# 일반 메시지 핸들러 (검색 / 수아하다 조회)
# ─────────────────────────────────────────────

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()

    search_keyword = None
    if "맛집" in text or "음식" in text or "식당" in text:
        search_keyword = "맛집"
    for kw in CATEGORY_KEYWORDS:
        if kw in text:
            search_keyword = kw
            break

    is_food_query = search_keyword is not None

    location = "옥길동"
    if search_keyword:
        m = re.search(rf'(\S+)\s+{re.escape(search_keyword)}', text)
        if m:
            candidate = m.group(1)
            if candidate not in CATEGORY_KEYWORDS and candidate not in {"맛집", "음식", "식당"}:
                location = candidate

    is_reservation_check = False  # 미용실/수아하다 예약은 suahada_bot 핸들러가 담당

    if is_food_query:
        await update.message.reply_text(f"🔍 {location} {search_keyword}을(를) 검색 중입니다... 잠시만 기다려 주세요!")
        try:
            restaurants = await crawl_okgil_restaurants(location, search_keyword)
            # 이후 "N번 예약해줘"에서 참조할 수 있도록 저장
            context.user_data["last_results"] = restaurants[:10]
            context.user_data["last_location"] = location
            result = format_restaurants(restaurants, location, search_keyword)
            await update.message.reply_text(result)
        except Exception as e:
            await update.message.reply_text(f"❌ 오류가 발생했습니다: {str(e)[:200]}")

    elif is_reservation_check:
        await update.message.reply_text("🔍 확인 중입니다... 잠시만 기다려 주세요!")
        today = datetime.now()
        target_date = parse_date(text) or today
        try:
            result = await check_avail_for("수아하다 옥길", target_date)
            await update.message.reply_text(result)
        except Exception as e:
            await update.message.reply_text(f"❌ 오류가 발생했습니다: {str(e)[:200]}")

    else:
        await update.message.reply_text("사용법을 확인하려면 /start 를 입력해 주세요.")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "안녕하세요! 옥길동 통합 봇입니다.\n\n"
        "🍽️ 맛집/카페 검색:\n"
        "  • '맛집' / '카페' / '한식' → 옥길동 검색\n"
        "  • '부천 맛집' / '상동 카페' → 지역 지정 검색\n\n"
        "✅ 예약 진행:\n"
        "  • 검색 후 '1번 예약해줘' → 검색 결과 1번 업체 예약\n"
        "  • '옥길장터식당 예약해줘' → 업체 직접 지정\n"
        "  • '수아하다 예약해줘' → 수아하다 예약\n\n"
        "💇 수아하다 예약 가능 시간 조회:\n"
        "  • '예약' / '내일 예약' / '3월 5일 예약'\n\n"
        "취소: /cancel"
    )


def get_handlers():
    """main_bot.py에서 핸들러를 가져가기 위한 함수"""
    booking_conv = ConversationHandler(
        entry_points=[MessageHandler(
            filters.Regex(r'예약해|예약하고 싶|예약 부탁'),
            start_booking,
        )],
        states={
            BOOK_DATE:    [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_get_date)],
            BOOK_TIME:    [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_get_time)],
            BOOK_PEOPLE:  [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_get_people)],
            BOOK_CONFIRM: [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_confirm)],
        },
        fallbacks=[CommandHandler("cancel", booking_cancel)],
    )
    general_handler = MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
    return [booking_conv, general_handler]


def main():
    print("옥길동 통합 봇 시작!")

    app = Application.builder().token(BOT_TOKEN).build()

    booking_conv = ConversationHandler(
        entry_points=[MessageHandler(
            filters.Regex(r'예약해|예약하고 싶|예약 부탁'),
            start_booking,
        )],
        states={
            BOOK_DATE:    [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_get_date)],
            BOOK_TIME:    [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_get_time)],
            BOOK_PEOPLE:  [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_get_people)],
            BOOK_CONFIRM: [MessageHandler(filters.TEXT & ~filters.COMMAND, booking_confirm)],
        },
        fallbacks=[CommandHandler("cancel", booking_cancel)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(booking_conv)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    app.run_polling()


if __name__ == "__main__":
    main()
