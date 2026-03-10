/**
 * 수아하다 부천옥길점 예약 CLI
 * Claude Code에서 직접 호출해서 예약 조회/실행을 합니다.
 *
 * 사용법:
 *   node booking_cli.js check-dates --designer 지희
 *   node booking_cli.js check-times --designer 지희 --date 2026-03-14
 *   node booking_cli.js book --designer 지희 --date 2026-03-14 --time 10:00
 */

const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

// ── 설정 ──────────────────────────────────────────
const SUAHADA_URL = 'https://pcmap.place.naver.com/hairshop/1279848027/booking';

// 네이버 로그인 정보 (config.py에서 읽기)
function loadNaverCredentials() {
  try {
    const configPath = path.join(__dirname, 'config.py');
    const content = fs.readFileSync(configPath, 'utf8');
    const idMatch = content.match(/NAVER_ID\s*=\s*["'](.+?)["']/);
    const pwMatch = content.match(/NAVER_PW\s*=\s*["'](.+?)["']/);
    return {
      id: idMatch ? idMatch[1] : '',
      pw: pwMatch ? pwMatch[1] : '',
    };
  } catch {
    return { id: '', pw: '' };
  }
}

// ── 브라우저 시작 ─────────────────────────────────
async function launchBrowser() {
  const sessionFile = path.join(__dirname, '.naver_session.json');
  const browser = await chromium.launch({
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox'],
  });
  const contextOptions = { viewport: { width: 1280, height: 900 } };
  if (fs.existsSync(sessionFile)) {
    try {
      const saved = JSON.parse(fs.readFileSync(sessionFile, 'utf8'));
      contextOptions.storageState = saved;
    } catch {}
  }
  const context = await browser.newContext(contextOptions);
  return { browser, context };
}

// ── 네이버 로그인 ─────────────────────────────────
async function naverLogin(page) {
  const cred = loadNaverCredentials();
  if (!cred.id || !cred.pw) return false;
  try {
    await page.waitForSelector('#id, input[name="id"]', { timeout: 8000 });
    await page.locator('#id, input[name="id"]').first().fill(cred.id);
    await page.locator('#pw, input[type="password"]').first().fill(cred.pw);
    await page.waitForTimeout(500);
    await page.locator('[id="log.login"], button:has-text("로그인"):not(:has-text("패스키"))').first().click();
    await page.waitForTimeout(3000);
    // 세션 저장
    const sessionFile = path.join(__dirname, '.naver_session.json');
    const state = await page.context().storageState();
    fs.writeFileSync(sessionFile, JSON.stringify(state));
    return true;
  } catch (e) {
    return false;
  }
}

// ── 디자이너 예약 페이지로 이동 ────────────────────
async function navigateToDesigner(page, designerName) {
  await page.goto(SUAHADA_URL, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(3000);

  // 로그인 필요 여부 확인
  if (page.url().includes('nid.naver.com')) {
    await naverLogin(page);
    await page.goto(SUAHADA_URL, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(3000);
  }

  try {
    await page.waitForSelector('li button:has-text("예약"), article button:has-text("예약")', { timeout: 15000 });
  } catch {
    await page.waitForTimeout(3000);
  }

  const clicked = await page.evaluate((name) => {
    const containers = [...document.querySelectorAll('li, article')];
    for (const el of containers) {
      if (el.textContent.includes(name)) {
        const btn = [...el.querySelectorAll('button, a')].find(
          (b) => b.textContent.trim() === '예약' || b.textContent.trim() === '예약하기'
        );
        if (btn) { btn.click(); return true; }
      }
    }
    // fallback
    const btns = [...document.querySelectorAll('button, a')].filter(
      (b) => b.textContent.trim() === '예약' || b.textContent.trim() === '예약하기'
    );
    for (const btn of btns) {
      let el = btn.parentElement;
      for (let i = 0; i < 8 && el; i++) {
        if (el.textContent.includes(name)) { btn.click(); return true; }
        el = el.parentElement;
      }
    }
    return false;
  }, designerName);

  if (!clicked) throw new Error(`'${designerName}' 예약 버튼을 찾지 못했습니다`);

  try {
    await page.waitForSelector('td, [role="gridcell"]', { timeout: 15000 });
  } catch {
    await page.waitForTimeout(3000);
  }
}

// ── 날짜 조회 ────────────────────────────────────
async function checkDates(designerName) {
  const today = new Date();
  const available = [];
  const { browser, context } = await launchBrowser();
  const page = await context.newPage();

  try {
    await navigateToDesigner(page, designerName);

    for (let offset = 0; offset < 2; offset++) {
      let m = today.getMonth() + 1 + offset;
      let y = today.getFullYear();
      if (m > 12) { m -= 12; y++; }

      if (offset > 0) {
        try {
          const nb = page.locator('button[aria-label*="다음"], button:has-text("다음 달"), [class*="next"]').first();
          await nb.waitFor({ timeout: 5000 });
          await nb.click();
          await page.waitForTimeout(2000);
        } catch { break; }
      }

      const days = await page.evaluate(() => {
        const cells = [...document.querySelectorAll('td, [role="gridcell"], button')];
        const result = []; let maxDay = 0;
        for (const c of cells) {
          const raw = (c.textContent || '').trim();
          if (!/^\d{1,2}$/.test(raw)) continue;
          const d = parseInt(raw);
          if (d < 1 || d > 31) continue;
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
        return [...new Set(result)].sort((a, b) => a - b);
      });

      for (const d of (days || [])) {
        try {
          const dt = new Date(y, m - 1, d);
          if (dt >= new Date(today.getFullYear(), today.getMonth(), today.getDate())) {
            available.push(dt.toISOString().split('T')[0]);
          }
        } catch {}
      }
    }
  } finally {
    await context.close();
    await browser.close();
  }

  return [...new Set(available)].sort();
}

// ── 시간 조회 ────────────────────────────────────
async function checkTimes(designerName, targetDateStr) {
  const targetDate = new Date(targetDateStr);
  const today = new Date();
  const { browser, context } = await launchBrowser();
  const page = await context.newPage();
  let times = [];

  try {
    await navigateToDesigner(page, designerName);

    const monthsDiff =
      (targetDate.getFullYear() - today.getFullYear()) * 12 +
      (targetDate.getMonth() - today.getMonth());

    for (let i = 0; i < monthsDiff; i++) {
      const nb = page.locator('button:has-text("다음 달"), a:has-text("다음 달"), button[aria-label*="다음"]').first();
      await nb.waitFor({ timeout: 5000 });
      await nb.click();
      await page.waitForTimeout(2000);
    }

    const dayBtn = page.locator('td, [role="gridcell"], button').filter({
      hasText: new RegExp(`^\\s*${targetDate.getDate()}\\s*$`),
    }).first();
    await dayBtn.waitFor({ timeout: 8000 });
    await dayBtn.click();

    try {
      await page.waitForSelector('button.btn_time', { timeout: 10000 });
    } catch {
      await page.waitForTimeout(3000);
    }

    times = await page.evaluate(() => {
      const btns = [...document.querySelectorAll('button.btn_time')];
      const res = []; const seen = new Set();
      for (const b of btns) {
        if (b.disabled || b.className.includes('unselectable')) continue;
        const t = (b.textContent || '').trim();
        if (t && !seen.has(t)) { seen.add(t); res.push(t); }
      }
      return res;
    });
  } finally {
    await context.close();
    await browser.close();
  }

  return times;
}

// ── 예약 실행 ────────────────────────────────────
async function makeBooking(designerName, targetDateStr, timeStr) {
  const targetDate = new Date(targetDateStr);
  const today = new Date();
  const { browser, context } = await launchBrowser();
  const page = await context.newPage();
  let result = '⚠️ 예약 결과를 확인하지 못했습니다.';

  try {
    await navigateToDesigner(page, designerName);

    const monthsDiff =
      (targetDate.getFullYear() - today.getFullYear()) * 12 +
      (targetDate.getMonth() - today.getMonth());

    for (let i = 0; i < monthsDiff; i++) {
      const nb = page.locator('button:has-text("다음 달"), a:has-text("다음 달"), button[aria-label*="다음"]').first();
      await nb.waitFor({ timeout: 5000 });
      await nb.click();
      await page.waitForTimeout(2000);
    }

    const dayBtn = page.locator('td, [role="gridcell"], button').filter({
      hasText: new RegExp(`^\\s*${targetDate.getDate()}\\s*$`),
    }).first();
    await dayBtn.waitFor({ timeout: 8000 });
    await dayBtn.click();

    try {
      await page.waitForSelector('button.btn_time', { timeout: 10000 });
    } catch {
      await page.waitForTimeout(3000);
    }

    const timeBtn = page.locator(`button.btn_time:has-text("${timeStr}")`).first();
    await timeBtn.waitFor({ timeout: 8000 });
    await timeBtn.click();

    try {
      await page.waitForSelector('li.option_item, li[class*="option_item"], button.category_item', { timeout: 5000 });
    } catch {
      await page.waitForTimeout(2000);
    }

    // 다음 단계 버튼 클릭
    const nextBtn = page.locator(
      '[data-click-code="nextbuttonview.request"], ' +
      'button.NextButton__btn_next__kfLFW, ' +
      'button:has-text("다음단계")'
    ).first();
    await nextBtn.waitFor({ timeout: 8000 });
    await nextBtn.click();
    await page.waitForTimeout(3000);

    // 로그인 및 결제 처리
    let loginDone = false;
    let paymentDone = false;

    for (let i = 0; i < 60; i++) {
      await page.waitForTimeout(5000);
      try {
        const url = page.url();
        const body = await page.locator('body').innerText().catch(() => '');

        if (!loginDone && url.includes('nid.naver.com')) {
          loginDone = await naverLogin(page);
          continue;
        }

        if (url.includes('m.booking.naver.com') && !paymentDone) {
          try {
            const lbl = page.locator('label.label').filter({ hasText: '현금, 카드로 사장님께 결제하기' }).first();
            if (await lbl.count() > 0) {
              await lbl.click();
              await page.waitForTimeout(800);
            }
            const sel = page.locator('button.select_btn').first();
            if (await sel.count() > 0) {
              await sel.click();
              await page.waitForTimeout(800);
              await page.locator('.form_select button.select_item').nth(1).click();
              await page.waitForTimeout(700);
            }
            await page.locator(
              '[data-click-code="submitbutton.submit"], ' +
              'button.btn_request:has-text("동의하고 예약하기")'
            ).first().click();
            paymentDone = true;
            await page.waitForTimeout(4000);
          } catch {
            paymentDone = true;
          }
          continue;
        }

        const successKw = ['예약 완료', '예약이 완료', '예약확정', '예약되었', '예약이 접수', '예약번호'];
        if (successKw.some((k) => body.includes(k)) ||
            ['complete', 'done', 'confirm'].some((k) => url.includes(k))) {
          result = '✅ 예약이 완료되었습니다!';
          break;
        }
        if (body.includes('예약 실패') || body.includes('오류가 발생')) {
          result = '❌ 예약에 실패했습니다.';
          break;
        }
      } catch { break; }
    }
  } catch (e) {
    result = `❌ 오류: ${String(e).slice(0, 200)}`;
  } finally {
    await context.close();
    await browser.close();
  }

  return result;
}

// ── 날짜 포맷 헬퍼 ───────────────────────────────
function formatDate(dateStr) {
  const d = new Date(dateStr);
  const weekdays = ['일', '월', '화', '수', '목', '금', '토'];
  return `${d.getMonth() + 1}/${d.getDate()}(${weekdays[d.getDay()]})`;
}

// ── 이번 주 특정 요일 날짜 계산 ──────────────────
function getThisWeekday(weekdayName) {
  const map = { '월': 1, '화': 2, '수': 3, '목': 4, '금': 5, '토': 6, '일': 0 };
  const target = map[weekdayName];
  if (target === undefined) return null;
  const today = new Date();
  const todayDay = today.getDay();
  let diff = target - todayDay;
  if (diff <= 0) diff += 7; // 이미 지난 요일이면 다음 주
  const result = new Date(today);
  result.setDate(today.getDate() + diff);
  return result.toISOString().split('T')[0];
}

// ── 메인 CLI ─────────────────────────────────────
async function main() {
  const args = process.argv.slice(2);
  const command = args[0];

  const getArg = (flag) => {
    const i = args.indexOf(flag);
    return i !== -1 ? args[i + 1] : null;
  };

  try {
    if (command === 'check-dates') {
      const designer = getArg('--designer') || '지희';
      console.error(`[조회 중] ${designer} 예약 가능 날짜...`);
      const dates = await checkDates(designer);
      const formatted = dates.map((d) => ({ date: d, display: formatDate(d) }));
      console.log(JSON.stringify({ designer, dates: formatted }));

    } else if (command === 'check-times') {
      const designer = getArg('--designer') || '지희';
      let date = getArg('--date');
      const weekday = getArg('--weekday');
      if (!date && weekday) {
        date = getThisWeekday(weekday);
      }
      if (!date) throw new Error('--date YYYY-MM-DD 또는 --weekday 토 형식으로 입력하세요');
      console.error(`[조회 중] ${designer} ${formatDate(date)} 예약 가능 시간...`);
      const times = await checkTimes(designer, date);
      console.log(JSON.stringify({ designer, date, display: formatDate(date), times }));

    } else if (command === 'book') {
      const designer = getArg('--designer') || '지희';
      const date = getArg('--date');
      const time = getArg('--time');
      if (!date || !time) throw new Error('--date YYYY-MM-DD --time HH:MM 형식으로 입력하세요');
      console.error(`[예약 진행] ${designer} ${formatDate(date)} ${time}...`);
      const result = await makeBooking(designer, date, time);
      console.log(JSON.stringify({ designer, date, display: formatDate(date), time, result }));

    } else if (command === 'find-earliest') {
      const designer = getArg('--designer') || '지희';
      const ampm = getArg('--ampm'); // 'am', 'pm', null
      console.error(`[조회 중] ${designer} 가장 빠른 예약 가능 날짜...`);
      const dates = await checkDates(designer);
      if (!dates.length) {
        console.log(JSON.stringify({ designer, result: '예약 가능한 날짜가 없습니다.' }));
        return;
      }
      // 처음 3일치 시간 조회
      const results = [];
      for (const d of dates.slice(0, 3)) {
        console.error(`  → ${formatDate(d)} 시간 조회 중...`);
        const times = await checkTimes(designer, d);
        let filtered = times;
        if (ampm === 'am') filtered = times.filter((t) => parseInt(t) < 12);
        if (ampm === 'pm') filtered = times.filter((t) => parseInt(t) >= 12);
        if (filtered.length) {
          results.push({ date: d, display: formatDate(d), times: filtered });
        }
      }
      console.log(JSON.stringify({ designer, ampm, results }));

    } else {
      console.log(JSON.stringify({
        error: '알 수 없는 명령어',
        usage: [
          'node booking_cli.js check-dates --designer 지희',
          'node booking_cli.js check-times --designer 지희 --date 2026-03-14',
          'node booking_cli.js check-times --designer 지희 --weekday 토',
          'node booking_cli.js find-earliest --designer 지희 --ampm am',
          'node booking_cli.js book --designer 지희 --date 2026-03-14 --time 10:00',
        ],
      }));
    }
  } catch (e) {
    console.log(JSON.stringify({ error: String(e) }));
    process.exit(1);
  }
}

main();
