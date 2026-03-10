"""
수아하다 부천옥길점 예약 앱
네이버 예약 페이지 스타일 Streamlit UI
"""
import re
import sys
import asyncio
import streamlit as st
from datetime import datetime, timedelta
from playwright.sync_api import sync_playwright

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

# ──────────────────────────────────────────────
# 설정
# ──────────────────────────────────────────────
SUAHADA_URL = "https://pcmap.place.naver.com/hairshop/1279848027/booking"
PROFILE_DIR = r"C:\claude-telegram\edge-auto-profile"

DESIGNERS = [
    {"name": "혜리",  "role": "수석 디자이너", "specialty": "매직스트레이트펌 · 애쉬브라운", "reviews": 651},
    {"name": "주형",  "role": "수석 디자이너", "specialty": "볼륨매직 · 애쉬그레이",        "reviews": 256},
    {"name": "유진",  "role": "수석 디자이너", "specialty": "레이어드펌 · C컬펌 · S컬펌",   "reviews": 444},
    {"name": "규리",  "role": "실장",           "specialty": "매트브라운 · 레이어드컷",       "reviews": 656},
    {"name": "지희",  "role": "원장",           "specialty": "레이어드펌 · 레이어드컷",       "reviews": 207},
]

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]


def wday(dt):
    return WEEKDAYS[dt.weekday()]


# ──────────────────────────────────────────────
# Playwright 헬퍼 (동기)
# ──────────────────────────────────────────────

def _get_browser_page():
    pw = sync_playwright().start()
    try:
        ctx = pw.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            channel="msedge",
            ignore_default_args=["--password-store=basic", "--use-mock-keychain"],
            args=["--start-maximized"],
        )
        page = ctx.new_page()
        return pw, ctx, page
    except Exception:
        ctx = pw.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False,
            args=["--start-maximized"],
        )
        page = ctx.new_page()
        return pw, ctx, page


def _navigate_to_designer(page, designer_name):
    """디자이너 예약 캘린더 페이지로 이동 후 page 반환."""
    page.goto("https://pcmap.place.naver.com/hairshop/1279848027/booking",
              wait_until="domcontentloaded")
    page.wait_for_timeout(3000)

    # 디자이너 목록 예약 버튼이 렌더링될 때까지 대기 (li 또는 article)
    try:
        page.wait_for_selector("li button:has-text('예약'), article button:has-text('예약')", timeout=15000)
    except Exception:
        page.wait_for_timeout(3000)

    # JS로 직접 해당 디자이너의 예약 버튼 찾아서 클릭 (li, article 모두 탐색)
    clicked = page.evaluate(f"""
        () => {{
            const containers = [...document.querySelectorAll('li, article')];
            for (const el of containers) {{
                if (el.textContent.includes('{designer_name}')) {{
                    const btn = [...el.querySelectorAll('button, a')].find(b =>
                        b.textContent.trim() === '예약' || b.textContent.trim() === '예약하기'
                    );
                    if (btn) {{ btn.click(); return true; }}
                }}
            }}
            // fallback: 예약 버튼 중 가장 가까운 조상이 designer_name 포함하는 것
            const btns = [...document.querySelectorAll('button, a')].filter(b =>
                b.textContent.trim() === '예약' || b.textContent.trim() === '예약하기'
            );
            for (const btn of btns) {{
                let el = btn.parentElement;
                for (let i = 0; i < 8 && el; i++) {{
                    if (el.textContent.includes('{designer_name}')) {{
                        btn.click();
                        return true;
                    }}
                    el = el.parentElement;
                }}
            }}
            return false;
        }}
    """)
    if not clicked:
        raise Exception(f"'{designer_name}' 예약 버튼을 찾지 못했습니다")

    # 캘린더가 실제로 렌더링될 때까지 대기
    try:
        page.wait_for_selector('td, [role="gridcell"]', timeout=15000)
    except Exception:
        page.wait_for_timeout(3000)
    return page


def fetch_available_dates(designer_name):
    today = datetime.now()
    available = []
    pw, ctx, page = _get_browser_page()
    try:
        page = _navigate_to_designer(page, designer_name)
        st.info(f"🔍 [디버그] 이동된 URL: {page.url}")
        for offset in range(2):
            m = today.month + offset
            y = today.year
            if m > 12:
                m -= 12
                y += 1
            if offset > 0:
                try:
                    nb = page.locator(
                        "button[aria-label*='다음'], button:has-text('다음 달'), [class*='next']"
                    ).first
                    nb.wait_for(timeout=5000)
                    nb.click()
                    page.wait_for_timeout(2000)
                except Exception:
                    break
            days = page.evaluate(r"""
                () => {
                    const cells = [...document.querySelectorAll('td, [role="gridcell"], button')];
                    const result = []; let maxDay = 0;
                    for (const c of cells) {
                        const raw = (c.textContent||'').trim();
                        if (!/^\d{1,2}$/.test(raw)) continue;
                        const d = parseInt(raw);
                        if (d < 1 || d > 31) continue;
                        // 비활성 날짜 판단
                        const style = window.getComputedStyle(c);
                        const disabled = c.disabled
                            || c.getAttribute('aria-disabled') === 'true'
                            || c.getAttribute('disabled') !== null
                            || style.pointerEvents === 'none'
                            || style.cursor === 'not-allowed'
                            || parseFloat(style.opacity) < 0.5;
                        if (disabled) continue;
                        if (maxDay > 20 && d < 8) break;
                        maxDay = Math.max(maxDay, d);
                        result.push(d);
                    }
                    return [...new Set(result)].sort((a,b)=>a-b);
                }
            """)
            st.info(f"🔍 [디버그] offset={offset} 날짜 결과: {days}")
            for d in (days or []):
                try:
                    dt = datetime(y, m, d)
                    if dt.date() >= today.date():
                        available.append(dt)
                except ValueError:
                    pass
    except Exception as e:
        import traceback
        err_msg = traceback.format_exc()
        with open("C:/claude-telegram/booking_debug.log", "w", encoding="utf-8") as f:
            f.write(err_msg)
        st.error(f"날짜 조회 오류: {e}\n\n로그: C:/claude-telegram/booking_debug.log")
    finally:
        ctx.close()
        pw.stop()
    cutoff = today + timedelta(days=31)
    return sorted(set(available), key=lambda d: d.date())[:31]


def fetch_available_times(designer_name, target_date):
    today = datetime.now()
    pw, ctx, page = _get_browser_page()
    times = []
    try:
        page = _navigate_to_designer(page, designer_name)
        months_diff = (target_date.year - today.year) * 12 + (target_date.month - today.month)
        for _ in range(months_diff):
            nb = page.locator(
                "button:has-text('다음 달'), a:has-text('다음 달'), button[aria-label*='다음']"
            ).first
            nb.wait_for(timeout=5000)
            nb.click()
            page.wait_for_timeout(2000)
        day_btn = page.locator("td, [role='gridcell'], button").filter(
            has_text=re.compile(rf'^\s*{target_date.day}\s*$')
        ).first
        day_btn.wait_for(timeout=8000)
        day_btn.click()
        # networkidle 대신 실제 시간 버튼이 나타날 때까지 대기
        try:
            page.wait_for_selector('button.btn_time', timeout=10000)
        except Exception:
            page.wait_for_timeout(3000)
        times = page.evaluate(r"""
            () => {
                const btns = [...document.querySelectorAll('button.btn_time')];
                const res = []; const seen = new Set();
                for (const b of btns) {
                    if (b.disabled || b.className.includes('unselectable')) continue;
                    const t = (b.textContent||'').trim();
                    if (t && !seen.has(t)) { seen.add(t); res.push(t); }
                }
                return res;
            }
        """)
    except Exception as e:
        st.error(f"시간 조회 오류: {e}")
    finally:
        ctx.close()
        pw.stop()
    return times or []


def fetch_menus(designer_name, target_date, time_str):
    today = datetime.now()
    pw, ctx, page = _get_browser_page()
    menus = []
    try:
        page = _navigate_to_designer(page, designer_name)
        months_diff = (target_date.year - today.year) * 12 + (target_date.month - today.month)
        for _ in range(months_diff):
            nb = page.locator(
                "button:has-text('다음 달'), a:has-text('다음 달'), button[aria-label*='다음']"
            ).first
            nb.wait_for(timeout=5000)
            nb.click()
            page.wait_for_timeout(2000)
        day_btn = page.locator("td, [role='gridcell'], button").filter(
            has_text=re.compile(rf'^\s*{target_date.day}\s*$')
        ).first
        day_btn.wait_for(timeout=8000)
        day_btn.click()
        try:
            page.wait_for_selector('button.btn_time', timeout=10000)
        except Exception:
            page.wait_for_timeout(3000)
        time_btn = page.locator(f"button.btn_time:has-text('{time_str}')").first
        time_btn.wait_for(timeout=8000)
        time_btn.click()
        try:
            page.wait_for_selector('li.option_item, li[class*="option_item"], button.category_item', timeout=10000)
        except Exception:
            page.wait_for_timeout(3000)
        cat_btns = page.locator("button.category_item").all()
        if cat_btns:
            for cb in cat_btns:
                cat = cb.inner_text().strip()
                cb.click()
                page.wait_for_timeout(800)
                items = page.evaluate(r"""
                    () => {
                        const lis = [...document.querySelectorAll('li.option_item, li[class*="option_item"]')];
                        return lis.map(li => {
                            const t = li.querySelector('.title,[class*="title"]');
                            const p = li.querySelector('.price');
                            return { title: t?(t.textContent||'').trim():'', price: p?(p.textContent||'').trim():'' };
                        }).filter(x=>x.title);
                    }
                """)
                for it in items:
                    menus.append({"category": cat, "title": it["title"], "price": it["price"]})
        else:
            items = page.evaluate(r"""
                () => {
                    const lis = [...document.querySelectorAll('li.option_item,li[class*="option_item"]')];
                    return lis.map(li => {
                        const t = li.querySelector('.title,[class*="title"]');
                        return { title: t?(t.textContent||'').trim():'', price:'' };
                    }).filter(x=>x.title);
                }
            """)
            menus = [{"category": "메뉴", "title": it["title"], "price": ""} for it in items]
    except Exception as e:
        st.error(f"메뉴 조회 오류: {e}")
    finally:
        ctx.close()
        pw.stop()
    return menus


def make_reservation(designer_name, target_date, time_str, selected_menus):
    today = datetime.now()
    pw, ctx, page = _get_browser_page()
    result = "⚠️ 예약 결과를 확인하지 못했습니다."
    try:
        page = _navigate_to_designer(page, designer_name)
        months_diff = (target_date.year - today.year) * 12 + (target_date.month - today.month)
        for _ in range(months_diff):
            nb = page.locator(
                "button:has-text('다음 달'), a:has-text('다음 달'), button[aria-label*='다음']"
            ).first
            nb.wait_for(timeout=5000)
            nb.click()
            page.wait_for_timeout(2000)
        day_btn = page.locator("td, [role='gridcell'], button").filter(
            has_text=re.compile(rf'^\s*{target_date.day}\s*$')
        ).first
        day_btn.wait_for(timeout=8000)
        day_btn.click()
        try:
            page.wait_for_selector('button.btn_time', timeout=10000)
        except Exception:
            page.wait_for_timeout(3000)
        time_btn = page.locator(f"button.btn_time:has-text('{time_str}')").first
        time_btn.wait_for(timeout=8000)
        time_btn.click()
        try:
            page.wait_for_selector('li.option_item, li[class*="option_item"], button.category_item', timeout=10000)
        except Exception:
            page.wait_for_timeout(3000)
        if selected_menus:
            for item in selected_menus:
                cat = item.get("category", "")
                title = item.get("title", "") if isinstance(item, dict) else item
                if cat:
                    try:
                        cb = page.locator("button.category_item").filter(
                            has_text=re.compile(rf'^{re.escape(cat)}$')
                        ).first
                        cb.wait_for(timeout=3000)
                        cb.click()
                        page.wait_for_timeout(800)
                    except Exception:
                        pass
                mi = page.locator("li.option_item, li[class*='option_item']").filter(has_text=title).first
                mi.wait_for(timeout=5000)
                mi.click()
                page.wait_for_timeout(500)
        next_btn = page.locator(
            "[data-click-code='nextbuttonview.request'], "
            "button.NextButton__btn_next__kfLFW, "
            "button:has-text('다음단계')"
        ).first
        next_btn.wait_for(timeout=8000)
        next_btn.click()
        page.wait_for_timeout(3000)
        login_done = False
        payment_done = False
        for _ in range(60):
            page.wait_for_timeout(5000)
            try:
                url = page.url
                body = page.locator("body").inner_text()
                if not login_done and "nid.naver.com" in url:
                    try:
                        from config import NAVER_ID, NAVER_PW
                        page.locator("#id, input[name='id']").first.fill(NAVER_ID)
                        page.locator("#pw, input[type='password']").first.fill(NAVER_PW)
                        page.wait_for_timeout(500)
                        page.locator("[id='log.login'], button:has-text('로그인'):not(:has-text('패스키'))").first.click()
                        login_done = True
                    except Exception:
                        pass
                    continue
                if "m.booking.naver.com" in url and not payment_done:
                    try:
                        lbl = page.locator("label.label").filter(has_text="현금, 카드로 사장님께 결제하기").first
                        if lbl.count() > 0:
                            lbl.click()
                            page.wait_for_timeout(800)
                        sel = page.locator("button.select_btn").first
                        if sel.count() > 0:
                            sel.click()
                            page.wait_for_timeout(800)
                            page.locator(".form_select button.select_item").nth(1).click()
                            page.wait_for_timeout(700)
                        page.locator(
                            "[data-click-code='submitbutton.submit'], "
                            "button.btn_request:has-text('동의하고 예약하기')"
                        ).first.click()
                        payment_done = True
                        page.wait_for_timeout(4000)
                    except Exception:
                        payment_done = True
                    continue
                success_kw = ["예약 완료", "예약이 완료", "예약확정", "예약되었", "예약이 접수", "예약번호"]
                if any(k in body for k in success_kw) or any(k in url for k in ["complete", "done", "confirm"]):
                    result = "✅ 예약이 완료되었습니다!"
                    break
                if "예약 실패" in body or "오류가 발생" in body:
                    result = "❌ 예약에 실패했습니다."
                    break
            except Exception:
                break
    except Exception as e:
        result = f"❌ 오류: {str(e)[:200]}"
    finally:
        ctx.close()
        pw.stop()
    return result


# ──────────────────────────────────────────────
# Streamlit UI
# ──────────────────────────────────────────────

st.set_page_config(page_title="수아하다 예약", page_icon="💇", layout="centered")

# CSS 스타일
st.markdown("""
<style>
    .main { max-width: 520px; margin: 0 auto; }
    div[data-testid="stButton"] > button {
        border-radius: 12px;
        font-size: 15px;
        padding: 0.5rem 1rem;
        transition: all 0.2s;
    }
    .step-header {
        font-size: 18px;
        font-weight: 700;
        color: #03c75a;
        margin-bottom: 8px;
    }
    .info-card {
        background: #f5f5f5;
        border-radius: 12px;
        padding: 16px;
        margin: 8px 0;
    }
    .designer-card {
        border: 2px solid #e0e0e0;
        border-radius: 14px;
        padding: 14px;
        margin: 6px 0;
        cursor: pointer;
    }
    .selected-card {
        border-color: #03c75a;
        background: #f0fff5;
    }
</style>
""", unsafe_allow_html=True)

# 세션 초기화
for key, val in {
    "step": 1,
    "designer": None,
    "available_dates": [],
    "selected_date": None,
    "available_times": [],
    "selected_time": None,
    "available_menus": [],
    "selected_menus": [],
    "booking_result": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = val


def reset():
    for k in ["step", "designer", "available_dates", "selected_date",
              "available_times", "selected_time", "available_menus",
              "selected_menus", "booking_result"]:
        del st.session_state[k]
    st.rerun()


# ── 헤더 ──
st.markdown("## 💇 수아하다 부천옥길점")
st.markdown("**네이버 예약** · 실시간 자동 예약")
st.divider()

# 진행 단계 표시
steps = ["디자이너", "날짜", "시간", "메뉴", "확인"]
cols = st.columns(len(steps))
for i, (col, name) in enumerate(zip(cols, steps), 1):
    with col:
        if i < st.session_state.step:
            st.markdown(f"<div style='text-align:center;color:#03c75a;font-size:12px'>✓ {name}</div>", unsafe_allow_html=True)
        elif i == st.session_state.step:
            st.markdown(f"<div style='text-align:center;color:#03c75a;font-weight:bold;font-size:13px'>● {name}</div>", unsafe_allow_html=True)
        else:
            st.markdown(f"<div style='text-align:center;color:#aaa;font-size:12px'>○ {name}</div>", unsafe_allow_html=True)
st.divider()


# ────────────────────────────
# STEP 1: 디자이너 선택
# ────────────────────────────
if st.session_state.step == 1:
    st.markdown('<div class="step-header">💇 디자이너를 선택해주세요</div>', unsafe_allow_html=True)
    for d in DESIGNERS:
        col1, col2 = st.columns([4, 1])
        with col1:
            st.markdown(f"""
            <div class="info-card">
                <b>{d['name']} {d['role']}</b><br>
                <span style="color:#666;font-size:13px">{d['specialty']}</span><br>
                <span style="color:#03c75a;font-size:12px">⭐ 리뷰 {d['reviews']}개</span>
            </div>
            """, unsafe_allow_html=True)
        with col2:
            st.write("")
            st.write("")
            if st.button("선택", key=f"d_{d['name']}"):
                st.session_state.designer = d
                st.session_state.step = 2
                with st.spinner(f"🔍 {d['name']} {d['role']} 예약 가능 날짜 조회 중..."):
                    st.session_state.available_dates = fetch_available_dates(d["name"])
                st.rerun()


# ────────────────────────────
# STEP 2: 날짜 선택
# ────────────────────────────
elif st.session_state.step == 2:
    d = st.session_state.designer
    st.markdown(f'<div class="step-header">📅 날짜를 선택해주세요</div>', unsafe_allow_html=True)
    st.caption(f"{d['name']} {d['role']}")

    dates = st.session_state.available_dates
    if not dates:
        st.warning("예약 가능한 날짜가 없습니다.")
    else:
        # 주 단위로 그룹핑
        st.markdown("**예약 가능 날짜**")
        cols_per_row = 4
        for i in range(0, len(dates), cols_per_row):
            row = dates[i:i + cols_per_row]
            cols = st.columns(cols_per_row)
            for col, dt in zip(cols, row):
                with col:
                    label = f"{dt.month}/{dt.day}\n({wday(dt)})"
                    if st.button(label, key=f"date_{dt.strftime('%Y%m%d')}"):
                        st.session_state.selected_date = dt
                        st.session_state.step = 3
                        with st.spinner(f"⏰ {dt.month}월 {dt.day}일 가능한 시간 조회 중..."):
                            st.session_state.available_times = fetch_available_times(d["name"], dt)
                        st.rerun()

    st.write("")
    if st.button("← 이전"):
        st.session_state.step = 1
        st.rerun()


# ────────────────────────────
# STEP 3: 시간 선택
# ────────────────────────────
elif st.session_state.step == 3:
    d = st.session_state.designer
    dt = st.session_state.selected_date
    st.markdown(f'<div class="step-header">⏰ 시간을 선택해주세요</div>', unsafe_allow_html=True)
    st.caption(f"{d['name']} {d['role']} · {dt.month}월 {dt.day}일({wday(dt)})")

    times = st.session_state.available_times
    if not times:
        st.warning("예약 가능한 시간이 없습니다. 다른 날짜를 선택해주세요.")
    else:
        cols_per_row = 4
        for i in range(0, len(times), cols_per_row):
            row = times[i:i + cols_per_row]
            cols = st.columns(cols_per_row)
            for col, t in zip(cols, row):
                with col:
                    if st.button(t, key=f"time_{t}"):
                        st.session_state.selected_time = t
                        st.session_state.step = 4
                        with st.spinner(f"💇 시술 메뉴 조회 중..."):
                            st.session_state.available_menus = fetch_menus(d["name"], dt, t)
                        st.rerun()

    st.write("")
    if st.button("← 이전"):
        st.session_state.step = 2
        st.rerun()


# ────────────────────────────
# STEP 4: 메뉴 선택
# ────────────────────────────
elif st.session_state.step == 4:
    d = st.session_state.designer
    dt = st.session_state.selected_date
    t = st.session_state.selected_time
    st.markdown(f'<div class="step-header">💆 시술 메뉴를 선택해주세요</div>', unsafe_allow_html=True)
    st.caption(f"{d['name']} {d['role']} · {dt.month}월 {dt.day}일({wday(dt)}) · {t}")

    menus = st.session_state.available_menus
    selected = st.session_state.selected_menus

    if not menus:
        st.info("메뉴 목록을 불러오지 못했습니다. 그대로 진행합니다.")
        if st.button("다음 →", type="primary"):
            st.session_state.step = 5
            st.rerun()
    else:
        current_cat = None
        for m in menus:
            if m["category"] != current_cat:
                current_cat = m["category"]
                st.markdown(f"**{current_cat}**")
            is_selected = any(s.get("title") == m["title"] for s in selected)
            price_str = f"  {m['price']}" if m.get("price") else ""
            icon = "✅" if is_selected else "○"
            label = f"{icon} {m['title']}{price_str}"
            if st.button(label, key=f"menu_{m['title']}"):
                if is_selected:
                    st.session_state.selected_menus = [s for s in selected if s.get("title") != m["title"]]
                else:
                    st.session_state.selected_menus = selected + [m]
                st.rerun()

        st.write("")
        col1, col2 = st.columns(2)
        with col1:
            if st.button("← 이전"):
                st.session_state.step = 3
                st.rerun()
        with col2:
            btn_label = f"다음 → ({len(selected)}개 선택)" if selected else "메뉴 없이 진행"
            if st.button(btn_label, type="primary"):
                st.session_state.step = 5
                st.rerun()


# ────────────────────────────
# STEP 5: 예약 확인 & 실행
# ────────────────────────────
elif st.session_state.step == 5:
    d = st.session_state.designer
    dt = st.session_state.selected_date
    t = st.session_state.selected_time
    menus = st.session_state.selected_menus

    if st.session_state.booking_result:
        result = st.session_state.booking_result
        if "✅" in result:
            st.success(result)
            st.balloons()
        else:
            st.error(result)
        if st.button("🔄 새 예약하기"):
            reset()
    else:
        st.markdown('<div class="step-header">📋 예약 정보 확인</div>', unsafe_allow_html=True)
        st.markdown(f"""
        <div class="info-card">
            <b>디자이너</b> {d['name']} {d['role']}<br>
            <b>날짜</b> {dt.month}월 {dt.day}일 ({wday(dt)})<br>
            <b>시간</b> {t}<br>
            <b>시술</b> {', '.join(m['title'] for m in menus) if menus else '현장 결정'}
        </div>
        """, unsafe_allow_html=True)

        st.info("⚡ 바로확정 — 예약과 동시에 일정이 확정됩니다.")

        col1, col2 = st.columns(2)
        with col1:
            if st.button("← 수정하기"):
                st.session_state.step = 4
                st.rerun()
        with col2:
            if st.button("✅ 예약하기", type="primary"):
                with st.spinner("⏳ 예약 진행 중... 브라우저가 자동으로 동작합니다."):
                    result = make_reservation(d["name"], dt, t, menus)
                st.session_state.booking_result = result
                st.rerun()
