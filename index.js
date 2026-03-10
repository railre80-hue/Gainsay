require("dotenv").config();
const TelegramBot = require("node-telegram-bot-api");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright"); // Edge 실행

// =====================
// Config
// =====================
const bot = new TelegramBot(process.env.TELEGRAM_TOKEN, { polling: true });
bot.on("polling_error", (e) => console.log("POLLING_ERROR:", e.message));

const AUTH_ID = String((process.env.AUTHORIZED_USER_ID || "").trim());
const CLAUDE_EXE = "C:\\Users\\automation_user\\.local\\bin\\claude.exe";

const TIMEOUT_MS = 180_000; // 3분

// Memory
const MEMORY_FILE = path.join(__dirname, "memory.json");
const MAX_TURNS = 16;
const MAX_INPUT_CHARS = 4000;
const MAX_PROMPT_CHARS = 18000;

// Web
const MAX_PAGE_TEXT_CHARS = 8000;
const SEARCH_LIMIT = 8;

// Self-modification (A 방식)
const THIS_FILE = path.join(__dirname, "index.js");
const BACKUP_DIR = path.join(__dirname, "backups");
const MAX_FIX_CODE_CHARS = 900_000; // Claude가 통째로 준 index.js 최대 크기(너무 크면 거절)
if (!fs.existsSync(BACKUP_DIR)) {
  try { fs.mkdirSync(BACKUP_DIR, { recursive: true }); } catch {}
}

// pending fixes: id -> { chatId, summary, code, createdAt }
const pendingFixes = new Map();

// =====================
// Helpers
// =====================
function sendChunked(chatId, text) {
  const MAX = 3500;
  const safe = (text || "").toString();
  for (let i = 0; i < safe.length; i += MAX) {
    bot.sendMessage(chatId, safe.slice(i, i + MAX));
  }
}

function isHttpUrl(s) {
  return /^https?:\/\//i.test(String(s || "").trim());
}

function extractFirstUrl(text) {
  const m = String(text || "").match(/https?:\/\/[^\s]+/i);
  return m ? m[0] : null;
}

function normalizeText(s) {
  return String(s || "").replace(/\s+/g, " ").trim();
}

function guessUrlFromText(text) {
  const t = String(text || "").toLowerCase();
  if (t.includes("네이버")) return "https://www.naver.com";
  if (t.includes("구글")) return "https://www.google.com";
  if (t.includes("유튜브") || t.includes("youtube")) return "https://www.youtube.com";
  if (t.includes("인스타") || t.includes("instagram")) return "https://www.instagram.com";
  if (t.includes("다음") || t.includes("daum")) return "https://www.daum.net";
  if (t.includes("네이트")) return "https://www.nate.com";
  return null;
}

function cleanSearchQuery(q) {
  return String(q || "")
    .replace(/["'`]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function nowStamp() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
}

// =====================
// Persistent Memory (JSON + atomic write)
// =====================
let memory = new Map(); // chatId -> { summary: string, turns: [{role, content}] }

function toPlainObject(map) {
  const obj = {};
  for (const [k, v] of map.entries()) obj[k] = v;
  return obj;
}

function fromPlainObject(obj) {
  const map = new Map();
  if (!obj || typeof obj !== "object") return map;
  for (const k of Object.keys(obj)) map.set(k, obj[k]);
  return map;
}

function safeJsonParse(s) {
  try { return JSON.parse(s); } catch { return null; }
}

function loadMemory() {
  try {
    if (!fs.existsSync(MEMORY_FILE)) return;
    const raw = fs.readFileSync(MEMORY_FILE, "utf-8");
    const parsed = safeJsonParse(raw);
    if (!parsed) {
      const bad = MEMORY_FILE + ".corrupt_" + Date.now();
      fs.renameSync(MEMORY_FILE, bad);
      console.log("⚠️ memory.json corrupted → backed up:", bad);
      return;
    }
    memory = fromPlainObject(parsed);
    console.log("✅ memory loaded:", MEMORY_FILE, "chats =", memory.size);
  } catch (e) {
    console.log("⚠️ memory load failed:", e.message);
  }
}

let saveTimer = null;
function scheduleSave() {
  if (saveTimer) return;
  saveTimer = setTimeout(() => {
    saveTimer = null;
    saveMemoryAtomic();
  }, 300);
}

function saveMemoryAtomic() {
  try {
    const tmp = MEMORY_FILE + ".tmp";
    const data = JSON.stringify(toPlainObject(memory), null, 2);
    fs.writeFileSync(tmp, data, "utf-8");
    fs.renameSync(tmp, MEMORY_FILE);
  } catch (e) {
    console.log("⚠️ memory save failed:", e.message);
  }
}

function getMem(chatId) {
  const key = String(chatId);
  if (!memory.has(key)) memory.set(key, { summary: "", turns: [] });
  return memory.get(key);
}

function remember(chatId, role, content) {
  const m = getMem(chatId);
  m.turns.push({ role, content });
  if (m.turns.length > MAX_TURNS) m.turns = m.turns.slice(m.turns.length - MAX_TURNS);
  scheduleSave();
}

function resetMemory(chatId) {
  memory.set(String(chatId), { summary: "", turns: [] });
  scheduleSave();
}

function buildPrompt(chatId, userText) {
  const m = getMem(chatId);

  // ✅ Claude가 “승인 필요” 같은 헛소리 못 하게 강제
  const system = [
    "너는 텔레그램 봇의 텍스트 응답 모델이다.",
    "중요: 너는 이 환경에서 파일 생성/수정, 명령 실행, 웹 탐색, 스크린샷 촬영을 직접 할 수 없다.",
    "따라서 '승인/허용 UI'가 있다고 말하지 마라. 그런 UI는 없다.",
    "실행/검색/스크린샷은 봇(Node)이 별도 명령으로 처리한다.",
    "모르면 모른다고 말하고, 불확실하면 불확실하다고 말해라.",
    "가능하면 짧고 명확하게 답해라."
  ].join("\n");

  const summaryPart = m.summary ? `[요약]\n${m.summary}\n` : "";
  const turnsPart = m.turns.length
    ? `[최근 대화]\n` + m.turns.map(t => `${t.role === "user" ? "User" : "Assistant"}: ${t.content}`).join("\n")
    : "";

  let full = [
    system,
    summaryPart.trimEnd(),
    turnsPart.trimEnd(),
    `[이번 입력]\nUser: ${userText}\nAssistant:`
  ].filter(Boolean).join("\n\n");

  if (full.length > MAX_PROMPT_CHARS) {
    const keepHead = [system, summaryPart.trimEnd()].filter(Boolean).join("\n\n");
    const turns = m.turns.slice();
    let trimmedTurns = [];

    for (let i = turns.length - 1; i >= 0; i--) {
      trimmedTurns.unshift(turns[i]);
      const candidate = [
        keepHead,
        trimmedTurns.length ? `[최근 대화]\n` + trimmedTurns.map(t => `${t.role === "user" ? "User" : "Assistant"}: ${t.content}`).join("\n") : "",
        `[이번 입력]\nUser: ${userText}\nAssistant:`
      ].filter(Boolean).join("\n\n");

      if (candidate.length > MAX_PROMPT_CHARS) {
        trimmedTurns.shift();
        break;
      }
    }

    full = [
      keepHead,
      trimmedTurns.length ? `[최근 대화]\n` + trimmedTurns.map(t => `${t.role === "user" ? "User" : "Assistant"}: ${t.content}`).join("\n") : "",
      `[이번 입력]\nUser: ${userText}\nAssistant:`
    ].filter(Boolean).join("\n\n");
  }

  return full;
}

// =====================
// Web: Edge Screenshot + page text
// =====================
async function capturePage(url, outPath) {
  const browser = await chromium.launch({ headless: true, channel: "msedge" });
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });

  // ✅ 네이버 같은 사이트는 networkidle이 거의 안 끝남
  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60_000 });
  await page.waitForTimeout(800).catch(() => {});

  const title = await page.title().catch(() => "");

  let text = await page.evaluate(() => (document.body ? (document.body.innerText || "") : "")).catch(() => "");
  text = normalizeText(text);
  if (text.length > MAX_PAGE_TEXT_CHARS) text = text.slice(0, MAX_PAGE_TEXT_CHARS) + " …(중략)";

  await page.screenshot({ path: outPath, fullPage: true }).catch(async () => {
    await page.screenshot({ path: outPath });
  });

  await browser.close();
  return { title, text };
}

// =====================
// Web: Search (DuckDuckGo HTML + redirect unwrap)
// =====================
function decodeHtmlEntities(s) {
  return String(s || "")
    .replace(/&amp;/g, "&")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">");
}

function unwrapDdgRedirect(href) {
  // DuckDuckGo 리다이렉트: https://duckduckgo.com/l/?uddg=<encoded>
  try {
    if (!href.includes("duckduckgo.com/l/?")) return href;
    const u = new URL(href);
    const real = u.searchParams.get("uddg");
    if (real) return decodeURIComponent(real);
  } catch {}
  return href;
}

async function ddgSearch(query, limit = SEARCH_LIMIT) {
  const url = `https://duckduckgo.com/html/?q=${encodeURIComponent(query)}&kl=kr-kr`;
  const res = await fetch(url, {
    headers: {
      "User-Agent":
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
      "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
    },
  });

  if (!res.ok) throw new Error(`검색 실패: HTTP ${res.status}`);
  const html = await res.text();

  const links = [];
  const re = /<a[^>]+class="[^"]*(result__a|result-link)[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)<\/a>/gi;
  let m;
  while ((m = re.exec(html)) !== null) {
    let href = decodeHtmlEntities(m[2]);
    href = unwrapDdgRedirect(href);

    const titleRaw = String(m[3] || "").replace(/<[^>]*>/g, "");
    const title = decodeHtmlEntities(titleRaw).trim();
    if (href && title) links.push({ title, url: href });
    if (links.length >= limit * 2) break;
  }

  const compact = [];
  const seen = new Set();
  for (const it of links) {
    const key = `${it.title}::${it.url}`;
    if (seen.has(key)) continue;
    seen.add(key);
    compact.push(it);
    if (compact.length >= limit) break;
  }

  return compact;
}

// =====================
// Claude runner (queue) – stdout 나오면 즉시 전송 + kill
// =====================
let running = false;
let current = null;
const queue = [];

function runNext() {
  if (running) return;
  const job = queue.shift();
  if (!job) return;

  running = true;
  current = { ...job, startedAt: Date.now() };

  const { chatId, prompt, rawUserText } = job;

  const child = spawn(CLAUDE_EXE, ["-p", prompt], {
    windowsHide: true,
    env: { ...process.env, CI: "1", TERM: "dumb" },
    cwd: "C:\\Users\\automation_user",
    stdio: ["ignore", "pipe", "pipe"],
  });

  let stdout = "";
  let stderr = "";
  let finished = false;
  let sent = false;

  const timeout = setTimeout(() => {
    if (finished) return;
    try { child.kill(); } catch {}
    sendChunked(
      chatId,
      `⏱️ ${TIMEOUT_MS / 1000}초 내 응답이 없어 중단했어. 다시 시도해줘.\n(프롬프트: ${rawUserText.slice(0, 60)}${rawUserText.length > 60 ? "..." : ""})`
    );
    cleanup();
  }, TIMEOUT_MS);

  function cleanup() {
    if (finished) return;
    finished = true;
    clearTimeout(timeout);
    running = false;
    current = null;
    runNext();
  }

  function trySendAndFinish() {
    if (sent) return;
    const out = (stdout || "").trim();
    if (!out) return;

    sent = true;
    sendChunked(chatId, out);
    remember(chatId, "assistant", out);

    try { child.kill(); } catch {}
    cleanup();
  }

  child.stdout.on("data", (d) => {
    stdout += d.toString();
    trySendAndFinish();
  });

  child.stderr.on("data", (d) => {
    stderr += d.toString();
  });

  child.on("error", (err) => {
    sendChunked(chatId, `❌ 실행 오류: ${err.message}`);
    cleanup();
  });

  child.on("close", (code, signal) => {
    if (finished) return;

    const out = (stdout || "").trim();
    const err = (stderr || "").trim();

    if (!sent && out) {
      sendChunked(chatId, out);
      remember(chatId, "assistant", out);
    } else if (!sent && err) {
      sendChunked(chatId, `⚠️ stderr:\n${err}`);
    } else if (!sent) {
      sendChunked(chatId, `❌ Claude 종료 (code=${code}, signal=${signal})`);
    }

    cleanup();
  });
}

function askClaude(chatId, userText) {
  const clipped = String(userText || "").slice(0, MAX_INPUT_CHARS);
  remember(chatId, "user", clipped);
  const finalPrompt = buildPrompt(chatId, clipped);
  queue.push({ chatId, prompt: finalPrompt, rawUserText: clipped });

  if (running) bot.sendMessage(chatId, `⏳ 대기열 ${queue.length}`);
  runNext();
}

// =====================
// Natural language routing
// =====================
function shouldDoShot(text) {
  const t = String(text || "");
  return isHttpUrl(t) || /스샷|스크린샷|캡처|캡쳐|screenshot/i.test(t);
}

function shouldDoSummary(text) {
  const t = String(text || "");
  return /요약|정리|핵심/i.test(t);
}

function shouldDoSearch(text) {
  const t = String(text || "");
  return /검색|찾아줘|알려줘|추천|리스트|탑\s*10|top\s*10|어디|뭐가 좋/i.test(t) && !shouldDoShot(t);
}

function wantsAnalysis(text) {
  return /탑\s*10|top\s*10|리스트|정리|분석|비교|추천/i.test(String(text || ""));
}

// =====================
// A 방식: /fix (승인 필요) — Claude가 새 index.js 전체 생성 → 버튼 승인
// =====================
async function runClaudeOnceReturnAll(prompt, timeoutMs = 60_000) {
  return new Promise((resolve, reject) => {
    const child = spawn(CLAUDE_EXE, ["-p", prompt], {
      windowsHide: true,
      env: { ...process.env, CI: "1", TERM: "dumb" },
      cwd: "C:\\Users\\automation_user",
      stdio: ["ignore", "pipe", "pipe"],
    });

    let out = "";
    let err = "";
    let done = false;

    const t = setTimeout(() => {
      if (done) return;
      done = true;
      try { child.kill(); } catch {}
      reject(new Error("Claude timeout"));
    }, timeoutMs);

    child.stdout.on("data", (d) => (out += d.toString()));
    child.stderr.on("data", (d) => (err += d.toString()));

    child.on("error", (e) => {
      if (done) return;
      done = true;
      clearTimeout(t);
      reject(e);
    });

    child.on("close", () => {
      if (done) return;
      done = true;
      clearTimeout(t);
      const final = (out || "").trim();
      if (final) return resolve(final);
      return resolve((err || "").trim());
    });
  });
}

function parseFixJson(raw) {
  // Claude가 JSON만 출력하도록 시키지만, 가끔 앞뒤 텍스트가 섞일 수 있어 방어적으로 처리
  const s = String(raw || "").trim();
  const firstBrace = s.indexOf("{");
  const lastBrace = s.lastIndexOf("}");
  if (firstBrace === -1 || lastBrace === -1 || lastBrace <= firstBrace) return null;
  const jsonStr = s.slice(firstBrace, lastBrace + 1);
  try { return JSON.parse(jsonStr); } catch { return null; }
}

async function proposeFix(chatId, issueText) {
  // 현재 파일 읽기
  let currentCode = "";
  try {
    currentCode = fs.readFileSync(THIS_FILE, "utf-8");
  } catch (e) {
    return bot.sendMessage(chatId, `❌ 현재 index.js를 읽지 못했어: ${e.message}`);
  }

  // Claude에게 "새 index.js 전체"를 생성하게 함 (JSON으로)
  const prompt =
    `너는 Node.js 텔레그램 봇 코드를 수정하는 도우미다.\n` +
    `목표: 아래 [ISSUE]를 해결하도록 index.js 전체를 수정해라.\n` +
    `제약:\n` +
    `- 출력은 반드시 JSON 단 하나만.\n` +
    `- JSON 형식: {"summary": "...", "code": "..."}\n` +
    `- summary는 한국어 5~8줄 요약(파일/변경핵심/리스크/테스트 포인트 포함)\n` +
    `- code는 수정된 index.js 전체 소스코드(문자열)\n` +
    `- 절대 백틱 코드펜스(\`\`\`)를 출력하지 마라.\n` +
    `- 절대 추가 텍스트를 JSON 밖에 쓰지 마라.\n\n` +
    `[ISSUE]\n${issueText}\n\n` +
    `[CURRENT_INDEX_JS]\n` +
    currentCode;

  await bot.sendMessage(chatId, "🛠️ 수정안 생성 중... (완료되면 적용 버튼을 줄게)");

  let raw = "";
  try {
    raw = await runClaudeOnceReturnAll(prompt, 240_000); // 4분
  } catch (e) {
    return bot.sendMessage(chatId, `❌ 수정안 생성 실패: ${e.message}`);
  }

  const obj = parseFixJson(raw);
  if (!obj || typeof obj.summary !== "string" || typeof obj.code !== "string") {
    return bot.sendMessage(chatId, "❌ 수정안이 JSON 형식으로 오지 않았어. (summary/code 누락)");
  }

  const code = obj.code;
  if (code.length > MAX_FIX_CODE_CHARS) {
    return bot.sendMessage(chatId, `❌ 수정 코드가 너무 커서 적용을 막았어. (len=${code.length})`);
  }

  const id = `${Date.now()}_${Math.random().toString(16).slice(2, 8)}`;
  pendingFixes.set(id, { chatId, summary: obj.summary.trim(), code, createdAt: Date.now() });

  // 요약 + 버튼
  const summary = obj.summary.trim();
  await sendChunked(chatId, `📦 수정 요약\n\n${summary}\n\n적용할까요? (id=${id})`);

  return bot.sendMessage(chatId, "선택:", {
    reply_markup: {
      inline_keyboard: [
        [{ text: "✅ 적용", callback_data: `APPLY_FIX:${id}` }],
        [{ text: "❌ 취소", callback_data: `CANCEL_FIX:${id}` }],
      ],
    },
  });
}

function backupCurrentIndex() {
  const stamp = nowStamp();
  const backupPath = path.join(BACKUP_DIR, `index.js.bak_${stamp}`);
  fs.copyFileSync(THIS_FILE, backupPath);
  return backupPath;
}

function nodeCheckSyntax(filePath) {
  // node --check index.js
  return new Promise((resolve) => {
    const child = spawn(process.execPath, ["--check", filePath], {
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });
    let out = "";
    let err = "";
    child.stdout.on("data", (d) => (out += d.toString()));
    child.stderr.on("data", (d) => (err += d.toString()));
    child.on("close", (code) => resolve({ ok: code === 0, out: out.trim(), err: err.trim(), code }));
  });
}

async function restartSelf() {
  // 새 프로세스 띄우고 현재 종료
  try {
    // polling 중단 (409 경쟁 줄임)
    try { await bot.stopPolling(); } catch {}

    const child = spawn(process.execPath, [THIS_FILE], {
      detached: true,
      stdio: "ignore",
      windowsHide: true,
      cwd: __dirname,
      env: process.env,
    });
    child.unref();
  } finally {
    process.exit(0);
  }
}

// =====================
// Telegram callbacks (buttons)
// =====================
bot.on("callback_query", async (q) => {
  const msg = q.message;
  const chatId = msg?.chat?.id;
  const fromId = String(q.from?.id ?? "");
  const data = String(q.data || "");

  if (fromId !== AUTH_ID) {
    try { await bot.answerCallbackQuery(q.id, { text: "Unauthorized" }); } catch {}
    return;
  }

  if (!chatId) return;

  if (data.startsWith("CANCEL_FIX:")) {
    const id = data.split(":")[1];
    pendingFixes.delete(id);
    try { await bot.answerCallbackQuery(q.id, { text: "취소했어." }); } catch {}
    return bot.sendMessage(chatId, `✅ 취소 완료 (id=${id})`);
  }

  if (data.startsWith("APPLY_FIX:")) {
    const id = data.split(":")[1];
    const fix = pendingFixes.get(id);
    if (!fix) {
      try { await bot.answerCallbackQuery(q.id, { text: "수정안을 찾지 못했어." }); } catch {}
      return bot.sendMessage(chatId, `❌ 수정안을 찾지 못했어 (id=${id})`);
    }
    if (fix.chatId !== chatId) {
      try { await bot.answerCallbackQuery(q.id, { text: "채팅 불일치" }); } catch {}
      return bot.sendMessage(chatId, "❌ 채팅이 달라서 적용을 막았어.");
    }

    try { await bot.answerCallbackQuery(q.id, { text: "적용 중..." }); } catch {}

    await bot.sendMessage(chatId, "🧷 백업 생성 중...");
    let backupPath = "";
    try {
      backupPath = backupCurrentIndex();
    } catch (e) {
      return bot.sendMessage(chatId, `❌ 백업 실패: ${e.message}`);
    }

    await bot.sendMessage(chatId, `✅ 백업 완료: ${backupPath}\n✍️ 새 코드 적용 중...`);

    try {
      fs.writeFileSync(THIS_FILE, fix.code, "utf-8");
    } catch (e) {
      // 롤백
      try { fs.copyFileSync(backupPath, THIS_FILE); } catch {}
      return bot.sendMessage(chatId, `❌ 파일 쓰기 실패 → 원복했어: ${e.message}`);
    }

    // 문법 체크
    const check = await nodeCheckSyntax(THIS_FILE);
    if (!check.ok) {
      // 롤백
      try { fs.copyFileSync(backupPath, THIS_FILE); } catch {}
      pendingFixes.delete(id);
      return bot.sendMessage(
        chatId,
        `❌ 문법 체크 실패 → 자동 원복했어.\n(code=${check.code})\n${check.err || check.out || ""}`.trim()
      );
    }

    pendingFixes.delete(id);
    await bot.sendMessage(chatId, "✅ 적용 + 문법 체크 통과!\n🔄 이제 봇을 재시작할게.");
    await restartSelf();
    return;
  }
});

// =====================
// Telegram handler
// =====================
bot.on("message", async (msg) => {
  const chatId = msg.chat.id;
  const fromId = String(msg.from?.id ?? "");

  if (fromId !== AUTH_ID) return bot.sendMessage(chatId, "Unauthorized");

  const text = String(msg.text || "").trim();
  if (!text) return;

  // ----- Commands -----
  if (text === "/ping") return bot.sendMessage(chatId, "pong ✅");

  if (text === "/q") {
    const head = running
      ? `실행중: YES (${Math.floor((Date.now() - current.startedAt) / 1000)}초 경과)`
      : "실행중: NO";
    return bot.sendMessage(chatId, `${head}\n대기열: ${queue.length}`);
  }

  if (text === "/reset") {
    resetMemory(chatId);
    return bot.sendMessage(chatId, "🧹 이 채팅의 기억을 초기화했어.");
  }

  if (text === "/memory") {
    const m = getMem(chatId);
    const turns = m.turns.map((t, i) => `${i + 1}. ${t.role}: ${t.content}`).join("\n");
    const body = [
      `요약 길이: ${m.summary ? m.summary.length : 0}`,
      `턴 개수: ${m.turns.length}/${MAX_TURNS}`,
      turns ? `\n${turns}` : "\n(저장된 턴이 없음)",
    ].join("\n");
    return sendChunked(chatId, body);
  }

  // ✅ A 방식: /fix <문제 설명>
  // 예: /fix duckduckgo 링크가 이상하게 나와. 실제 링크로 나오게 고쳐줘
  if (text.startsWith("/fix ")) {
    const issue = text.slice(5).trim();
    if (!issue) return bot.sendMessage(chatId, "사용법: /fix <문제 설명>");
    return proposeFix(chatId, issue);
  }

  // /shot <url>
  if (text.startsWith("/shot ")) {
    const url = text.slice(6).trim();
    if (!isHttpUrl(url)) return bot.sendMessage(chatId, "URL은 http(s)로 시작해야 해. 예: /shot https://naver.com");

    const outPath = path.join(__dirname, `shot_${Date.now()}.png`);
    await bot.sendMessage(chatId, `📸 Edge로 스크린샷 찍는 중...\n${url}`);

    try {
      const { title } = await capturePage(url, outPath);
      await bot.sendPhoto(chatId, fs.createReadStream(outPath), { caption: title ? `🧾 ${title}` : "" });
    } catch (e) {
      await bot.sendMessage(chatId, `❌ 스크린샷 실패: ${e.message}`);
    } finally {
      try { fs.unlinkSync(outPath); } catch {}
    }
    return;
  }

  // /search <query>
  if (text.startsWith("/search ")) {
    const q = cleanSearchQuery(text.slice(8).trim());
    if (!q) return bot.sendMessage(chatId, "예: /search 옥길동 맛집");

    await bot.sendMessage(chatId, `🔎 검색 중: ${q}`);
    try {
      const results = await ddgSearch(q, SEARCH_LIMIT);
      if (!results.length) return bot.sendMessage(chatId, "검색 결과를 찾지 못했어.");

      const lines = results.map((r, i) => `${i + 1}) ${r.title}\n${r.url}`).join("\n\n");
      return sendChunked(chatId, lines);
    } catch (e) {
      return bot.sendMessage(chatId, `❌ 검색 실패: ${e.message}`);
    }
  }

  // ----- Natural language auto routing -----

  // 1) 스크린샷 자동
  if (shouldDoShot(text)) {
    const url = extractFirstUrl(text) || guessUrlFromText(text);
    if (!url) {
      return askClaude(chatId, `사용자가 스크린샷을 원해. 어떤 URL을 찍을지 질문하고, 예시 URL 2~3개를 제안해. 사용자 메시지: ${text}`);
    }

    const wantSum = shouldDoSummary(text);

    const outPath = path.join(__dirname, `shot_${Date.now()}.png`);
    await bot.sendMessage(chatId, `📸 Edge로 스크린샷 찍는 중...\n${url}`);

    try {
      const { title, text: pageText } = await capturePage(url, outPath);
      await bot.sendPhoto(chatId, fs.createReadStream(outPath), { caption: title ? `🧾 ${title}` : url });

      if (wantSum) {
        const summaryPrompt =
          `아래는 웹페이지 텍스트 추출 결과야. 이 페이지의 핵심을 한국어로 5~8줄로 요약해줘.\n\n` +
          `URL: ${url}\n` +
          (title ? `TITLE: ${title}\n` : "") +
          `\n[PAGE_TEXT]\n${pageText}\n`;
        askClaude(chatId, summaryPrompt);
      }
    } catch (e) {
      await bot.sendMessage(chatId, `❌ 스크린샷 실패: ${e.message}`);
    } finally {
      try { fs.unlinkSync(outPath); } catch {}
    }
    return;
  }

  // 2) 검색 자동(간단 버전: 문장 그대로 검색하지 않도록 키워드만 정제)
  if (shouldDoSearch(text)) {
    // 너무 복잡하게 만들기보다 최소 정제로 우선
    const keyword = cleanSearchQuery(
      text
        .replace(/검색해줘|검색해 줘|검색좀|검색 좀|찾아줘|찾아 줘|알려줘|알려 줘|추천해줘|추천해 줘/gi, "")
        .replace(/분석|탑\s*10|top\s*10|리스트|정리/gi, "")
    );

    await bot.sendMessage(chatId, `🔎 검색 중: ${keyword || text}`);
    try {
      const results = await ddgSearch(keyword || text, SEARCH_LIMIT);
      if (!results.length) return bot.sendMessage(chatId, "검색 결과를 찾지 못했어.");

      const lines = results.map((r, i) => `${i + 1}) ${r.title}\n${r.url}`).join("\n\n");
      sendChunked(chatId, lines);

      if (wantsAnalysis(text)) {
        const pack = results.map((r, i) => `${i + 1}. ${r.title} - ${r.url}`).join("\n");
        askClaude(chatId,
          `아래 검색 결과(제목+링크)를 바탕으로 사용자의 요청을 한국어로 정리해줘.\n` +
          `- TOP 10 후보 형태(가능하면)\n` +
          `- 각 항목 1줄 코멘트\n` +
          `- 마지막에 추가 확인 포인트 3개\n\n` +
          `사용자 요청: ${text}\n\n[검색 결과]\n${pack}`
        );
      }
      return;
    } catch (e) {
      return bot.sendMessage(chatId, `❌ 검색 실패: ${e.message}`);
    }
  }

  // 3) 그 외는 Claude 일반 대화
  askClaude(chatId, text);
});

// startup
loadMemory();
console.log("BOT STARTED");