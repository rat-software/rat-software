/**
 * @file background.js - Version 2.2 (Unattended Edition)
 * Core Service Worker for the Result Assessment Tool (RAT).
 * Handles persistence (IndexedDB), proxy rotation, the scraping runner and unattended operation
 * (keepalive, watchdog, crash recovery, captcha back-off, webhooks, recurring studies).
 */

importScripts('lib/storage.js', 'lib/proxy.js', 'lib/human.js', 'lib/redirects.js', 'lib/recapture.js');

// --- 1. CONFIGURATION & STATE ---
// database layout and helpers: lib/storage.js
const STORE_SESSIONS = RAT_STORE_SESSIONS;
const STORE_RESULTS = RAT_STORE_RESULTS;
const STORE_PAGES = RAT_STORE_PAGES;
const STORE_LOGS = RAT_STORE_LOGS;
const STORE_ENGINES = RAT_STORE_ENGINES;
const MAX_PAGES = 100;

const RETRY_DELAYS = [5, 15, 30, 60];
const WATCHDOG_ALARM = "rat_watchdog";
let activeCaptchaListeners = {};
let db;

// Defaults (decided 2026-11-19): real clicks on the result page (needed to expand AI answers and their sources),
// mouse movement and irregular pacing are on - with them, more results could be collected in less time.
// Typing errors (only in a typed search) and switching the proxy after a captcha are off. Every export records
// these settings (export_manifest.json "collection"), RAT puts them into the methods record.
const DEFAULT_BEHAVIOR = {
    humanPacing: true,
    humanize: true,
    typos: false,
    shuffle: false,
    typedSearch: false,
    trustedInput: true,
    breakEvery: 0,
    breakMinSec: 120,
    breakMaxSec: 300
};

function getSettings(session) {
    const raw = (session && session.settings) || {};
    const s = Object.assign({
        saveSerp: false, serpLimit: 100,
        useProxies: false, proxyList: [], proxyMode: "list", proxyUsernameTemplate: "",
        proxyBudget: 0, proxyCooldownMin: 120, clearCookiesOnRotate: true, rotateOnCaptcha: false,
        webhookUrl: "", repeatEveryHours: 0, repeatTimes: 0, maxCaptchaRounds: 10,
        repeatMode: "interval", repeatAt: "09:00", repeatWeekday: 1,
        // studies made before 2.10.0 started their repeat runs by themselves; new ones ask (form default "ask")
        repeatStart: "auto", repeatAskIfLateMin: 30
    }, raw);
    s.behavior = Object.assign({}, DEFAULT_BEHAVIOR, raw.behavior || {});
    return s;
}

/**
 * When the next run of a repeated study starts (ms), or null (no repeat). Settings:
 *   repeatTimes      how many more runs
 *   repeatMode       "interval": repeatEveryHours after the end of this run (the start moves with the length of
 *                    a run); "daily": every day at repeatAt ("HH:MM", local time of this computer); "weekly":
 *                    every week on repeatWeekday (0 = Sunday ... 6 = Saturday) at repeatAt
 * A fixed time keeps the waves of a study comparable (results depend on the time of day too). If a run ends
 * after today's time, the next run is the next day (or week) at that time.
 */
function nextRepeatRun(now, st) {
    if (!st || !(st.repeatTimes > 0)) return null;
    const mode = st.repeatMode || "interval";
    if (mode === "interval") return st.repeatEveryHours > 0 ? now + st.repeatEveryHours * 3600000 : null;
    const m = /^(\d{1,2}):(\d{2})$/.exec(String(st.repeatAt || "").trim());
    if (!m || +m[1] > 23 || +m[2] > 59) return null;
    const next = new Date(now);
    next.setHours(+m[1], +m[2], 0, 0);
    if (mode === "daily") {
        if (next.getTime() <= now) next.setDate(next.getDate() + 1);
        return next.getTime();
    }
    if (mode === "weekly") {
        const day = parseInt(st.repeatWeekday, 10);
        if (!(day >= 0 && day <= 6)) return null;
        next.setDate(next.getDate() + ((day - next.getDay() + 7) % 7));
        if (next.getTime() <= now) next.setDate(next.getDate() + 7);
        return next.getTime();
    }
    return null;
}

/**
 * What to do with a finished study whose next run may be due: "wait" (not due, or "remind me later" not over),
 * "start" (start automatically: repeatStart "auto" and at most repeatAskIfLateMin minutes late) or "ask"
 * (show it in the side panel and as a notification; the researcher starts or skips it). Asking is the
 * default: a run that starts by itself opens tabs and may change proxy and cookies while someone works in the
 * browser, and a run that starts an hour late (the browser was closed) should not do so unnoticed.
 */
function repeatDecision(now, s, st) {
    if (!s || s.status !== "DONE" || !s.nextRunAt || s.nextRunAt > now) return "wait";
    if (s.repeatRemindAt && now < s.repeatRemindAt) return "wait";
    const late = now - s.nextRunAt;
    const tolerance = (st.repeatAskIfLateMin >= 0 ? st.repeatAskIfLateMin : 30) * 60000;
    return st.repeatStart === "auto" && late <= tolerance ? "start" : "ask";
}

/** Number of the next run and of all runs: a study of run 2 with 5 more runs -> { run: 3, of: 7 }. */
function nextRunNumbers(s, st) {
    const done = s.runNumber || 1;
    return { run: done + 1, of: done + (st.repeatTimes || 0) };
}

/** The repeat settings of a payload (form "New study" or the study's settings), checked. */
function applyRepeatSettings(st, payload) {
    if (["ask", "auto"].includes(payload.repeatStart)) st.repeatStart = payload.repeatStart;
    if (payload.repeatAskIfLateMin !== undefined && parseInt(payload.repeatAskIfLateMin, 10) >= 0) {
        st.repeatAskIfLateMin = parseInt(payload.repeatAskIfLateMin, 10);
    }
    if (payload.repeatEveryHours !== undefined) st.repeatEveryHours = Math.max(0, parseFloat(payload.repeatEveryHours) || 0);
    if (payload.repeatTimes !== undefined) st.repeatTimes = Math.max(0, parseInt(payload.repeatTimes, 10) || 0);
    if (["interval", "daily", "weekly"].includes(payload.repeatMode)) st.repeatMode = payload.repeatMode;
    if (/^\d{1,2}:\d{2}$/.test(String(payload.repeatAt || "").trim())) st.repeatAt = String(payload.repeatAt).trim();
    const day = parseInt(payload.repeatWeekday, 10);
    if (day >= 0 && day <= 6) st.repeatWeekday = day;
}

function ensureMetrics(m) {
    return Object.assign({
        pages: 0, results: 0, zeroPages: 0, captchas: 0, tasksDone: 0, tasksFailed: 0,
        rotations: 0, zeroStreak: 0, failStreak: 0, tasksSinceBreak: 0, byVariant: {}, startedAt: Date.now()
    }, m || {});
}

function variantKey(cfg) {
    return `${cfg.engineName || cfg.engineId}|${cfg.countryCode || ""}|${cfg.langCode || ""}`;
}

// --- 2. INITIALIZATION (DB & ENGINES) ---
let dbOpening = null;
async function initDB() {
    if (db) return;
    if (!dbOpening) {
        dbOpening = ratOpenDb().then(async (d) => {
            d.onversionchange = () => { d.close(); db = null; };
            db = d;
            await syncDefaultEngines();
        }).finally(() => { dbOpening = null; });
    }
    return dbOpening;
}

async function syncDefaultEngines() {
    let engineFilesToLoad = [];

    try {
        const indexUrl = chrome.runtime.getURL('engines/index.json');
        const indexResponse = await fetch(indexUrl);
        if (!indexResponse.ok) throw new Error("index.json not found");
        engineFilesToLoad = await indexResponse.json();
    } catch (err) {
        console.error("❌ Could not load engines/index.json:", err);
        return;
    }

    const enginesToSave = [];
    for (const fileName of engineFilesToLoad) {
        try {
            const response = await fetch(chrome.runtime.getURL(`engines/${fileName}`));
            if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
            enginesToSave.push(await response.json());
        } catch (err) {
            console.error(`❌ Error loading ${fileName}:`, err);
        }
    }

    if (enginesToSave.length === 0) return;

    return new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_ENGINES, "readwrite");
        const store = tx.objectStore(STORE_ENGINES);
        enginesToSave.forEach(engine => store.put(engine));
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
    });
}

// --- ENGINE HELPERS ---
async function saveEngine(engineConfig) {
    if (!db) await initDB();
    const tx = db.transaction(STORE_ENGINES, "readwrite");
    tx.objectStore(STORE_ENGINES).put(engineConfig);
    return new Promise(r => tx.oncomplete = r);
}

async function getEngine(id) {
    if (!db) await initDB();
    return new Promise(r => {
        const req = db.transaction(STORE_ENGINES, "readonly").objectStore(STORE_ENGINES).get(id);
        req.onsuccess = () => r(req.result);
        req.onerror = () => r(null);
    });
}

async function getAllEngines() {
    if (!db) await initDB();
    return new Promise(r => {
        const req = db.transaction(STORE_ENGINES, "readonly").objectStore(STORE_ENGINES).getAll();
        req.onsuccess = () => r(req.result);
    });
}

async function deleteEngine(id) {
    if (!db) await initDB();
    const tx = db.transaction(STORE_ENGINES, "readwrite");
    tx.objectStore(STORE_ENGINES).delete(id);
    return new Promise(r => tx.oncomplete = r);
}

// --- 3. LOGGING ENGINE ---
const logWrites = new Map();
async function logToSession(sessionId, text, level = "INFO") {
    if (!db) await initDB();
    const entry = { sessionId, ts: new Date().toISOString(), msg: text, level: level };
    db.transaction(STORE_LOGS, "readwrite").objectStore(STORE_LOGS).add(entry);
    chrome.runtime.sendMessage({ type: "LOG_ENTRY", payload: { sessionId, entry } }).catch(() => { });
    // every 500 lines: keep at most RAT_LOG_LIMIT_PER_STUDY lines per study (oldest are removed)
    const n = (logWrites.get(sessionId) || 0) + 1;
    logWrites.set(sessionId, n % 500);
    if (n % 500 === 0) ratPruneLogs(db, sessionId, RAT_LOG_LIMIT_PER_STUDY).catch(() => { });
}

/** Newest `limit` log lines of one session (index on sessionId, stops early). */
async function getLogs(sessionId, limit = 400) {
    if (!db) await initDB();
    return ratGetLogs(db, sessionId, limit);
}

// --- 4. DATA HELPERS ---
async function saveSession(session) {
    if (!db) await initDB();
    const tx = db.transaction(STORE_SESSIONS, "readwrite");
    tx.objectStore(STORE_SESSIONS).put(session);
    return new Promise((r, rej) => { tx.oncomplete = r; tx.onerror = () => rej(tx.error); });
}

async function getSession(id) {
    if (!db) await initDB();
    return new Promise(r => {
        const req = db.transaction(STORE_SESSIONS, "readonly").objectStore(STORE_SESSIONS).get(id);
        req.onsuccess = () => r(req.result);
        req.onerror = () => r(undefined);
    });
}

async function getAllSessions() {
    if (!db) await initDB();
    return new Promise(r => {
        const req = db.transaction(STORE_SESSIONS, "readonly").objectStore(STORE_SESSIONS).getAll();
        req.onsuccess = () => r(req.result);
    });
}

/** Serialised read-modify-write of one session. The mutator may return false to skip the write. */
const sessionLocks = new Map();
function updateSession(id, mutator) {
    const prev = sessionLocks.get(id) || Promise.resolve();
    const next = prev.catch(() => { }).then(async () => {
        const s = await getSession(id);
        if (!s) return null;
        const r = await mutator(s);
        if (r === false) return s;
        await saveSession(s);
        return s;
    });
    sessionLocks.set(id, next);
    next.catch(() => { }).then(() => { if (sessionLocks.get(id) === next) sessionLocks.delete(id); });
    return next;
}

/** Writes the runner's working copy of one task back without touching the rest of the session. */
// ratCountOnEarlierPages(pages, type): lib/storage.js (works on page summaries)

/** The same results with ranks offset+1, offset+2, ... (no gaps). */
function ratRenumber(results, offset) {
    return (results || []).map((r, i) => ({ ...r, rank: offset + i + 1 }));
}

async function persistTask(sessionId, idx, task) {
    let cancelled = false;
    await updateSession(sessionId, s => {
        const cur = s.tasks[idx];
        if (!cur) return false;
        if (cur.status === "CANCELLED" && task.status !== "CANCELLED") { cancelled = true; return false; }
        s.tasks[idx] = task;
    });
    return !cancelled;
}

/** Saves the results of one page (store "pages") and its SERP (store "results") in one transaction. */
async function savePageContent(sessionId, taskIdx, pageNum, content, results) {
    if (!db) await initDB();
    const key = ratPageKey(sessionId, taskIdx, pageNum);
    const tx = db.transaction([STORE_RESULTS, STORE_PAGES], "readwrite");
    tx.objectStore(STORE_RESULTS).put(content, key);
    tx.objectStore(STORE_PAGES).put({ pageNumber: pageNum, results }, key);
    return ratTxDone(tx);
}

async function isPaused(sessionId) {
    const s = await getSession(sessionId);
    return (!s || (s.status !== "RUNNING"));
}

// --- 5. WEBHOOK NOTIFICATIONS ---
const lastNotify = new Map();
async function notify(sessionId, event, text, minGapMs = 0) {
    try {
        const s = await getSession(sessionId);
        if (!s) return;
        const url = getSettings(s).webhookUrl;
        if (!url || !/^https?:\/\//i.test(url)) return;
        const key = sessionId + ":" + event;
        if (minGapMs && Date.now() - (lastNotify.get(key) || 0) < minGapMs) return;
        lastNotify.set(key, Date.now());
        const msg = `[RAT] ${s.name}: ${text}`;
        await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                event, text: msg, content: msg,
                session: { id: s.id, name: s.name, status: s.status, done: s.tasks.filter(t => t.status === "DONE").length, total: s.tasks.length },
                ts: new Date().toISOString()
            })
        });
    } catch (e) {
        logToSession(sessionId, `⚠️ Webhook failed: ${e.message}`, "WARN");
    }
}

// --- 6. ROUTING ---
chrome.runtime.onInstalled.addListener(async () => {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => { });
    await initDB();
    await clearProxyConfig();
    ensureWatchdogAlarm();
});

chrome.runtime.onStartup.addListener(async () => {
    await initDB();
    ensureWatchdogAlarm();
    watchdog();
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (!msg || !msg.action) return false;
    handleMessage(msg).then(sendResponse).catch(e => sendResponse({ error: e && e.message || String(e) }));
    return true;
});

async function handleMessage(msg) {
    if (!db) await initDB();
    const p = msg.payload || {};
    switch (msg.action) {
        case "RECAPTURE_INSPECT": return await recaptureInspect(p.tabId);
        case "RECAPTURE_CAPTURE": return await recaptureCapture(p.tabId);
        case "RECAPTURE_COOKIES": return { clicked: await recaptureCookieBanners(p.tabId) };
        case "GET_SESSIONS":
        case "REFRESH_SESSIONS": broadcastSessionList(); break;
        case "CREATE_SESSION": return await createNewSession(p);
        case "GET_SESSION_STATUS": if (p.sessionId) broadcastSessionStatus(p.sessionId, true); break;
        case "START": if (p.sessionId) await startSession(p.sessionId); break;
        case "PAUSE": if (p.sessionId) await pauseSession(p.sessionId); break;
        case "DELETE_SESSION": if (p.sessionId) await deleteSession(p.sessionId); break;
        case "UPDATE_DELAY": await updateSessionDelay(p); break;
        case "UPDATE_LIMIT": await updateSessionLimit(p); break;
        case "ADD_ITEMS": await addItemsToSession(p); break;
        case "UPDATE_PROXIES": return await updateSessionProxies(p);
        case "UPDATE_BEHAVIOR": return await updateSessionBehavior(p);
        case "REPEAT_START": return await startDueRepeat(p.sessionId, "user");
        case "REPEAT_SKIP": return await skipDueRepeat(p.sessionId);
        case "REPEAT_REMIND": return await remindDueRepeat(p.sessionId, 15);
        case "VALIDATE_PROXIES": return validateProxyLines(p.lines || []);
        case "TEST_PROXIES": return await runProxyTest(p);
        case "REMOVE_CONFIG": await removeConfigFromSession(p); break;
        case "GET_TASKS": broadcastSessionTasks(p.sessionId); break;
        case "REMOVE_TASK": await removeSingleTask(p); break;
        case "UPDATE_STORAGE_SETTINGS": await updateSessionStorageSettings(p); break;
        case "GET_ENGINES": broadcastEngines(); break;
        case "SAVE_ENGINE": await saveEngine(p); broadcastEngines(); break;
        case "DELETE_ENGINE": await deleteEngine(p.id); broadcastEngines(); break;
        case "RESET_TASK": if (p.sessionId) await resetSingleTask(p); break;
    }
    return { ok: true };
}

async function broadcastEngines() {
    const engines = await getAllEngines();
    chrome.runtime.sendMessage({ type: "ENGINE_LIST", payload: engines }).catch(() => { });
}

// --- 7. RUNNER INFRASTRUCTURE (lock, keepalive, watchdog, recovery) ---
const runners = new Set();
const pendingKick = new Set();
let keepAliveTimer = null;

function startKeepAlive() {
    if (keepAliveTimer) return;
    try { chrome.power.requestKeepAwake("system"); } catch (e) { }
    keepAliveTimer = setInterval(() => { chrome.runtime.getPlatformInfo(() => { void chrome.runtime.lastError; }); }, 20000);
}

function stopKeepAliveIfIdle() {
    if (runners.size > 0 || !keepAliveTimer) return;
    clearInterval(keepAliveTimer);
    keepAliveTimer = null;
    try { chrome.power.releaseKeepAwake(); } catch (e) { }
}

/** Starts the runner for a session unless one is already active in this service-worker instance. */
function kick(sessionId) {
    if (runners.has(sessionId)) { pendingKick.add(sessionId); return; }
    runners.add(sessionId);
    startKeepAlive();
    runSession(sessionId)
        .catch(e => logToSession(sessionId, `❌ Runner crashed: ${e && e.message || e}`, "ERROR"))
        .finally(async () => {
            runners.delete(sessionId);
            stopKeepAliveIfIdle();
            if (pendingKick.delete(sessionId)) kick(sessionId);
            await releaseProxyIfIdle();
            await startNextQueued();
        });
}

async function runSession(sessionId) {
    while (true) {
        const result = await processNextTask(sessionId);
        if (result === "stop") return;

        const s = await getSession(sessionId);
        if (!s || s.status !== "RUNNING") return;
        const st = getSettings(s);
        const human = st.behavior.humanPacing;

        let gap;
        if (result === "fast") gap = pacedDelay(4000, 9000, human);
        else if (human) gap = pacedDelay(Math.max(5000, s.delays.min * 0.5), Math.max(10000, s.delays.max * 0.8), true);
        else gap = rndInt(5000, 10000);

        const m = ensureMetrics(s.metrics);
        if (st.behavior.breakEvery > 0 && m.tasksSinceBreak >= st.behavior.breakEvery) {
            gap = rndInt(st.behavior.breakMinSec, Math.max(st.behavior.breakMinSec, st.behavior.breakMaxSec)) * 1000;
            await updateSession(sessionId, x => { x.metrics = ensureMetrics(x.metrics); x.metrics.tasksSinceBreak = 0; });
            logToSession(sessionId, `☕ BREAK: Longer pause (${Math.round(gap / 1000)}s) after ${m.tasksSinceBreak} tasks.`);
        } else {
            logToSession(sessionId, `🍵 COOLDOWN: Break before next task (${Math.round(gap / 1000)}s)...`);
        }
        if (!(await sleepWhileRunning(sessionId, gap))) return;
    }
}

async function sleepWhileRunning(sessionId, ms) {
    for (let waited = 0; waited < ms; waited += 1000) {
        if (await isPaused(sessionId)) return false;
        await sleep(Math.min(1000, ms - waited));
    }
    return !(await isPaused(sessionId));
}

/** Only one study scrapes at a time (one browser, one global proxy). Others wait as QUEUED. */
async function requestRun(sessionId) {
    const all = await getAllSessions();
    const busy = all.some(x => x.id !== sessionId && x.status === "RUNNING");
    await updateSession(sessionId, s => { s.status = busy ? "QUEUED" : "RUNNING"; });
    if (busy) logToSession(sessionId, "⏳ Another study is running. This study is queued and starts automatically.");
    broadcastSessionStatus(sessionId);
    if (!busy) kick(sessionId);
}

async function startNextQueued() {
    const all = await getAllSessions();
    if (all.some(x => x.status === "RUNNING")) return;
    const next = all.find(x => x.status === "QUEUED");
    if (next) {
        await updateSession(next.id, s => { s.status = "RUNNING"; });
        logToSession(next.id, "▶️ Queue: starting this study now.");
        broadcastSessionStatus(next.id);
        kick(next.id);
    }
}

async function releaseProxyIfIdle() {
    if (!(await proxyIsActive())) return;
    const all = await getAllSessions();
    if (all.some(x => x.status === "RUNNING" || x.status === "PAUSED_CAPTCHA")) return;
    await clearProxyConfig();
}

function ensureWatchdogAlarm() {
    chrome.alarms.get(WATCHDOG_ALARM, (a) => {
        if (!a) chrome.alarms.create(WATCHDOG_ALARM, { delayInMinutes: 1, periodInMinutes: 1 });
    });
}

chrome.alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === WATCHDOG_ALARM) watchdog();
});

let watchdogBusy = false;
async function watchdog() {
    if (watchdogBusy) return;
    watchdogBusy = true;
    try {
        if (!db) await initDB();
        const now = Date.now();
        const sessions = await getAllSessions();
        for (const s of sessions) {
            if (s.status === "RUNNING" && !runners.has(s.id)) {
                logToSession(s.id, "♻️ RECOVERY: Runner was not active (browser/worker restart). Resuming study...", "WARN");
                kick(s.id);
            } else if (s.status === "PAUSED_CAPTCHA") {
                if (s.retryAt && s.retryAt <= now) {
                    logToSession(s.id, "⏰ Retry time reached. Resuming after captcha pause...");
                    await resumeAfterCaptcha(s.id, false);
                } else if (s.captchaTabId && !activeCaptchaListeners[s.id]) {
                    watchCaptchaTab(s.id, s.captchaTabId);
                }
            } else if (s.status === "DONE" && s.nextRunAt) {
                await handleDueRepeat(s, now);
            }
        }
        await updateRepeatBadge();
        await startNextQueued();
    } catch (e) {
        console.error("watchdog error", e);
    } finally {
        watchdogBusy = false;
    }
}

// --- 8. CAPTCHA / BLOCK HANDLING ---
function engineCookieDomainsFor(engine, cfgs) {
    const set = new Set();
    for (const c of cfgs) {
        try { set.add(new URL(engine.request.baseUrl.replace("{domain}", c.domain || "")).hostname.replace(/^www\./, "")); } catch (e) { }
    }
    (engine.request.cookieDomains || []).forEach(d => set.add(d));
    return set;
}

async function sessionCookieDomains(session) {
    const out = new Set();
    for (const id of new Set((session.originalConfigs || []).map(c => c.engineId))) {
        const e = await getEngine(id);
        if (!e) continue;
        engineCookieDomainsFor(e, session.originalConfigs.filter(c => c.engineId === id)).forEach(d => out.add(d));
    }
    return [...out];
}

/**
 * Called when a captcha is detected. Returns "rotated" (task can be retried at once with a new IP),
 * "waiting" (back-off scheduled) or "stopped".
 */
async function handleCaptchaEvent(sessionId, tabId, taskInfo) {
    const s0 = await getSession(sessionId);
    if (!s0 || s0.status !== "RUNNING") return "stopped";
    const settings = getSettings(s0);
    const log = (m, l) => logToSession(sessionId, m, l);

    let rounds = 0;
    await updateSession(sessionId, s => {
        const m = s.metrics = ensureMetrics(s.metrics);
        m.captchas++;
        const t = s.tasks[taskInfo && taskInfo.idx];
        if (t) {
            const v = m.byVariant[variantKey(t.config)] || (m.byVariant[variantKey(t.config)] = { pages: 0, results: 0, zeroPages: 0, captchas: 0, ai: 0, ads: 0 });
            v.captchas = (v.captchas || 0) + 1;
        }
        s.captchaRounds = (s.captchaRounds || 0) + 1;
        rounds = s.captchaRounds;
    });
    log(`🛡️ CAPTCHA detected (consecutive: ${rounds}).`, "WARN");

    if (rounds > settings.maxCaptchaRounds) {
        await closeTab(tabId);
        await pauseForAttention(sessionId, `Too many captchas in a row (${rounds - 1}). The study was paused so you can check proxies/settings.`);
        return "stopped";
    }

    const hasProxies = settings.useProxies && parseProxyList(settings.proxyList).entries.length > 0;
    if (hasProxies && settings.rotateOnCaptcha) {
        const r = await proxyRotate({ sessionId, settings, reason: "captcha", log, cookieDomains: await sessionCookieDomains(s0) });
        if (r.rotated) {
            await updateSession(sessionId, s => { const m = s.metrics = ensureMetrics(s.metrics); m.rotations++; });
            await closeTab(tabId);
            notify(sessionId, "captcha", `Captcha detected, switched IP (round ${rounds}).`, 10 * 60000);
            return "rotated";
        }
        log("⚠️ All proxies are cooling down after captchas.", "WARN");
    }

    let waitMin = RETRY_DELAYS[Math.min(rounds - 1, RETRY_DELAYS.length - 1)];
    if (hasProxies && settings.rotateOnCaptcha) {
        const until = await proxyMinutesUntilAvailable(sessionId, settings);
        if (until > 0) waitMin = Math.max(waitMin, until);
    }
    waitMin = Math.max(1, Math.round(waitMin * rndFloat(0.85, 1.25)));
    await enterWaitMode(sessionId, tabId, waitMin);
    notify(sessionId, "captcha", `Captcha detected, no fresh IP available. Waiting ${waitMin} min before retrying (round ${rounds}).`, 10 * 60000);
    return "waiting";
}

async function enterWaitMode(sessionId, tabId, waitMinutes, reason) {
    await updateSession(sessionId, s => {
        s.status = "PAUSED_CAPTCHA";
        s.retryAt = Date.now() + waitMinutes * 60000;
        s.captchaTabId = tabId || null;
    });
    if (reason) logToSession(sessionId, `⏸️ ${reason}`, "WARN");
    logToSession(sessionId, `🛡️ Automation paused. Automatic retry in ${waitMinutes} minutes (or solve the captcha manually in the open tab).`, "WARN");
    broadcastSessionStatus(sessionId);
    cleanupCaptchaHandling(sessionId);
    if (tabId) watchCaptchaTab(sessionId, tabId);
}

function watchCaptchaTab(sessionId, tabId) {
    cleanupCaptchaHandling(sessionId);
    const onTabUpdated = async (updatedTabId, changeInfo, tab) => {
        if (updatedTabId !== tabId || changeInfo.status !== "complete") return;
        const currentUrl = (tab.url || "").toLowerCase();
        if (currentUrl.includes("sorry") || currentUrl.includes("captcha") || onTabUpdated.isResolving) return;
        onTabUpdated.isResolving = true;
        try {
            await sleep(1500);
            const s = await getSession(sessionId);
            if (!s || s.status !== "PAUSED_CAPTCHA") return;
            const task = s.tasks[s.currentIndex];
            const engineConfig = task ? await getEngine(task.config.engineId) : null;
            let check = await sendToTab(tabId, { action: "CHECK_CAPTCHA", payload: { config: engineConfig } }, 8000);
            if (!check) {
                await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] }).catch(() => { });
                await sleep(500);
                check = await sendToTab(tabId, { action: "CHECK_CAPTCHA", payload: { config: engineConfig } }, 8000);
            }
            if (check && !check.isCaptcha) {
                logToSession(sessionId, "✅ Captcha solved manually. Continuing...", "SUCCESS");
                await resumeAfterCaptcha(sessionId, true);
            }
        } catch (e) { /* keep waiting */ }
        finally { onTabUpdated.isResolving = false; }
    };
    chrome.tabs.onUpdated.addListener(onTabUpdated);
    activeCaptchaListeners[sessionId] = onTabUpdated;
}

function cleanupCaptchaHandling(sessionId) {
    if (activeCaptchaListeners[sessionId]) {
        chrome.tabs.onUpdated.removeListener(activeCaptchaListeners[sessionId]);
        delete activeCaptchaListeners[sessionId];
    }
}

async function resumeAfterCaptcha(sessionId, manual) {
    cleanupCaptchaHandling(sessionId);
    const s = await getSession(sessionId);
    if (!s || s.status !== "PAUSED_CAPTCHA") return;
    if (s.captchaTabId) await closeTab(s.captchaTabId);
    if (manual) await proxyClearCurrentCooldown(sessionId, getSettings(s));
    await updateSession(sessionId, x => {
        x.retryAt = null; x.captchaTabId = null;
        if (manual) x.captchaRounds = 0;
    });
    await requestRun(sessionId);
}

async function pauseForAttention(sessionId, text) {
    cleanupCaptchaHandling(sessionId);
    await updateSession(sessionId, s => { s.status = "PAUSED"; s.retryAt = null; });
    logToSession(sessionId, `🛑 ATTENTION: ${text}`, "ERROR");
    broadcastSessionStatus(sessionId);
    await notify(sessionId, "attention", text);
}

// --- PHONE EMULATION (engines with "device": {"type": "mobile"}, e.g. google_mobile.json) ---
// The tab looks like a phone before the search page is loaded: screen size, touch, user agent and client
// hints (with the version of this browser). The debugger stays attached until the tab is closed, because
// detaching ends the emulation; Chrome shows its "is debugging this browser" bar meanwhile.
function engineDevice(engineConfig) {
    const d = engineConfig && engineConfig.device;
    return d && d.type === "mobile" ? d : null;
}

function phoneUserAgent(device) {
    const major = ((self.navigator && navigator.userAgent || "").match(/Chrome\/(\d+)/) || [])[1] || "131";
    const ua = `Mozilla/5.0 (Linux; Android ${device.platformVersion || "14"}; ${device.model || "Pixel 7"}) ` +
        `AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${major}.0.0.0 Mobile Safari/537.36`;
    return { ua, major };
}

/**
 * The light design for the page (needs the debugger): a browser or system in dark mode made search engines and
 * websites send their dark version, so screenshots depended on the researcher's computer (local test 2026-11-26).
 */
async function forceLightScheme(tabId) {
    try {
        await cdpSend(tabId, "Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] });
    } catch (e) { /* the page keeps the browser's setting */ }
}

/**
 * The browser language of the study's language and country, e.g. "en-US,en;q=0.9" for English / USA (codes as the
 * engines use them: "en", "en_US", "us", "us-en"). Phone sites such as m.youtube.com drop the language and country
 * of the address and go by the browser instead (local test 2026-11-26: English / USA came out German).
 */
function acceptLanguageFor(taskConfig) {
    const lang = String((taskConfig && taskConfig.langCode) || "").split(/[_-]/)[0].toLowerCase();
    if (!/^[a-z]{2,3}$/.test(lang)) return null;
    const region = String((taskConfig && taskConfig.countryCode) || "").split(/[_-]/)[0].toUpperCase();
    return /^[A-Z]{2}$/.test(region) ? `${lang}-${region},${lang};q=0.9` : `${lang},${lang};q=0.9`;
}

/**
 * Engines whose phone site keeps its settings in a cookie (request.features.settingsCookie, YouTube: PREF with hl and
 * gl): the language and country of the study are written into it; other entries of the cookie stay as they are.
 */
async function applySettingsCookie(tabId, engineConfig, taskConfig) {
    const rule = engineConfig.request && engineConfig.request.features && engineConfig.request.features.settingsCookie;
    if (!rule || !taskConfig) return;
    const want = {};
    for (const [key, source] of Object.entries(rule.keys || {})) {
        let v = source === "language" ? taskConfig.langCode : (source === "country" ? taskConfig.countryCode : null);
        if (!v) continue;
        v = String(v).split(/[_-]/)[0];
        want[key] = source === "country" ? v.toUpperCase() : v.toLowerCase();
    }
    if (!Object.keys(want).length) return;
    try {
        const { cookies } = await cdpSend(tabId, "Network.getCookies", { urls: [rule.url] });
        const old = (cookies || []).find(c => c.name === rule.name);
        const parts = new URLSearchParams(old ? old.value : "");
        Object.entries(want).forEach(([k, v]) => parts.set(k, v));
        await cdpSend(tabId, "Network.setCookie", { name: rule.name, value: decodeURIComponent(parts.toString()), domain: rule.domain,
            path: "/", secure: true, expires: Math.floor(Date.now() / 1000) + 365 * 24 * 3600 });
    } catch (e) { /* the site keeps its own settings */ }
}

async function emulatePhone(tabId, device, taskConfig) {
    await cdpAttach(tabId);
    await forceLightScheme(tabId);              // before the first request: also sent as a client hint
    const { ua, major } = phoneUserAgent(device);
    const acceptLanguage = acceptLanguageFor(taskConfig);
    await cdpSend(tabId, "Emulation.setDeviceMetricsOverride", {
        width: device.width || 412, height: device.height || 915, deviceScaleFactor: device.scale || 2, mobile: true });
    await cdpSend(tabId, "Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
    await cdpSend(tabId, "Emulation.setUserAgentOverride", {
        userAgent: ua, platform: "Android", ...(acceptLanguage ? { acceptLanguage } : {}),
        userAgentMetadata: {
            brands: [{ brand: "Chromium", version: major }, { brand: "Google Chrome", version: major }, { brand: "Not=A?Brand", version: "24" }],
            fullVersion: `${major}.0.0.0`, platform: "Android", platformVersion: `${device.platformVersion || "14"}.0.0`,
            architecture: "", model: device.model || "Pixel 7", mobile: true
        }
    });
}

/** True if the page in the tab still sees a phone (the emulation ends when the debugging bar is closed). */
async function tabIsPhone(tabId) {
    try {
        const [r] = await chrome.scripting.executeScript({ target: { tabId },
            func: () => !!(navigator.userAgentData && navigator.userAgentData.mobile) && window.innerWidth < 600 });
        return !!(r && r.result);
    } catch (e) { return false; }
}

async function closeTab(tabId) {
    if (!tabId) return;
    try { await chrome.tabs.remove(tabId); } catch (e) { }
}

/** "mobile" or "desktop" for a study entry (older entries without "device" are recognised by their name). */
function taskDevice(config) {
    return config && (config.device === "mobile" || /\(mobile\)/i.test(config.engineName || "")) ? "mobile" : "desktop";
}

/** The engine of a task with its device, for the status line: "Google, 💻 desktop" / "Google, 📱 phone". */
function taskEngineLabel(config) {
    const name = String((config && config.engineName) || "Unknown").replace(/\s*\(mobile\)/i, "");
    return `${name}, ${taskDevice(config) === "mobile" ? "📱 phone" : "💻 desktop"}`;
}

// --- 9. SESSION MANAGEMENT ---
async function broadcastSessionTasks(sessionId) {
    const session = await getSession(sessionId);
    if (!session) return;

    const simplifiedTasks = session.tasks.map((t, index) => ({
        index: index,
        term: t.term,
        engine: t.config.engineName || "Unknown",
        device: taskDevice(t.config),
        country: t.config.countryCode,
        lang: t.config.langCode,
        status: t.status,
        retryCount: t.retryCount
    }));

    chrome.runtime.sendMessage({
        type: "TASK_LIST_UPDATE",
        payload: { sessionId, tasks: simplifiedTasks }
    }).catch(() => { });
}

async function removeSingleTask(payload) {
    const { sessionId, taskIndex } = payload;
    let blocked = false;
    await updateSession(sessionId, s => {
        const task = s.tasks[taskIndex];
        if (!task) return false;
        if (task.status === "DONE") { blocked = true; return false; }
        task.status = "CANCELLED";
    });
    if (blocked) logToSession(sessionId, "⚠️ Cannot remove completed task.", "WARN");
    broadcastSessionStatus(sessionId);
    broadcastSessionTasks(sessionId);
}

async function addItemsToSession(payload) {
    const { sessionId, newQueries, newConfigs } = payload;
    let added = 0;
    let finalStatus = null;

    await updateSession(sessionId, session => {
        let newTasks = [];
        const mk = (q, conf) => ({ term: q, config: conf, status: "OPEN", pages: [], totalOrganic: 0, retryCount: 0 });

        if (newQueries && newQueries.length > 0) {
            newTasks = newTasks.concat(newQueries.flatMap(q => session.originalConfigs.map(conf => mk(q, conf))));
            session.originalQueries = [...session.originalQueries, ...newQueries];
            logToSession(sessionId, `➕ Added ${newQueries.length} new queries.`);
        }
        if (newConfigs && newConfigs.length > 0) {
            newTasks = newTasks.concat(session.originalQueries.flatMap(q => newConfigs.map(conf => mk(q, conf))));
            session.originalConfigs = [...session.originalConfigs, ...newConfigs];
            logToSession(sessionId, `➕ Added ${newConfigs.length} new search engines.`);
        }
        if (newTasks.length === 0) return false;
        session.tasks = [...session.tasks, ...newTasks];
        added = newTasks.length;
        if (session.status === "DONE") {
            session.status = "PAUSED";
            session.nextRunAt = null;
            logToSession(sessionId, "ℹ️ New tasks added. Press START to resume.");
        }
        finalStatus = session.status;
    });

    if (added > 0) {
        broadcastSessionStatus(sessionId);
        if (finalStatus === "RUNNING") kick(sessionId);
    }
}

async function resetSingleTask(payload) {
    const { sessionId, taskIndex } = payload;
    let term = null;
    await updateSession(sessionId, session => {
        const task = session.tasks[taskIndex];
        if (!task) return false;
        task.status = "OPEN";
        task.retryCount = 0;
        task.pages = [];
        task.totalOrganic = 0;
        task.resume = null;
        term = task.term;
    });
    if (term !== null) {
        await ratDeleteTaskData(db, sessionId, taskIndex).catch(() => { });
        logToSession(sessionId, `🔄 Task Reset: "${term}" is back in the queue.`);
        broadcastSessionStatus(sessionId);
    }
}

async function removeConfigFromSession(payload) {
    const { sessionId, configIndex } = payload;
    let label = null, cancelledCount = 0;
    await updateSession(sessionId, session => {
        const configToRemove = session.originalConfigs[configIndex];
        if (!configToRemove) return false;
        session.originalConfigs = session.originalConfigs.filter((_, idx) => idx !== configIndex);
        session.tasks.forEach(task => {
            if (task.config.engineId === configToRemove.engineId &&
                task.config.countryCode === configToRemove.countryCode &&
                task.config.langCode === configToRemove.langCode &&
                task.config.domain === configToRemove.domain &&
                (task.config.location || '') === (configToRemove.location || '')) {
                if (task.status === "OPEN" || task.status === "FAILED") { task.status = "CANCELLED"; cancelledCount++; }
            }
        });
        label = configToRemove.countryName;
    });
    if (label !== null) {
        logToSession(sessionId, `🗑️ Removed Engine: ${label}. Cancelled ${cancelledCount} pending tasks.`);
        broadcastSessionStatus(sessionId);
    }
}

function proxyLinesFromString(str) {
    return (str || "").split("\n").map(l => l.trim()).filter(l => l.length > 0);
}

function validateProxyLines(lines) {
    const { entries, errors } = parseProxyList(lines);
    return {
        valid: entries.length,
        errors: errors.map(x => ({ line: x.raw.replace(/:[^:@]*@/, ":***@").replace(/^([^:]+:[^:]+:[^:]+):.*$/, "$1:***"), error: x.error }))
    };
}

function applyProxySettingsToObject(settings, payload) {
    if (payload.proxyMode) settings.proxyMode = payload.proxyMode === "gateway" ? "gateway" : "list";
    if (payload.proxyUsernameTemplate !== undefined) settings.proxyUsernameTemplate = (payload.proxyUsernameTemplate || "").trim();
    if (payload.proxyBudget !== undefined) settings.proxyBudget = Math.max(0, parseInt(payload.proxyBudget, 10) || 0);
    if (payload.proxyCooldownMin !== undefined) settings.proxyCooldownMin = Math.max(1, parseInt(payload.proxyCooldownMin, 10) || 120);
    if (payload.clearCookiesOnRotate !== undefined) settings.clearCookiesOnRotate = !!payload.clearCookiesOnRotate;
    if (payload.rotateOnCaptcha !== undefined) settings.rotateOnCaptcha = !!payload.rotateOnCaptcha;
}

async function updateSessionProxies(payload) {
    const { sessionId, useProxies, proxyListStr } = payload;
    const lines = useProxies ? proxyLinesFromString(proxyListStr) : [];
    const validation = validateProxyLines(lines);

    const s = await updateSession(sessionId, session => {
        session.settings = session.settings || {};
        session.settings.useProxies = !!useProxies;
        session.settings.proxyList = lines;
        applyProxySettingsToObject(session.settings, payload);
    });
    if (!s) return { error: "Study not found" };

    await resetProxyState(sessionId);
    if (!useProxies && s.status !== "RUNNING" && s.status !== "PAUSED_CAPTCHA") await clearProxyConfig();

    logToSession(sessionId, `🛡️ Proxy settings updated. Active: ${!!useProxies}, usable entries: ${validation.valid}, invalid lines: ${validation.errors.length}`);
    validation.errors.forEach(e => logToSession(sessionId, `⚠️ Proxy line ignored (${e.error}): ${e.line}`, "WARN"));
    broadcastSessionStatus(sessionId);
    return validation;
}

async function updateSessionBehavior(payload) {
    const { sessionId } = payload;
    let webhookWarning = null;
    const s = await updateSession(sessionId, session => {
        session.settings = session.settings || {};
        const st = session.settings;
        st.behavior = Object.assign({}, DEFAULT_BEHAVIOR, st.behavior || {});
        const b = payload.behavior || {};
        ["humanPacing", "humanize", "typos", "shuffle", "typedSearch", "trustedInput"].forEach(k => { if (b[k] !== undefined) st.behavior[k] = !!b[k]; });
        ["breakEvery", "breakMinSec", "breakMaxSec"].forEach(k => { if (b[k] !== undefined) st.behavior[k] = Math.max(0, parseInt(b[k], 10) || 0); });
        if (payload.webhookUrl !== undefined) {
            const u = (payload.webhookUrl || "").trim();
            if (u && !/^https?:\/\/[^\s]+$/i.test(u)) { webhookWarning = "Webhook URL must start with http:// or https://"; st.webhookUrl = ""; }
            else st.webhookUrl = u;
        }
        applyRepeatSettings(st, payload);
        if (payload.maxCaptchaRounds !== undefined) st.maxCaptchaRounds = Math.max(1, parseInt(payload.maxCaptchaRounds, 10) || 10);
        if (session.status === "DONE") {
            session.nextRunAt = nextRepeatRun(Date.now(), getSettings(session));
            session.repeatDue = null;
            session.repeatRemindAt = null;
        }
    });
    if (!s) return { error: "Study not found" };
    logToSession(sessionId, "⚙️ Behavior & unattended settings updated.");
    broadcastSessionStatus(sessionId);
    return { ok: true, warning: webhookWarning };
}

async function runProxyTest(payload) {
    const all = await getAllSessions();
    if (all.some(x => x.status === "RUNNING")) return { error: "A study is currently running. Pause it before testing proxies (the proxy setting is shared by the whole browser)." };
    const lines = proxyLinesFromString(payload.proxyListStr);
    const settings = {
        proxyList: lines,
        proxyMode: payload.proxyMode === "gateway" ? "gateway" : "list",
        proxyUsernameTemplate: (payload.proxyUsernameTemplate || "").trim(),
        webhookUrl: payload.webhookUrl || ""
    };
    const id = payload.sessionId || "__test__";
    const r = await testProxies({ sessionId: id, settings });
    if (id === "__test__") await resetProxyState(id);
    return r;
}

async function createNewSession(payload) {
    const { name, queries, configs, resultsLimit, limitType, delays, saveSerp, serpLimit, useProxies } = payload;
    const lines = useProxies ? proxyLinesFromString(payload.proxyListStr) : [];

    const id = "sess_" + Date.now();
    const tasks = queries.flatMap(q => configs.map(conf => ({
        term: q, config: conf, status: "OPEN", pages: [], totalOrganic: 0, retryCount: 0
    })));

    const settings = { saveSerp: !!saveSerp, useProxies: !!useProxies && lines.length > 0, proxyList: lines };
    if (serpLimit) settings.serpLimit = parseInt(serpLimit, 10) || 100;
    applyProxySettingsToObject(settings, payload);
    settings.behavior = Object.assign({}, DEFAULT_BEHAVIOR, payload.behavior || {});
    if (payload.webhookUrl && /^https?:\/\/\S+$/i.test(payload.webhookUrl.trim())) settings.webhookUrl = payload.webhookUrl.trim();
    applyRepeatSettings(settings, payload);
    if (payload.maxCaptchaRounds) settings.maxCaptchaRounds = Math.max(1, parseInt(payload.maxCaptchaRounds, 10) || 10);

    const session = {
        id, name, status: "OPEN", tasks, currentIndex: 0, globalCount: resultsLimit,
        limitType: limitType || "RESULTS",
        delays, settings, originalConfigs: configs, originalQueries: queries,
        baseName: name, runNumber: 1, metrics: ensureMetrics()
    };

    await saveSession(session);
    chrome.runtime.sendMessage({ type: "SESSION_CREATED", payload: { sessionId: id } }).catch(() => { });
    return { sessionId: id, proxy: validateProxyLines(lines) };
}

async function startSession(id) {
    const s = await getSession(id);
    if (!s) return;
    cleanupCaptchaHandling(id);
    if (s.captchaTabId) await closeTab(s.captchaTabId);
    await updateSession(id, x => { x.captchaRounds = 0; x.retryAt = null; x.captchaTabId = null; x.nextRunAt = null; });
    await requestRun(id);
}

async function pauseSession(id) {
    cleanupCaptchaHandling(id);
    const s = await updateSession(id, x => { x.status = "PAUSED"; x.retryAt = null; });
    if (!s) return;
    logToSession(id, "⏸️ PAUSE: Scraper received interrupt signal.");
    broadcastSessionStatus(id);
    if (!runners.has(id)) await releaseProxyIfIdle();
    await startNextQueued();
}

async function deleteSession(id) {
    cleanupCaptchaHandling(id);
    const s0 = await getSession(id);
    if (s0 && s0.captchaTabId) await closeTab(s0.captchaTabId);
    await closeRunWindow(id);
    clearRepeatNotification(id);
    if (!db) await initDB();
    try { await ratDeleteSessionData(db, id); }
    catch (e) { console.error("Deleting the study failed", e); }
    await resetProxyState(id);
    await releaseProxyIfIdle();
    broadcastSessionList();
}

async function finishSession(sessionId) {
    let nextRunAt = null;
    const s = await updateSession(sessionId, x => {
        x.status = "DONE";
        const st = getSettings(x);
        x.nextRunAt = nextRepeatRun(Date.now(), st);
        nextRunAt = x.nextRunAt;
    });
    logToSession(sessionId, "🏁 FINISHED: Study completed.");
    await closeRunWindow(sessionId);
    if (nextRunAt) logToSession(sessionId, `🔁 Next run scheduled for ${new Date(nextRunAt).toLocaleString()}.`);
    broadcastSessionStatus(sessionId);
    if (s) {
        const m = ensureMetrics(s.metrics);
        await notify(sessionId, "finished", `Finished. Tasks done: ${m.tasksDone}/${s.tasks.length}, failed: ${m.tasksFailed}, captchas: ${m.captchas}.`);
    }
}

// --- repeat runs that ask first (2.10.0) ---------------------------------------------------------------------

/** A finished study whose next run is due: start it (automatic and on time) or ask the researcher once. */
async function handleDueRepeat(s, now) {
    const st = getSettings(s);
    const decision = repeatDecision(now, s, st);
    if (decision === "start") { await spawnNextRun(s, { startedBy: "schedule" }); return; }
    if (decision !== "ask") return;
    const remindOver = s.repeatRemindAt && s.repeatRemindAt <= now;
    if (s.repeatDue && !remindOver) return;                      // asked already, waiting for the researcher
    const n = nextRunNumbers(s, st);
    const text = ratRepeatDueText(s.name, n.run, n.of, s.nextRunAt, now);
    await updateSession(s.id, x => { x.repeatDue = x.repeatDue || { plannedAt: x.nextRunAt }; x.repeatRemindAt = null; });
    if (!s.repeatDue) logToSession(s.id, `⏰ ${text} Waiting for you to start it (side panel).`);
    showRepeatNotification(s.id, text);
    await notify(s.id, "attention", `${text} Start it in the extension's side panel.`, 10 * 60000);
    broadcastSessionList();
}

function showRepeatNotification(sessionId, text) {
    try {
        chrome.notifications.create(`rat-repeat:${sessionId}`, {
            type: "basic", iconUrl: "images/icon128.png", title: "RAT: a repeat run is due", message: text,
            buttons: [{ title: "Start now" }, { title: "Remind me in 15 min" }], requireInteraction: true
        });
    } catch (e) { /* no notifications: the side panel and the badge still show it */ }
}

function clearRepeatNotification(sessionId) {
    try { chrome.notifications.clear(`rat-repeat:${sessionId}`); } catch (e) { }
}

/** The number of due repeat runs on the extension's icon (empty: none). */
async function updateRepeatBadge() {
    const due = (await getAllSessions()).filter(s => s.repeatDue && s.status === "DONE" && s.nextRunAt).length;
    try {
        await chrome.action.setBadgeText({ text: due ? String(due) : "" });
        if (due) await chrome.action.setBadgeBackgroundColor({ color: "#d9480f" });
    } catch (e) { }
}

async function startDueRepeat(sessionId, startedBy) {
    const s = await getSession(sessionId);
    if (!s || s.status !== "DONE" || !s.nextRunAt) return { error: "No repeat run is due for this study." };
    await spawnNextRun(s, { startedBy });
    await updateRepeatBadge();
    return { started: true };
}

async function skipDueRepeat(sessionId) {
    const now = Date.now();
    let planned = null, next = null, run = null;
    const s = await updateSession(sessionId, x => {
        if (x.status !== "DONE" || !x.nextRunAt) return;
        planned = x.nextRunAt;
        run = nextRunNumbers(x, getSettings(x)).run;
        x.settings = x.settings || {};
        x.settings.repeatTimes = Math.max(0, (getSettings(x).repeatTimes || 0) - 1);
        x.runNumber = (x.runNumber || 1) + 1;                 // the skipped run keeps its number
        x.nextRunAt = nextRepeatRun(now, getSettings(x));
        x.repeatDue = null;
        x.repeatRemindAt = null;
        next = x.nextRunAt;
    });
    if (!s || planned === null) return { error: "No repeat run is due for this study." };
    const p = d => new Date(d).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    logToSession(sessionId, `⏭️ Run ${run} skipped (planned ${p(planned)}).` + (next ? ` Next run: ${p(next)}.` : " No more runs."));
    clearRepeatNotification(sessionId);
    broadcastSessionList();
    broadcastSessionStatus(sessionId);
    await updateRepeatBadge();
    return { skipped: true, nextRunAt: next };
}

async function remindDueRepeat(sessionId, minutes = 15) {
    const s = await updateSession(sessionId, x => { x.repeatRemindAt = Date.now() + minutes * 60000; });
    if (!s) return { error: "Study not found" };
    clearRepeatNotification(sessionId);
    logToSession(sessionId, `⏰ Reminder in ${minutes} min.`);
    broadcastSessionList();
    return { remindAt: s.repeatRemindAt };
}

chrome.notifications && chrome.notifications.onButtonClicked.addListener((id, button) => {
    if (!id.startsWith("rat-repeat:")) return;
    const sessionId = id.slice("rat-repeat:".length);
    if (button === 0) startDueRepeat(sessionId, "user");
    else remindDueRepeat(sessionId, 15);
});

// --- a window of its own for the runs ------------------------------------------------------------------------
// The tabs of a run open in a window of their own, not among the researcher's tabs: a run clicks, scrolls and
// may show the debugger bar (phone versions); in its own window it does not get in the way of other work.

const runWindows = new Map();       // session id -> window id (also kept in the session: service-worker restarts)

async function runWindowFor(sessionId) {
    let id = runWindows.get(sessionId);
    if (id === undefined) { const s = await getSession(sessionId); id = s && s.runWindowId; }
    if (id !== undefined && id !== null) {
        try { await chrome.windows.get(id); runWindows.set(sessionId, id); return id; } catch (e) { /* closed */ }
    }
    const w = await chrome.windows.create({ url: "about:blank", focused: true, state: "normal" });
    runWindows.set(sessionId, w.id);
    await updateSession(sessionId, s => { s.runWindowId = w.id; });
    return w.id;
}

async function closeRunWindow(sessionId) {
    let id = runWindows.get(sessionId);
    if (id === undefined) { const s = await getSession(sessionId); id = s && s.runWindowId; }
    runWindows.delete(sessionId);
    if (id === undefined || id === null) return;
    try { await chrome.windows.remove(id); } catch (e) { /* closed by the researcher */ }
    await updateSession(sessionId, s => { s.runWindowId = null; });
}

async function spawnNextRun(old, opts = {}) {
    const plannedAt = old.nextRunAt;
    const startedBy = opts.startedBy || "schedule";
    await updateSession(old.id, s => { s.nextRunAt = null; s.repeatDue = null; s.repeatRemindAt = null; });
    clearRepeatNotification(old.id);
    const st = getSettings(old);
    if (nextRepeatRun(Date.now(), st) === null) return;

    const runNo = (old.runNumber || 1) + 1;
    const base = old.baseName || old.name.replace(/ \(run \d+\)$/, "");
    const id = "sess_" + Date.now();
    const settings = JSON.parse(JSON.stringify(old.settings || {}));
    settings.repeatTimes = st.repeatTimes - 1;

    const session = {
        id, name: `${base} (run ${runNo})`, baseName: base, runNumber: runNo, status: "OPEN",
        tasks: old.tasks.filter(t => t.status !== "CANCELLED").map(t => ({ term: t.term, config: t.config, status: "OPEN", pages: [], totalOrganic: 0, retryCount: 0 })),
        currentIndex: 0, globalCount: old.globalCount, limitType: old.limitType, delays: old.delays, settings,
        originalConfigs: old.originalConfigs, originalQueries: old.originalQueries, metrics: ensureMetrics(),
        // planned and actual start, for the methods record (export_manifest.json "collection.run")
        runInfo: { number: runNo, plannedStart: plannedAt || null, startedAt: Date.now(), startedBy }
    };
    await saveSession(session);
    const hm = d => new Date(d).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const late = plannedAt ? Date.now() - plannedAt : 0;
    logToSession(id, `🔁 Run ${runNo} of "${session.baseName}" started at ${hm(Date.now())}` +
        (plannedAt ? ` (planned ${hm(plannedAt)}${late >= 60000 ? `, ${ratFormatLateness(late)} late` : ""}` : " (") +
        `; started ${startedBy === "user" ? "by you" : "by the schedule"}).`);
    logToSession(old.id, `🔁 Next run created: "${session.name}".`);
    chrome.runtime.sendMessage({ type: "SESSION_CREATED", payload: { sessionId: id } }).catch(() => { });
    broadcastSessionList();
    await requestRun(id);
}

// --- 10. SCRAPER CORE ---
function pickNextTaskIndex(session, settings) {
    const open = session.tasks.map((t, i) => ({ t, i })).filter(x => x.t.status === "OPEN");
    if (open.length === 0) return -1;
    const partial = open.find(x => x.t.pages.length > 0);
    if (partial) return partial.i;
    if (settings.behavior.shuffle) return open[rndInt(0, open.length - 1)].i;
    return open[0].i;
}

/**
 * The value of the country or language parameter in the search engine's URL. The studies keep the same codes for
 * every engine ("de", "gb"); an engine whose URL needs other values maps them in request.paramValues (DuckDuckGo:
 * country "de" -> kl=de-de, "gb" -> uk-en, language "de" -> kad=de_DE). Other codes (e.g. studies made before 2.10.1
 * with "de-de") are used as they are.
 */
function engineParamValue(engineConfig, kind, code) {
    const map = engineConfig && engineConfig.request && engineConfig.request.paramValues && engineConfig.request.paramValues[kind];
    return (map && Object.prototype.hasOwnProperty.call(map, code)) ? map[code] : code;
}

function buildHomeUrl(taskConfig, engineConfig) {
    const typing = engineConfig.typing;
    const u = new URL(typing.homeUrl.replace("{domain}", taskConfig.domain || ""));
    const p = engineConfig.request.params || {};
    if (typing.homeParams !== false) {
        if (p.country && taskConfig.countryCode) u.searchParams.set(p.country, engineParamValue(engineConfig, "country", taskConfig.countryCode));
        if (p.language && taskConfig.langCode) u.searchParams.set(p.language, engineParamValue(engineConfig, "language", taskConfig.langCode));
    }
    return u.toString();
}

function typedSearchAllowed(settings, task, engineConfig, resumed) {
    if (!settings.behavior.typedSearch || resumed) return false;
    if (!engineConfig.typing || !engineConfig.typing.homeUrl) return false;
    const feat = engineConfig.request && engineConfig.request.features;
    if (feat && feat.requiresUuleEncoding && task.config.location) return false;
    return true;
}

/** Network-level failure (proxy dead, DNS, timeout) as opposed to a scraping problem. */
function isNetworkError(e) { return !!(e && e.message && e.message.startsWith("NETWORK:")); }

async function assertTabLoaded(tabId) {
    const t = await chrome.tabs.get(tabId).catch(() => null);
    if (!t) throw new Error("Tab was closed");
    if ((t.url || "").startsWith("chrome-error://")) throw new Error("NETWORK: browser error page (proxy/connection failed)");
    return t;
}

async function processNextTask(sessionId) {
    const session = await getSession(sessionId);
    if (!session || session.status !== "RUNNING") return "stop";
    const settings = getSettings(session);
    const log = (m, l) => logToSession(sessionId, m, l);

    const idx = pickNextTaskIndex(session, settings);
    if (idx === -1) { await finishSession(sessionId); return "stop"; }

    if (session.activeTabId) { await closeTab(session.activeTabId); }
    await updateSession(sessionId, s => { s.currentIndex = idx; s.activeTabId = null; });

    const task = session.tasks[idx];
    const engineConfig = await getEngine(task.config.engineId);
    if (!engineConfig) {
        log(`❌ ERROR: Plugin for '${task.config.engineId}' not found!`, "ERROR");
        task.status = "FAILED";
        await persistTask(sessionId, idx, task);
        return "continue";
    }

    // --- proxy for this task ---
    const proxyEntries = settings.useProxies ? parseProxyList(settings.proxyList).entries : [];
    if (proxyEntries.length > 0) {
        const cookieDomains = await sessionCookieDomains(session);
        if (await proxyBudgetExceeded(sessionId, settings)) {
            const r = await proxyRotate({ sessionId, settings, reason: "budget", log, cookieDomains });
            if (r.rotated) await updateSession(sessionId, s => { const m = s.metrics = ensureMetrics(s.metrics); m.rotations++; });
            else await proxyEnsureApplied({ sessionId, settings, log, cookieDomains });
        } else {
            const ok = await proxyEnsureApplied({ sessionId, settings, log, cookieDomains });
            if (!ok) {
                const wait = Math.max(5, await proxyMinutesUntilAvailable(sessionId, settings));
                await enterWaitMode(sessionId, null, wait, "All proxies are cooling down.");
                return "stop";
            }
        }
    } else if (await proxyIsActive()) {
        await clearProxyConfig();
    }

    // --- where to start ---
    const firstUrl = buildSearchUrl(task.term, task.config, engineConfig);
    let startUrl = firstUrl;
    let resumed = false;
    if (task.pages.length > 0) {
        if (task.resume && task.resume.page === task.pages.length + 1 && task.resume.url && task.resume.url !== firstUrl) {
            startUrl = task.resume.url;
            resumed = true;
            log(`↪️ RESUME: Continuing "${task.term}" at page ${task.pages.length + 1}.`);
        } else {
            log(`↪️ RESUME: No page link stored. Restarting "${task.term}" from page 1.`, "WARN");
            task.pages = [];
            task.totalOrganic = 0;
        }
    }

    let collectedOrganic = task.totalOrganic || 0;
    let currentPage = task.pages.length + 1;
    const existingUrls = new Set();
    if (task.pages.length > 0) {
        const kept = new Set(task.pages.map(p => p.pageNumber));
        (await ratGetTaskPages(db, sessionId, idx)).filter(p => kept.has(p.pageNumber))
            .forEach(p => ((p.results && p.results.organic) || []).forEach(r => existingUrls.add(r.url)));
    }

    const useTyped = typedSearchAllowed(settings, task, engineConfig, resumed);
    log(`🚀 TASK START: "${task.term}" using ${engineConfig.engine.name} (${taskDevice(task.config) === "mobile" ? "📱 phone" : "💻 desktop"})${useTyped ? " (typed search)" : ""} | RAT extension v${chrome.runtime.getManifest().version}`);
    broadcastSessionStatus(sessionId);

    let tabId = null;
    let outcome = "continue";
    const localeState = { tried: new Set() };
    try {
        const entryUrl = useTyped ? buildHomeUrl(task.config, engineConfig) : startUrl;
        log(`🔗 INITIALIZING: ${entryUrl}`);

        const phone = engineDevice(engineConfig);
        const windowId = await runWindowFor(sessionId);
        const tab = await new Promise(r => chrome.tabs.create({ windowId, url: phone ? "about:blank" : entryUrl, active: true }, r));
        // the search tab never makes a sound (video results and previews start by themselves, e.g. for "iphone")
        try { await chrome.tabs.update(tab.id, { muted: true }); } catch (e) { /* tab already gone */ }
        tabId = tab.id;
        await updateSession(sessionId, s => { s.activeTabId = tabId; });
        if (phone) {
            // before the first request: the search engine must see a phone from the start
            await emulatePhone(tabId, phone, task.config);
            await applySettingsCookie(tabId, engineConfig, task.config);
            log(`📱 PHONE: ${phone.model || "phone"}, ${phone.width || 412} px wide${acceptLanguageFor(task.config) ? ", language " + acceptLanguageFor(task.config).split(",")[0] : ""}.`);
            await chrome.tabs.update(tabId, { url: entryUrl });
        }

        if (useTyped) {
            const ok = await typedSearch(tabId, task, engineConfig, settings, log);
            if (!ok) {
                log("⚠️ Typed search did not reach a results page. Falling back to a direct URL.", "WARN");
                await chrome.tabs.update(tabId, { url: firstUrl });
            }
        }

        while (true) {
            const fresh = await getSession(sessionId);
            if (!fresh || fresh.status !== "RUNNING") { outcome = "paused"; break; }
            const limitMode = fresh.limitType || "RESULTS";
            const goal = fresh.globalCount;
            const more = limitMode === "PAGES" ? currentPage <= goal : collectedOrganic < goal;
            if (!more || currentPage > MAX_PAGES) break;

            log(`🌐 LOADING: Waiting for Page ${currentPage}...`);
            await waitForTabSmart(tabId);
            let loaded = await assertTabLoaded(tabId);
            if (await isPaused(sessionId)) { outcome = "paused"; break; }
            if (await enforceLocale(tabId, task, engineConfig, log, localeState)) loaded = await assertTabLoaded(tabId);

            try {
                await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
            } catch (e) {
                await assertTabLoaded(tabId);
                throw e;
            }
            await sleep(pacedDelay(1800, 4200, settings.behavior.humanPacing));

            const preCheck = await sendToTab(tabId, { action: "CHECK_CAPTCHA", payload: { config: engineConfig } }, 15000);
            if (preCheck && preCheck.isCaptcha) {
                await persistTask(sessionId, idx, task);
                outcome = (await handleCaptchaEvent(sessionId, tabId, { idx })) === "rotated" ? "fast" : "stop";
                return outcome;
            }

            if (engineDevice(engineConfig) && !(await tabIsPhone(tabId))) {
                throw new Error("The phone view ended because Chrome's bar \"RAT started debugging this browser\" was closed. "
                    + "The page was not saved; start the study again and leave that bar open.");
            }

            log(`📜 BEHAVIOR: Executing human logic (Page ${currentPage})...`);
            await preparePage(tabId, engineConfig, settings, log);
            await sleep(pacedDelay(2000, 5000, settings.behavior.humanPacing));
            if (await isPaused(sessionId)) { outcome = "paused"; break; }
            await waitForAiAnswer(tabId, engineConfig, log);

            const serpLimit = settings.serpLimit || 100;
            const shouldSaveSerp = (settings.saveSerp || settings.saveScreenshots || settings.saveHtml) && (task.pages.length < serpLimit);

            let screenshotData = null;
            if (shouldSaveSerp) {
                if (engineConfig.request && engineConfig.request.features && engineConfig.request.features.disableScreenshots) {
                    log(`⚠️ SKIPPING SCREENSHOT: ${engineConfig.engine.name} is incompatible with full-page captures due to Chrome memory limits.`, "WARN");
                } else {
                    log("📸 CAPTURING: Full page screenshot...");
                    try { screenshotData = await captureFullPage(tabId, engineConfig); }
                    catch (e) { log(`⚠️ SCREENSHOT FAILED: ${e && e.message || e}`); }
                }
            }
            if (await isPaused(sessionId)) { outcome = "paused"; break; }

            log("🔍 SCRAPING: Extracting data using plugin rules...");
            const response = await sendToTab(tabId, { action: "SCRAPE_SERP", payload: { startRank: collectedOrganic, config: engineConfig } }, 90000);

            if (response && response.isCaptcha) {
                await persistTask(sessionId, idx, task);
                outcome = (await handleCaptchaEvent(sessionId, tabId, { idx })) === "rotated" ? "fast" : "stop";
                return outcome;
            }
            if (response && response.error) throw new Error("Scrape failed in content script: " + String(response.error).split("\n")[0]);
            if (!response || !response.data) throw new Error("Scrape failed (Content Script did not return data).");

            const data = response.data;

            // Search-engine redirect links (e.g. Google /goto?url=...) -> real target URLs,
            // before duplicates are detected. Configured per engine (features.resolveRedirects).
            const redirectPatterns = (engineConfig.request && engineConfig.request.features &&
                engineConfig.request.features.resolveRedirects) || [];
            if (redirectPatterns.length) {
                const r = await ratResolveRedirectsInResults(data, redirectPatterns);
                if (!r.total) log("🔗 REDIRECTS: no search-engine redirect links on this page");
                else if (r.resolved === r.total) log(`🔗 REDIRECTS: ${r.resolved}/${r.total} result links resolved to their target URL`);
                else log(`⚠️ REDIRECTS: only ${r.resolved}/${r.total} result links resolved; the others keep the search-engine link`);
            }

            // Duplicates (already on an earlier page, or twice in the same list) are dropped.
            const firstOccurrences = list => {
                const seenOnPage = new Set();
                return (list || []).filter(r => {
                    if (existingUrls.has(r.url) || seenOnPage.has(r.url)) return false;
                    seenOnPage.add(r.url);
                    return true;
                });
            };
            const newOrganic = firstOccurrences(data.organic);
            const newImages = firstOccurrences(data.images);
            const newVideos = firstOccurrences(data.videos);
            newOrganic.forEach(r => existingUrls.add(r.url));
            newImages.forEach(r => existingUrls.add(r.url));
            newVideos.forEach(r => existingUrls.add(r.url));

            // The result quota counts the main results (organic, or images on image searches).
            // Video boxes on a captured page are always kept in full: otherwise a video box
            // in position 3 would be dropped just because ten organic results follow it.
            // Only where videos ARE the main results (no organic/images, e.g. YouTube) they count.
            const videosAreMain = newOrganic.length === 0 && newImages.length === 0;
            let finalOrganicForPage = newOrganic, finalImagesForPage = newImages, finalVideosForPage = newVideos;
            if (limitMode === "RESULTS") {
                const remainingQuota = goal - collectedOrganic;
                finalOrganicForPage = newOrganic.slice(0, Math.max(0, remainingQuota));
                finalImagesForPage = newImages.slice(0, Math.max(0, remainingQuota - finalOrganicForPage.length));
                if (videosAreMain) finalVideosForPage = newVideos.slice(0, Math.max(0, remainingQuota));
            }
            // Ranks are numbered here, after duplicates were dropped, so that every result
            // type runs 1, 2, 3, ... without gaps across all pages of the task.
            data.organic = ratRenumber(finalOrganicForPage, ratCountOnEarlierPages(task.pages, "organic"));
            data.images = ratRenumber(finalImagesForPage, ratCountOnEarlierPages(task.pages, "images"));
            data.videos = ratRenumber(finalVideosForPage, ratCountOnEarlierPages(task.pages, "videos"));
            data.ads = ratRenumber(data.ads, ratCountOnEarlierPages(task.pages, "ads"));

            const aiFound = (data.ai_overview && data.ai_overview.found) ? "YES" : "NO";
            const aiSegs = (data.ai_overview && data.ai_overview.segments) ? data.ai_overview.segments.length : 0;
            const adsCount = data.ads ? data.ads.length : 0;
            const countedNew = finalOrganicForPage.length + finalImagesForPage.length + (videosAreMain ? finalVideosForPage.length : 0);
            const totalNew = finalOrganicForPage.length + finalImagesForPage.length + finalVideosForPage.length;

            log(`📊 P${currentPage}: AI: ${aiFound} (${aiSegs} Segs) | Ads: ${adsCount} | Img: ${finalImagesForPage.length} | Vid: ${finalVideosForPage.length} | Org: ${finalOrganicForPage.length} | New: ${totalNew}`);

            await savePageContent(sessionId, idx, currentPage, { html: shouldSaveSerp ? response.html_content : null, screenshot: screenshotData }, data);
            task.pages.push(ratPageSummary(currentPage, data));
            collectedOrganic += countedNew;
            task.totalOrganic = collectedOrganic;
            task.resume = null;
            await persistTask(sessionId, idx, task);

            const stats = await recordPageMetrics(sessionId, task, currentPage, totalNew, aiFound === "YES", adsCount);
            if (proxyEntries.length > 0) await proxyCountRequest(sessionId, settings);
            if (stats.zeroStreak >= 3) {
                await pauseForAttention(sessionId, `${stats.zeroStreak} searches in a row returned no results. The page layout may have changed (selectors broken) or the IP is being served empty pages. Check the engine and the SERP manually.`);
                outcome = "stop";
                return outcome;
            }

            if (limitMode === "RESULTS" && collectedOrganic >= goal) { log(`✅ TARGET MET: Collected ${collectedOrganic} results.`); break; }
            if (limitMode === "PAGES" && currentPage >= goal) { log(`✅ TARGET MET: Scraped ${goal} pages.`); break; }
            if (await isPaused(sessionId)) { outcome = "paused"; break; }

            const nav = await goToNextPage(tabId, engineConfig, settings, task, idx, currentPage, sessionId);
            if (nav && nav.isCaptcha) {
                await persistTask(sessionId, idx, task);
                outcome = (await handleCaptchaEvent(sessionId, tabId, { idx })) === "rotated" ? "fast" : "stop";
                return outcome;
            }
            if (!nav || !nav.success) { log("⏹️ END: No more search pages or selector failed."); break; }

            currentPage++;
            const cur = await getSession(sessionId);
            const d = (cur && cur.delays) || session.delays;
            const wait = pacedDelay(d.min, d.max, settings.behavior.humanPacing);
            log(`😴 IDLE: Random wait ${Math.round(wait / 1000)}s...`);
            if (!(await sleepWhileRunning(sessionId, wait))) { outcome = "paused"; break; }
        }

        const finalCheck = await getSession(sessionId);
        if (outcome === "continue" && finalCheck && finalCheck.status === "RUNNING") {
            task.status = "DONE";
            task.resume = null;
            await persistTask(sessionId, idx, task);
            await updateSession(sessionId, s => {
                const m = s.metrics = ensureMetrics(s.metrics);
                m.tasksDone++; m.tasksSinceBreak++; m.failStreak = 0;
            });
            log(`✔️ TASK COMPLETED: "${task.term}"`);
        } else if (outcome === "paused") {
            await persistTask(sessionId, idx, task);
            outcome = "stop";
        }
    } catch (error) {
        log(`❌ ERROR: ${error.message}`, "ERROR");
        outcome = (await handleTaskError(sessionId, idx, task, error, settings, log)) || "continue";
    } finally {
        const check = await getSession(sessionId);
        if (tabId && (!check || check.status !== "PAUSED_CAPTCHA")) await closeTab(tabId);
        if (check && check.activeTabId === tabId) await updateSession(sessionId, s => { s.activeTabId = null; });
    }
    return outcome;
}

async function handleTaskError(sessionId, idx, task, error, settings, log) {
    if (await isPaused(sessionId)) { await persistTask(sessionId, idx, task); return "stop"; }

    const network = isNetworkError(error);
    task.retryCount = (task.retryCount || 0) + 1;
    const maxRetries = network && settings.useProxies ? 6 : 3;
    let status = "continue";

    if (network && settings.useProxies && parseProxyList(settings.proxyList).entries.length > 0) {
        const s = await getSession(sessionId);
        const r = await proxyRotate({ sessionId, settings, reason: "network_error", log, cookieDomains: s ? await sessionCookieDomains(s) : [] });
        if (r.rotated) await updateSession(sessionId, x => { const m = x.metrics = ensureMetrics(x.metrics); m.rotations++; });
        else if (r.exhausted) {
            await persistTask(sessionId, idx, task);
            await enterWaitMode(sessionId, null, 15, "All proxies failed or are cooling down.");
            return "stop";
        }
    }

    if (task.retryCount > maxRetries) {
        task.status = "FAILED";
        log(`💀 FAILED: Abandoning after ${maxRetries} retries. Error: ${error.message}`, "ERROR");
        let streak = 0;
        await updateSession(sessionId, s => { const m = s.metrics = ensureMetrics(s.metrics); m.tasksFailed++; m.failStreak++; streak = m.failStreak; });
        await persistTask(sessionId, idx, task);
        if (streak >= 5) {
            await pauseForAttention(sessionId, `${streak} tasks failed in a row. Last error: ${error.message}`);
            return "stop";
        }
    } else {
        log(`⚠️ RETRY ${task.retryCount}/${maxRetries} shortly... Reason: ${error.message}`, "WARN");
        task.status = "OPEN";
        await persistTask(sessionId, idx, task);
        if (!(await sleepWhileRunning(sessionId, 5000 * task.retryCount))) status = "stop";
    }
    return status;
}

async function recordPageMetrics(sessionId, task, pageNum, total, hasAi, adsCount) {
    let result = null;
    await updateSession(sessionId, s => {
        const m = s.metrics = ensureMetrics(s.metrics);
        const key = variantKey(task.config);
        const v = m.byVariant[key] || (m.byVariant[key] = { pages: 0, results: 0, zeroPages: 0, captchas: 0, ai: 0, ads: 0 });
        m.pages++; m.results += total;
        v.pages++; v.results += total; v.ai += hasAi ? 1 : 0; v.ads += adsCount;
        if (total === 0) { m.zeroPages++; v.zeroPages++; }
        if (pageNum === 1) m.zeroStreak = total === 0 ? m.zeroStreak + 1 : 0;
        s.captchaRounds = 0;
        result = { zeroStreak: m.zeroStreak };
    });
    return result || { zeroStreak: 0 };
}

// --- 11. BROWSER INTERACTION ---
// Errors that mean the page no longer has our content script (it was replaced after injection).
const NO_RECEIVER_RE = /Receiving end does not exist|message port closed|back\/forward cache/i;
// Messages that change the page are never sent twice: "message port closed" can also mean that the page went
// on to the next one (NAVIGATE_NEXT) or closed a view; repeating it would skip a results page.
const NO_RETRY_ACTIONS = new Set(["NAVIGATE_NEXT", "CLOSE_VIEW"]);

async function sendToTab(tabId, msg, ms = 60000) {
    const once = () => Promise.race([
        chrome.tabs.sendMessage(tabId, msg).then(r => ({ r }), e => ({ e })),
        new Promise(res => setTimeout(() => res({ timeout: true }), ms))
    ]);
    let out = await once();
    // Some engines reload the results page on their own after it has loaded
    // (e.g. Bing appends "&rdr=1&rdrig=..." via a client-side reload), which wipes the
    // injected content script. Wait for the new page, re-inject and retry once.
    if (out.e && !NO_RETRY_ACTIONS.has(msg && msg.action) && NO_RECEIVER_RE.test(String((out.e && out.e.message) || out.e))) {
        try {
            await waitForTabSmart(tabId, 30000);
            await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
            out = await once();
        } catch (e) {
            return null;
        }
    }
    return out.r === undefined ? null : out.r;
}

function waitForTabSmart(tabId, timeoutMs = 60000) {
    return new Promise((resolve, reject) => {
        let done = false;
        const finish = (err) => {
            if (done) return;
            done = true;
            clearTimeout(timer);
            chrome.tabs.onUpdated.removeListener(l);
            err ? reject(err) : resolve();
        };
        const l = (id, chg) => { if (id === tabId && chg.status === "complete") finish(); };
        const timer = setTimeout(() => finish(new Error("NETWORK: page load timeout")), timeoutMs);
        chrome.tabs.onUpdated.addListener(l);
        chrome.tabs.get(tabId, (t) => {
            if (chrome.runtime.lastError || !t) return finish(new Error("Tab was closed"));
            if (t.status === "complete") finish();
        });
    });
}

async function waitForUrlChange(tabId, beforeUrl, timeoutMs) {
    const t0 = Date.now();
    while (Date.now() - t0 < timeoutMs) {
        const t = await chrome.tabs.get(tabId).catch(() => null);
        if (!t) return false;
        if (t.url && t.url !== beforeUrl && t.status === "complete") return true;
        await sleep(250);
    }
    return false;
}

function getParamCI(u, key) {
    const k = key.toLowerCase();
    for (const [name, v] of u.searchParams) if (name.toLowerCase() === k) return v;
    return null;
}

/**
 * Makes sure the open results page carries the configured country/language parameters. Typed search, redirects
 * and the engines' own next-page links can drop them. Corrects the URL at most once per parameter and task.
 */
const localeDropped = new Set();

async function enforceLocale(tabId, task, engineConfig, log, state) {
    const p = (engineConfig.request && engineConfig.request.params) || {};
    const t = await chrome.tabs.get(tabId).catch(() => null);
    if (!t || !t.url) return false;
    let u, base;
    try {
        u = new URL(t.url);
        base = new URL(engineConfig.request.baseUrl.replace("{domain}", task.config.domain || ""));
    } catch (e) { return false; }
    if (u.host !== base.host || u.pathname !== base.pathname) return false;
    const want = [];
    if (p.country && task.config.countryCode) want.push([p.country, engineParamValue(engineConfig, "country", task.config.countryCode)]);
    if (p.language && task.config.langCode) want.push([p.language, engineParamValue(engineConfig, "language", task.config.langCode)]);
    const changed = [];
    for (const [key, val] of want) {
        if (state.tried.has(key) || localeDropped.has(base.host + "|" + key)) continue;
        const cur = getParamCI(u, key);
        if (cur !== null && cur.toLowerCase() === val.toLowerCase()) continue;
        for (const name of Array.from(u.searchParams.keys())) if (name.toLowerCase() === key.toLowerCase()) u.searchParams.delete(name);
        u.searchParams.set(key, val);
        state.tried.add(key);
        changed.push(key);
        log(`🌍 Parameter "${key}" was ${cur === null ? "missing" : "\"" + cur + "\""} on the results page. Reloading with "${key}=${val}".`, "WARN");
    }
    if (!changed.length) return false;
    await chrome.tabs.update(tabId, { url: u.toString() });
    await sleep(800);
    await waitForTabSmart(tabId);
    const after = await chrome.tabs.get(tabId).catch(() => null);
    try {
        const au = new URL(after.url);
        for (const key of changed) {
            if (au.host === base.host && getParamCI(au, key) === null) {
                localeDropped.add(base.host + "|" + key);
                log(`🌍 ${base.host} removes "${key}" itself. Not correcting it again.`, "WARN");
            }
        }
    } catch (e) { }
    return true;
}

async function typedSearch(tabId, task, engineConfig, settings, log) {
    const typing = engineConfig.typing;
    try {
        await waitForTabSmart(tabId);
        await assertTabLoaded(tabId);
        await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
        await sleep(pacedDelay(1200, 3200, true));

        await withCdp(tabId, async () => {
            await dismissOverlays(tabId, engineConfig);
        }).catch(() => { });

        const selectors = typing.inputSelectors || [typing.inputSelector];
        const found = await sendToTab(tabId, { action: "GET_ELEMENT_RECT", payload: { selectors } }, 10000);
        if (!found || !found.found) { log("⚠️ Typed search: search box not found.", "WARN"); return false; }

        const before = (await chrome.tabs.get(tabId)).url;
        log("⌨️ Typed search: search box found, typing query...", "INFO");
        await withCdp(tabId, async () => {
            if (settings.behavior.humanize) await cdpWander(tabId, null);
            await cdpClickRect(tabId, found.rect);
            await sleep(rndInt(250, 700));
            await cdpTypeText(tabId, task.term, { typoChance: settings.behavior.typos ? 0.025 : 0 });
            await sleep(lognormalMs(650, 0.4, 300, 1800));
            await cdpPressSpecial(tabId, "Enter");
        });

        const ok = await waitForUrlChange(tabId, before, 25000);
        if (!ok) {
            const now = await chrome.tabs.get(tabId).catch(() => null);
            log(`⚠️ Typed search: no results page after pressing Enter (tab: ${now ? now.status + ", " + String(now.url).slice(0, 80) : "gone"}).`, "WARN");
            return false;
        }

        await sleep(1500);
        const after = (await chrome.tabs.get(tabId)).url || "";
        const p = engineConfig.request.params || {};
        const missing = [];
        try {
            const u = new URL(after);
            if (p.country && task.config.countryCode && !u.searchParams.has(p.country)) missing.push(p.country);
            if (p.language && task.config.langCode && !u.searchParams.has(p.language)) missing.push(p.language);
        } catch (e) { }
        if (missing.length) log(`⚠️ Typed search: results URL has no "${missing.join(", ")}" parameter. Results may not be localised as configured.`, "WARN");
        return true;
    } catch (e) {
        log(`⚠️ Typed search failed: ${e.message}`, "WARN");
        return false;
    }
}

/** Clicks the element returned by the last GET_CLICK_TARGET, but only if it is still uncovered and not a link. */
async function clickVerifiedTarget(tabId, log, label) {
    let v = null;
    for (let attempt = 0; attempt < 3; attempt++) {
        v = await sendToTab(tabId, { action: "VERIFY_TARGET" }, 5000);
        if ((v && v.ok) || (v && v.reason === "link")) break;
        await sleep(rndInt(500, 900));
    }
    if (!v || !v.ok) {
        if (log) log(`🖱️ ${label || "Click target"} skipped: ${v ? v.reason : "no answer from page"}`, "INFO");
        return false;
    }
    await cdpClickRect(tabId, v.rect);
    return true;
}

/** Same results page (host, path, tab type)? A different one means a click opened Images, Shopping etc. */
function sameSerp(a, b) {
    try {
        const x = new URL(a), y = new URL(b);
        return x.host === y.host && x.pathname === y.pathname && ["tbm", "udm"].every(k => x.searchParams.get(k) === y.searchParams.get(k));
    } catch (e) { return true; }
}

/** If a click navigated away from the results page, load the page again. Returns true when that happened. */
async function recoverIfLeft(tabId, expectedUrl, log) {
    const t = await chrome.tabs.get(tabId).catch(() => null);
    if (!t) return false;
    const now = t.pendingUrl || t.url || "";
    if (!now || sameSerp(now, expectedUrl)) return false;
    log(`⚠️ A click left the results page (now: ${now.slice(0, 90)}). Loading the results again.`, "WARN");
    await chrome.tabs.update(tabId, { url: expectedUrl });
    await sleep(800);
    await waitForTabSmart(tabId);
    await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
    return true;
}

async function dismissOverlays(tabId, engineConfig, guard, log) {
    for (const kind of ["consent", "popup"]) {
        for (let i = 0; i < 3; i++) {
            const t = await sendToTab(tabId, { action: "GET_CLICK_TARGET", payload: { config: engineConfig, kind } }, 10000);
            if (!t || !t.found) break;
            if (!(await clickVerifiedTarget(tabId, log, kind + " target"))) continue;
            if (log) log(`🖱️ ${kind} click`, "INFO");
            await sleep(rndInt(900, 1700));
            if (kind === "popup" && guard && await guard()) return;
        }
    }
}

/**
 * Page metrics, with the mouse moved to a point where a wheel scrolls the page (not over a map, a picture or a box
 * with its own scrolling: there the wheel zoomed Google's local map instead, local test 2026-11-27).
 * Returns the metrics with scrollable = false if no such point exists.
 */
async function metricsForWheel(tabId) {
    const m = await sendToTab(tabId, { action: "GET_METRICS", payload: { mouse: mousePos.get(tabId) || null } }, 5000);
    if (!m) return null;
    const p = m.wheelPoint, at = mousePos.get(tabId);
    if (p && (!at || at.x !== p.x || at.y !== p.y)) await cdpMouseMove(tabId, p);
    m.scrollable = !!p;
    return m;
}

/** Scroll by script (no wheel event) where no free point for the mouse exists. */
async function scriptScroll(tabId, px) {
    await cdpSend(tabId, "Runtime.evaluate", { expression: `window.scrollBy(0, ${Math.round(px)})` });
}

async function trustedScroll(tabId) {
    for (let step = 0; step < 14; step++) {
        const m = await metricsForWheel(tabId);
        if (!m || m.scrollY + m.innerHeight >= m.scrollHeight - 40) break;
        const px = rndInt(280, 650);
        if (m.scrollable) await cdpWheelScroll(tabId, px, 1);
        else await scriptScroll(tabId, px);
        await sleep(lognormalMs(450, 0.5, 150, 1800));
    }
    await sleep(rndInt(600, 1400));
    for (let i = 0; i < 10; i++) {
        const m = await metricsForWheel(tabId);
        if (!m || m.scrollY < 30) break;
        const px = Math.min(Math.ceil(m.scrollY), rndInt(500, 900));
        if (m.scrollable) await cdpWheelScroll(tabId, px, -1);
        else await scriptScroll(tabId, -px);
        await sleep(rndInt(100, 300));
    }
}

async function trustedExpand(tabId, engineConfig, guard, log, startUrl) {
    if (!engineConfig.behavior || !engineConfig.behavior.aiExpandSelectors) return;
    for (let i = 0; i < 6; i++) {
        const t = await sendToTab(tabId, { action: "GET_CLICK_TARGET", payload: { config: engineConfig, kind: "expand" } }, 10000);
        if (!t || !t.found) break;
        const before = await sendToTab(tabId, { action: "VIEW_STATE", payload: { config: engineConfig } }, 5000);
        const ok = await clickVerifiedTarget(tabId, log, "Expand target");
        if (log) log(ok ? `🖱️ Expand click: "${t.label || ''}"` : `🖱️ Expand target "${t.label || ''}" skipped (covered or moved)`, "INFO");
        if (!ok) continue;
        await sleep(rndInt(1200, 2200));
        if (guard && await guard()) break;
        const after = await sendToTab(tabId, { action: "VIEW_STATE", payload: { config: engineConfig } }, 5000);
        if (openedView(before, after)) {
            const how = await closeOpenedView(tabId, engineConfig, before, startUrl);
            if (log) log(how === "reload"
                ? "⚠️ The expand click opened a full-screen view that could not be closed; the results page was loaded again."
                : `🖱️ The expand click opened a full-screen view; closed it (${how}).`, how === "reload" ? "WARN" : "INFO");
            if (how === "reload") break;                    // a fresh page: its expand buttons would open the view again
        }
    }
}

/**
 * True if an expand click opened another view instead of expanding in the page (Google on phones, local test
 * 2026-11-30): the results are no longer visible, the page is locked, or a large layer with text appeared.
 */
function openedView(before, after) {
    if (!before || !after) return false;
    if (before.results > 0 && after.results === 0) return true;
    if (after.locked && !before.locked) return true;
    return after.layers > before.layers;
}

/**
 * Closes the view an expand click opened, so the screenshot shows the results page: Escape, then back (if the
 * address changed), then a close button, else the results page is loaded again. Returns how it was closed.
 */
async function closeOpenedView(tabId, engineConfig, before, startUrl) {
    const state = () => sendToTab(tabId, { action: "VIEW_STATE", payload: { config: engineConfig } }, 5000);
    const closed = (s) => s && !openedView(before, s);
    await cdpPressSpecial(tabId, "Escape");
    await sleep(900);
    let now = await state();
    if (closed(now)) return "Escape";
    if (now && now.url !== before.url) {
        await chrome.tabs.goBack(tabId).catch(() => { });
        await sleep(1500);
        now = await state();
        if (closed(now)) return "back";
    }
    const button = await sendToTab(tabId, { action: "CLOSE_VIEW" }, 5000);
    if (button && button.clicked) {
        await sleep(1000);
        now = await state();
        if (closed(now)) return `button "${button.clicked}"`;
    }
    await chrome.tabs.update(tabId, { url: startUrl || before.url });
    await sleep(800);
    await waitForTabSmart(tabId);
    await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] }).catch(() => { });
    return "reload";
}

/**
 * Before the screenshot and the extraction: waits until the AI answer is completely written (content.js
 * waitForAiSettled). Without it, answers still being streamed were saved half, e.g. DuckDuckGo's long answer.
 */
async function waitForAiAnswer(tabId, engineConfig, log) {
    if (!engineConfig.selectors || !engineConfig.selectors.ai_overview || !engineConfig.selectors.ai_overview.container) return;
    const r = await sendToTab(tabId, { action: "WAIT_AI_SETTLED", payload: { config: engineConfig } }, 60000);
    if (!r || !r.present) return;
    const sec = Math.round((r.ms || 0) / 1000);
    if (r.outcome === "timeout") log(`⚠️ AI ANSWER: still changing after ${sec} s; saved as it is now.`, "WARN");
    else log(`🤖 AI ANSWER: complete (waited ${sec} s).`);
}

/** Cookie banners, scrolling and AI-overview expansion. Uses real (trusted) input events when possible. */
async function preparePage(tabId, engineConfig, settings, log) {
    const infinite = engineConfig.selectors && engineConfig.selectors.pagination && engineConfig.selectors.pagination.type === "infinite_scroll";
    if (!settings.behavior.trustedInput) {
        await sendToTab(tabId, { action: "SCROLL_AND_PREPARE", payload: { config: engineConfig } });
        return;
    }
    try {
        const startUrl = ((await chrome.tabs.get(tabId)).url) || "";
        let left = false;
        const guard = async () => { if (left) return true; left = await recoverIfLeft(tabId, startUrl, log); return left; };
        log("🖱️ Step: attaching trusted input.", "INFO");
        setCdpBudget(180000);
        await withCdp(tabId, async () => {
            log("🖱️ Step: overlays.", "INFO");
            await dismissOverlays(tabId, engineConfig, guard, log);
            const vp = await sendToTab(tabId, { action: "GET_METRICS" }, 5000);
            if (settings.behavior.humanize) {
                log("🖱️ Step: mouse movement.", "INFO");
                await cdpWander(tabId, vp ? { w: vp.innerWidth, h: vp.innerHeight } : null);
            }
            log("🖱️ Step: scrolling.", "INFO");
            if (!infinite) await trustedScroll(tabId);
            log("🖱️ Step: expand.", "INFO");
            if (!left) await trustedExpand(tabId, engineConfig, guard, log, startUrl);
        });
        setCdpBudget(0);
        log("🖱️ Step: done.", "INFO");
        if (infinite) await sendToTab(tabId, { action: "SCROLL_AND_PREPARE", payload: { config: engineConfig, skipInteractions: true } });
    } catch (e) {
        setCdpBudget(0);
        log(`⚠️ Trusted input unavailable (${e.message}). Falling back to scripted behaviour.`, "WARN");
        await sendToTab(tabId, { action: "SCROLL_AND_PREPARE", payload: { config: engineConfig } });
    }
}

async function goToNextPage(tabId, engineConfig, settings, task, idx, currentPage, sessionId) {
    const infinite = engineConfig.selectors.pagination && engineConfig.selectors.pagination.type === "infinite_scroll";
    const pg = engineConfig.selectors.pagination || {};
    // followHref engines (Bing on phones) open the link's address: the content script does that below
    if (settings.behavior.trustedInput && !infinite && !pg.followHref) {
        const r = await sendToTab(tabId, { action: "GET_NEXT_RECT", payload: { config: engineConfig } }, 15000);
        if (r && r.isCaptcha) return { isCaptcha: true };
        // no "next" link: engines that page by address (Google on phones) go on there, the others are done
        if (r && r.found === false && !pg.nextUrlParam) return { success: false };
        if (r && r.found && r.rect) {
            task.resume = r.href ? { page: currentPage + 1, url: r.href } : null;
            await persistTask(sessionId, idx, task);
            try {
                const before = (await chrome.tabs.get(tabId)).url;
                await withCdp(tabId, () => cdpClickRect(tabId, r.rect));
                if (r.href) await waitForUrlChange(tabId, before, 25000);
                else await sleep(1500);
                return { success: true };
            } catch (e) {
                logToSession(sessionId, `⚠️ Trusted click failed (${e.message}). Using scripted click.`, "WARN");
            }
        }
    }
    const nav = await sendToTab(tabId, { action: "NAVIGATE_NEXT", payload: { config: engineConfig } }, 30000);
    return nav;
}

// --- 12. UTILITIES ---
function buildSearchUrl(term, taskConfig, engineConfig) {
    const reqData = engineConfig.request;

    let u = reqData.baseUrl.replace("{domain}", taskConfig.domain || "");
    const urlObj = new URL(u);

    if (reqData.params.query) urlObj.searchParams.set(reqData.params.query, term);
    if (reqData.params.country && taskConfig.countryCode) urlObj.searchParams.set(reqData.params.country, engineParamValue(engineConfig, "country", taskConfig.countryCode));
    if (reqData.params.language && taskConfig.langCode) urlObj.searchParams.set(reqData.params.language, engineParamValue(engineConfig, "language", taskConfig.langCode));

    let uuleValue = null;
    if (reqData.features && reqData.features.requiresUuleEncoding && taskConfig.location) {
        if (taskConfig.location.startsWith("w+CAIQICI")) uuleValue = taskConfig.location;
        else uuleValue = generateUule(taskConfig.location);
    }

    let finalUrl = urlObj.toString();
    if (uuleValue) finalUrl += (finalUrl.includes('?') ? '&' : '?') + reqData.params.location + '=' + uuleValue;
    return finalUrl;
}

function generateUule(loc) {
    const secret = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    return `w+CAIQICI${secret[loc.length % 65]}${btoa(loc)}`;
}

/**
 * Width of desktop result-page screenshots, the same as the backend's desktop captures. Before, the page was taken
 * in the width of the browser window: on a small screen (or with the side panel open) the search engine drew a
 * narrower layout, so screenshots of one study differed from computer to computer.
 */
const RAT_DESKTOP_CAPTURE_WIDTH = 1280;

async function captureFullPage(tabId, engineConfig) {
    // the page goes to the top and floating boxes are released (content.js releaseFloating), undone afterwards
    await sendToTab(tabId, { action: "GET_DIMENSIONS", payload: { config: engineConfig } }, 10000);
    await sleep(500);
    try {
        return await captureWithCdp(tabId, engineConfig);
    } finally {
        await sendToTab(tabId, { action: "RESTORE_AFTER_CAPTURE" }, 5000);
    }
}

function captureWithCdp(tabId, engineConfig) {
    return withCdp(tabId, async () => {
        // pages that switch their colours with CSS turn light at once; a design the search engine chose
        // on its server (from the browser's dark mode) stays: the side panel asks for Chrome in light mode
        await forceLightScheme(tabId);
        // desktop: the same width on every screen (phone engines keep their emulated phone, see emulatePhone)
        const desktop = !engineDevice(engineConfig);
        if (desktop) {
            const m = await sendToTab(tabId, { action: "GET_METRICS" }, 5000);
            await cdpSend(tabId, "Emulation.setDeviceMetricsOverride", {
                width: RAT_DESKTOP_CAPTURE_WIDTH, height: Math.max(720, (m && m.innerHeight) || 800),
                deviceScaleFactor: 1, mobile: false });
            await sleep(1200);                      // new layout, pictures of the wider page
        }
        try {
            await sleep(300);
            const res = await cdpSend(tabId, "Page.captureScreenshot", { format: "jpeg", quality: RAT_SCREENSHOT_QUALITY, fromSurface: true, captureBeyondViewport: true });
            if (!res || !res.data) throw new Error("No image data received");
            return ratBase64ToBlob(res.data, "image/jpeg");    // binary: about a quarter smaller than base64 text
        } finally {
            if (desktop) await cdpSend(tabId, "Emulation.clearDeviceMetricsOverride", {}).catch(() => { });
        }
    });
}

// --- 13. BROADCASTS ---
async function broadcastSessionList() {
    const sessions = await getAllSessions();
    const list = sessions.map(s => ({
        id: s.id,
        name: s.name,
        status: s.status,
        progress: {
            done: s.tasks.filter(t => t.status === "DONE").length,
            total: s.tasks.length
        },
        // a repeat run waiting for the researcher (banner in the side panel)
        repeatDue: (s.repeatDue && s.status === "DONE" && s.nextRunAt)
            ? Object.assign({ plannedAt: s.nextRunAt, remindAt: s.repeatRemindAt || null }, nextRunNumbers(s, getSettings(s)))
            : null
    }));
    chrome.runtime.sendMessage({ type: "SESSION_LIST", payload: list }).catch(() => { });
}

const statusTimers = new Map();
function broadcastSessionStatus(id, immediate = false) {
    if (immediate) { doBroadcastSessionStatus(id); return; }
    if (statusTimers.has(id)) return;
    statusTimers.set(id, setTimeout(() => { statusTimers.delete(id); doBroadcastSessionStatus(id); }, 200));
}

async function doBroadcastSessionStatus(id) {
    const s = await getSession(id);
    if (!s) return;
    const logs = await getLogs(id);
    const current = s.tasks[s.currentIndex];
    const settings = getSettings(s);

    chrome.runtime.sendMessage({
        type: "SESSION_STATUS",
        payload: {
            sessionId: id,
            name: s.name,
            status: s.status,
            progress: {
                done: s.tasks.filter(t => t.status === "DONE").length,
                total: s.tasks.length
            },
            currentQuery: current ? `${current.term} (${taskEngineLabel(current.config)})` : "Done",
            logs: logs || [],
            delays: s.delays,
            originalConfigs: s.originalConfigs,
            originalQueries: s.originalQueries,
            settings,
            globalCount: s.globalCount,
            limitType: s.limitType || "RESULTS",
            metrics: ensureMetrics(s.metrics),
            proxy: settings.useProxies ? await proxyOverview(id, settings) : null,
            retryAt: s.retryAt || null,
            nextRunAt: s.nextRunAt || null,
            runNumber: s.runNumber || 1
        }
    }).catch(() => { });
}

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

async function updateSessionDelay(payload) {
    const s = await updateSession(payload.sessionId, x => { x.delays = { min: payload.min * 1000, max: payload.max * 1000 }; });
    if (s) {
        logToSession(payload.sessionId, `⏱️ Delay updated to ${payload.min}-${payload.max}s`);
        broadcastSessionStatus(payload.sessionId);
    }
}

async function updateSessionLimit(payload) {
    const s = await updateSession(payload.sessionId, x => {
        x.globalCount = parseInt(payload.limit);
        if (payload.limitType) x.limitType = payload.limitType;
    });
    if (s) {
        logToSession(payload.sessionId, `🎯 Limit updated to ${s.globalCount} ${s.limitType === 'PAGES' ? 'Pages' : 'Results'}`);
        broadcastSessionStatus(payload.sessionId);
    }
}

async function updateSessionStorageSettings(payload) {
    const { sessionId, saveSerp, serpLimit } = payload;
    const s = await updateSession(sessionId, session => {
        if (!session.settings) session.settings = {};
        session.settings.saveSerp = !!saveSerp;
        if (serpLimit !== undefined) session.settings.serpLimit = serpLimit;
        session.settings.saveScreenshots = false;
        session.settings.saveHtml = false;
    });
    if (s) {
        logToSession(sessionId, `💾 Storage settings updated. Save result pages: ${!!saveSerp}, Limit: ${s.settings.serpLimit}`);
        broadcastSessionStatus(sessionId);
    }
}

// --- 14. BOOT: runs every time the service worker starts ---
(async () => {
    try {
        await initDB();
        ensureWatchdogAlarm();
        await watchdog();
    } catch (e) { console.error("boot failed", e); }
})();
