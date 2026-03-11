#!/usr/bin/env node
/**
 * 수아하다 부천옥길점 예약 MCP 서버
 *
 * Claude Desktop에서 자연어로 예약 조회/실행이 가능합니다.
 *
 * 설치 및 실행:
 *   npm install
 *   node booking_mcp.js
 */

const { Server } = require('@modelcontextprotocol/sdk/server/index.js');
const { StdioServerTransport } = require('@modelcontextprotocol/sdk/server/stdio.js');
const { CallToolRequestSchema, ListToolsRequestSchema } = require('@modelcontextprotocol/sdk/types.js');
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const SUAHADA_URL = 'https://pcmap.place.naver.com/hairshop/1279848027/booking';
const SESSION_FILE = path.join(__dirname, '.naver_session.json');

// Windows Edge 프로필 경로 (로그인 세션 재사용)
const EDGE_PROFILE = 'C:\\claude-telegram\\edge-auto-profile';
const USE_EDGE_PROFILE = fs.existsSync(EDGE_PROFILE);

// ── 네이버 자격증명 로드 ──────────────────────────
function loadNaverCredentials() {
  try {
    const content = fs.readFileSync(path.join(__dirname, 'config.py'), 'utf8');
    const idMatch = content.match(/NAVER_ID\s*=\s*["'](.+?)["']/);
    const pwMatch = content.match(/NAVER_PW\s*=\s*["'](.+?)["']/);
    return { id: idMatch?.[1] ?? '', pw: pwMatch?.[1] ?? '' };
  } catch {
    return { id: '', pw: '' };
  }
}

// ── 브라우저 시작 ─────────────────────────────────
async function launchBrowser() {
  // Windows Edge 프로필이 있으면 재사용 (로그인 유지)
  if (USE_EDGE_PROFILE) {
    const pw = require('playwright');
    try {
      const ctx = await pw.chromium.launchPersistentContext(EDGE_PROFILE, {
        headless: false,
        channel: 'msedge',
        ignoreDefaultArgs: ['--password-store=basic', '--use-mock-keychain'],
        args: ['--start-maximized'],
      });
      const page = await ctx.newPage();
      return { browser: null, context: ctx, page, isEdge: true };
    } catch {
      // Edge 실패 시 Chromium으로 fallback
    }
  }

  // 일반 Chromium (헤드리스)
  const browser = await chromium.launch({
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox'],
  });
  const contextOptions = { viewport: { width: 1280, height: 900 } };
  if (fs.existsSync(SESSION_FILE)) {
    try { contextOptions.storageState = JSON.parse(fs.readFileSync(SESSION_FILE, 'utf8')); } catch {}
  }
  const context = await browser.newContext(contextOptions);
  const page = await context.newPage();
  return { browser, context, page, isEdge: false };
}

async function closeBrowser({ browser, context, page, isEdge }) {
  try {
    if (!isEdge) {
      const state = await context.storageState();
      fs.writeFileSync(SESSION_FILE, JSON.stringify(state));
    }
    await context.close();
    if (browser) await browser.close();
  } catch {}
}

// ── 네이버 로그인 ─────────────────────────────────
async function naverLogin(page) {
  const cred = loadNaverCredentials();
  if (!cred.id) return false;
  try {
    await page.waitForSelector('#id, input[name="id"]', { timeout: 8000 });
    await page.locator('#id, input[name="id"]').first().fill(cred.id);
    await page.locator('#pw, input[type="password"]').first().fill(cred.pw);
    await page.waitForTimeout(500);
    await page.locator('[id="log.login"], button:has-text("로그인"):not(:has-text("패스키"))').first().click();
    await page.waitForTimeout(3000);
    return true;
  } catch { return false; }
}

// ── 디자이너 페이지 이동 ──────────────────────────
async function navigateToDesigner(page, designerName) {
  await page.goto(SUAHADA_URL, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(3000);

  if (page.url().includes('nid.naver.com')) {
    await naverLogin(page);
    await page.goto(SUAHADA_URL, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(3000);
  }

  try {
    await page.waitForSelector('li button:has-text("예약"), article button:has-text("예약")', { timeout: 15000 });
  } catch { await page.waitForTimeout(3000); }

  const clicked = await page.evaluate((name) => {
    for (const el of [...document.querySelectorAll('li, article')]) {
      if (el.textContent.includes(name)) {
        const btn = [...el.querySelectorAll('button, a')].find(
          b => b.textContent.trim() === '예약' || b.textContent.trim() === '예약하기'
        );
        if (btn) { btn.click(); return true; }
      }
    }
    for (const btn of [...document.querySelectorAll('button, a')].filter(
      b => b.textContent.trim() === '예약' || b.textContent.trim() === '예약하기'
    )) {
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
  } catch { await page.waitForTimeout(3000); }
}

// ── 시간 필터 ─────────────────────────────────────
function filterTimes(times, { ampm, timeFrom, timeTo } = {}) {
  return times.filter((t) => {
    const h = parseInt(t.split(':')[0]);
    if (ampm === 'am' && h >= 12) return false;
    if (ampm === 'pm' && h < 12) return false;
    if (timeFrom != null && h < timeFrom) return false;
    if (timeTo != null && h > timeTo) return false;
    return true;
  });
}

function buildRangeDesc({ ampm, time_from, time_to }) {
  if (time_from != null && time_to != null) return `${time_from}시~${time_to}시`;
  if (time_from != null) return `${time_from}시 이후`;
  if (time_to != null) return `${time_to}시 이전`;
  if (ampm === 'am') return '오전';
  if (ampm === 'pm') return '오후';
  return '';
}

// ── 날짜 포맷 ─────────────────────────────────────
function fmtDate(dateStr) {
  const d = new Date(dateStr);
  const wd = ['일', '월', '화', '수', '목', '금', '토'][d.getDay()];
  return `${d.getMonth() + 1}월 ${d.getDate()}일(${wd})`;
}

// ── 이번 주 요일 날짜 ─────────────────────────────
function getWeekdayDate(wdName) {
  const map = { 월: 1, 화: 2, 수: 3, 목: 4, 금: 5, 토: 6, 일: 0 };
  const target = map[wdName];
  if (target === undefined) return null;
  const today = new Date();
  let diff = target - today.getDay();
  if (diff <= 0) diff += 7;
  const r = new Date(today);
  r.setDate(today.getDate() + diff);
  return r.toISOString().split('T')[0];
}

// ══════════════════════════════════════════════════
// MCP 도구 구현
// ══════════════════════════════════════════════════

async function toolCheckTimes({ designer, date, weekday, ampm, time_from, time_to }) {
  let targetDate = date;
  if (!targetDate && weekday) targetDate = getWeekdayDate(weekday);
  if (!targetDate) return { error: 'date 또는 weekday를 입력해 주세요.' };

  const handle = await launchBrowser();
  const { page } = handle;
  let times = [];

  try {
    await navigateToDesigner(page, designer);
    const today = new Date();
    const target = new Date(targetDate);
    const monthsDiff = (target.getFullYear() - today.getFullYear()) * 12 +
      (target.getMonth() - today.getMonth());

    for (let i = 0; i < monthsDiff; i++) {
      const nb = page.locator('button:has-text("다음 달"), button[aria-label*="다음"]').first();
      await nb.waitFor({ timeout: 5000 });
      await nb.click();
      await page.waitForTimeout(2000);
    }

    await page.locator('td, [role="gridcell"], button').filter({
      hasText: new RegExp(`^\\s*${target.getDate()}\\s*$`),
    }).first().click();

    try { await page.waitForSelector('button.btn_time', { timeout: 10000 }); }
    catch { await page.waitForTimeout(3000); }

    times = await page.evaluate(() => {
      return [...document.querySelectorAll('button.btn_time')]
        .filter(b => !b.disabled && !b.className.includes('unselectable'))
        .map(b => (b.textContent || '').trim())
        .filter(Boolean)
        .filter((v, i, a) => a.indexOf(v) === i);
    });
  } finally {
    await closeBrowser(handle);
  }

  let filtered = filterTimes(times, { ampm, timeFrom: time_from, timeTo: time_to });

  if (!filtered.length) {
    const rangeDesc = buildRangeDesc({ ampm, time_from, time_to });
    return { available: false, message: `${designer} 원장 ${fmtDate(targetDate)} ${rangeDesc} 예약 가능한 시간이 없습니다.` };
  }

  return {
    available: true,
    designer,
    date: targetDate,
    date_display: fmtDate(targetDate),
    times: filtered,
    message: `${designer} 원장 ${fmtDate(targetDate)} 예약 가능 시간: ${filtered.join(', ')}`,
  };
}

async function toolFindEarliest({ designer, ampm, time_from, time_to }) {
  const handle = await launchBrowser();
  const { page } = handle;
  const today = new Date();
  const available = [];

  try {
    await navigateToDesigner(page, designer);

    for (let offset = 0; offset < 2; offset++) {
      let m = today.getMonth() + 1 + offset;
      let y = today.getFullYear();
      if (m > 12) { m -= 12; y++; }

      if (offset > 0) {
        try {
          const nb = page.locator('button[aria-label*="다음"], button:has-text("다음 달")').first();
          await nb.waitFor({ timeout: 5000 });
          await nb.click();
          await page.waitForTimeout(2000);
        } catch { break; }
      }

      const days = await page.evaluate(() => {
        const result = []; let maxDay = 0;
        for (const c of document.querySelectorAll('td, [role="gridcell"], button')) {
          const raw = (c.textContent || '').trim();
          if (!/^\d{1,2}$/.test(raw)) continue;
          const d = parseInt(raw);
          if (d < 1 || d > 31) continue;
          const s = window.getComputedStyle(c);
          if (c.disabled || c.getAttribute('aria-disabled') === 'true' ||
              s.pointerEvents === 'none' || s.cursor === 'not-allowed' ||
              parseFloat(s.opacity) < 0.5) continue;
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
    await closeBrowser(handle);
  }

  if (!available.length) {
    return { available: false, message: `${designer} 원장 예약 가능한 날짜가 없습니다.` };
  }

  // 앞 3일치 시간 조회
  const results = [];
  for (const d of [...new Set(available)].sort().slice(0, 3)) {
    const timeResult = await toolCheckTimes({ designer, date: d, ampm, time_from, time_to });
    if (timeResult.available && timeResult.times?.length) {
      results.push({
        date: d,
        date_display: fmtDate(d),
        times: timeResult.times,
      });
    }
  }

  if (!results.length) {
    return { available: false, message: `${designer} 원장 예약 가능한 시간이 없습니다.` };
  }

  const summary = results.map(r => `📅 ${r.date_display}: ${r.times.slice(0, 5).join(', ')}`).join('\n');
  return {
    available: true,
    designer,
    results,
    message: `${designer} 원장 가장 빠른 예약 가능 일정입니다:\n\n${summary}\n\n원하시는 날짜와 시간을 말씀해 주세요!`,
  };
}

async function toolMakeReservation({ designer, date, time }) {
  const handle = await launchBrowser();
  const { page } = handle;
  let result = '⚠️ 예약 결과를 확인하지 못했습니다.';
  const today = new Date();
  const target = new Date(date);

  try {
    await navigateToDesigner(page, designer);

    const monthsDiff = (target.getFullYear() - today.getFullYear()) * 12 +
      (target.getMonth() - today.getMonth());
    for (let i = 0; i < monthsDiff; i++) {
      const nb = page.locator('button:has-text("다음 달"), button[aria-label*="다음"]').first();
      await nb.waitFor({ timeout: 5000 });
      await nb.click();
      await page.waitForTimeout(2000);
    }

    await page.locator('td, [role="gridcell"], button').filter({
      hasText: new RegExp(`^\\s*${target.getDate()}\\s*$`),
    }).first().click();

    try { await page.waitForSelector('button.btn_time', { timeout: 10000 }); }
    catch { await page.waitForTimeout(3000); }

    await page.locator(`button.btn_time:has-text("${time}")`).first().click();

    try { await page.waitForSelector('li.option_item, button.category_item', { timeout: 5000 }); }
    catch { await page.waitForTimeout(2000); }

    await page.locator(
      '[data-click-code="nextbuttonview.request"], button:has-text("다음단계")'
    ).first().click();
    await page.waitForTimeout(3000);

    let loginDone = false, paymentDone = false;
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
            if (await lbl.count() > 0) { await lbl.click(); await page.waitForTimeout(800); }
            const sel = page.locator('button.select_btn').first();
            if (await sel.count() > 0) {
              await sel.click();
              await page.waitForTimeout(800);
              await page.locator('.form_select button.select_item').nth(1).click();
              await page.waitForTimeout(700);
            }
            await page.locator(
              '[data-click-code="submitbutton.submit"], button.btn_request:has-text("동의하고 예약하기")'
            ).first().click();
            paymentDone = true;
            await page.waitForTimeout(4000);
          } catch { paymentDone = true; }
          continue;
        }
        if (['예약 완료', '예약이 완료', '예약확정', '예약되었', '예약번호'].some(k => body.includes(k))) {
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
    await closeBrowser(handle);
  }

  return {
    designer,
    date,
    date_display: fmtDate(date),
    time,
    result,
    message: `${designer} 원장 ${fmtDate(date)} ${time} — ${result}`,
  };
}

// ══════════════════════════════════════════════════
// MCP 서버 설정
// ══════════════════════════════════════════════════

const server = new Server(
  { name: 'suahada-booking', version: '1.0.0' },
  { capabilities: { tools: {} } }
);

server.setRequestHandler(ListToolsRequestSchema, async () => ({
  tools: [
    {
      name: 'check_available_times',
      description: '수아하다 미용실의 특정 날짜 예약 가능한 시간을 조회합니다.',
      inputSchema: {
        type: 'object',
        properties: {
          designer: { type: 'string', description: '디자이너 이름 (혜리, 주형, 유진, 규리, 지희)', default: '지희' },
          date: { type: 'string', description: '날짜 (YYYY-MM-DD 형식). weekday와 둘 중 하나 입력' },
          weekday: { type: 'string', description: '요일 (월, 화, 수, 목, 금, 토, 일). 이번 주 해당 요일로 조회' },
          ampm: { type: 'string', enum: ['am', 'pm'], description: '오전(am) 또는 오후(pm) 필터. 생략하면 전체' },
          time_from: { type: 'number', description: 'X시 이후 필터 (예: 14 → 14시 이후)' },
          time_to: { type: 'number', description: 'X시 이하 필터 (예: 15 → 15시 이하)' },
        },
        required: ['designer'],
      },
    },
    {
      name: 'find_earliest_available',
      description: '수아하다 미용실에서 가장 빠른 예약 가능 날짜와 시간을 찾습니다.',
      inputSchema: {
        type: 'object',
        properties: {
          designer: { type: 'string', description: '디자이너 이름 (혜리, 주형, 유진, 규리, 지희)', default: '지희' },
          ampm: { type: 'string', enum: ['am', 'pm'], description: '오전(am) 또는 오후(pm) 필터. 생략하면 전체' },
          time_from: { type: 'number', description: 'X시 이후 필터 (예: 14)' },
          time_to: { type: 'number', description: 'X시 이하 필터 (예: 15)' },
        },
        required: ['designer'],
      },
    },
    {
      name: 'make_reservation',
      description: '수아하다 미용실 예약을 실행합니다. 반드시 날짜와 시간을 확인 후 사용자의 동의를 받고 호출하세요.',
      inputSchema: {
        type: 'object',
        properties: {
          designer: { type: 'string', description: '디자이너 이름' },
          date: { type: 'string', description: '예약 날짜 (YYYY-MM-DD)' },
          time: { type: 'string', description: '예약 시간 (예: 10:00, 14:30)' },
        },
        required: ['designer', 'date', 'time'],
      },
    },
  ],
}));

server.setRequestHandler(CallToolRequestSchema, async (request) => {
  const { name, arguments: args } = request.params;
  try {
    let data;
    if (name === 'check_available_times') data = await toolCheckTimes(args);
    else if (name === 'find_earliest_available') data = await toolFindEarliest(args);
    else if (name === 'make_reservation') data = await toolMakeReservation(args);
    else throw new Error(`알 수 없는 도구: ${name}`);

    return { content: [{ type: 'text', text: data.message || JSON.stringify(data) }] };
  } catch (e) {
    return { content: [{ type: 'text', text: `오류: ${e.message}` }], isError: true };
  }
});

// ── 서버 시작 ─────────────────────────────────────
async function main() {
  const transport = new StdioServerTransport();
  await server.connect(transport);
  process.stderr.write('수아하다 예약 MCP 서버가 시작되었습니다.\n');
}

main().catch((e) => {
  process.stderr.write(`서버 시작 실패: ${e.message}\n`);
  process.exit(1);
});
