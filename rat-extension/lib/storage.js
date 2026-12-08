/**
 * @file lib/storage.js - local database schema and storage helpers, shared by the service worker
 * (importScripts) and the side panel (<script>).
 *
 * Layout of the IndexedDB "RAT_Database" (version 9):
 *   sessions  one record per study: settings and tasks. A task only keeps a short summary per
 *             scraped page ({pageNumber, counts}), so the record stays small and saving a page does
 *             not rewrite all results of the study.
 *   pages     the scraped results of one page ({pageNumber, results}), key "<study>_<task>_<page>"
 *   results   the stored SERP of one page ({html, screenshot}), same key. New screenshots are JPEG
 *             Blobs; studies from older versions may still hold base64 data URLs.
 *   logs      log lines, with an index on sessionId (at most RAT_LOG_LIMIT_PER_STUDY per study)
 *   engines   search engine configurations
 *
 * Studies from version 8 (results inside the study record) are moved to "pages" by the upgrade.
 */

const RAT_DB_NAME = "RAT_Database";
const RAT_DB_VERSION = 9;
const RAT_STORE_SESSIONS = "sessions";
const RAT_STORE_RESULTS = "results";
const RAT_STORE_PAGES = "pages";
const RAT_STORE_LOGS = "logs";
const RAT_STORE_ENGINES = "engines";

const RAT_SCREENSHOT_QUALITY = 80;                     // JPEG quality of SERP screenshots
const RAT_LOG_LIMIT_PER_STUDY = 20000;                 // older log lines of a study are removed
const RAT_STORAGE_WARN_BYTES = 5 * 1024 * 1024 * 1024; // side panel warns above this
const RAT_DEFAULT_PART_MB = 250;                       // size of one export / backup file
// Text in export / backup ZIPs (HTML, CSV, JSON) is compressed; it shrinks to a fraction. Screenshots are
// JPEG already and stay uncompressed. Level 3: most of the gain of level 9 at a fraction of the time.
const RAT_ZIP_TEXT = { compression: "DEFLATE", compressionOptions: { level: 3 } };

function ratPageKey(sessionId, taskIdx, pageNum) {
    return `${sessionId}_${taskIdx}_${pageNum}`;
}

/** Key range of all pages of a study, or of one task of a study. */
function ratKeyRange(sessionId, taskIdx) {
    const prefix = taskIdx === undefined ? `${sessionId}_` : `${sessionId}_${taskIdx}_`;
    return IDBKeyRange.bound(prefix, prefix + "￿");
}

function ratPageSummary(pageNumber, results) {
    const n = type => ((results && results[type]) || []).length;
    return { pageNumber, counts: { organic: n("organic"), images: n("images"), videos: n("videos"), ads: n("ads") } };
}

/** Number of results of one type already saved on earlier pages (page summaries or full pages). */
function ratCountOnEarlierPages(pages, type) {
    return (pages || []).reduce((n, p) => n + (p.counts ? (p.counts[type] || 0)
        : ((p.results && p.results[type]) || []).length), 0);
}

/**
 * Moves full page results out of a study record: put(key, {pageNumber, results}) for each of them,
 * the task keeps the summary. Returns the number of pages moved (0: nothing to do).
 */
function ratSplitSessionPages(session, put) {
    let moved = 0;
    (session.tasks || []).forEach((task, idx) => {
        task.pages = (task.pages || []).map(p => {
            if (!p || !p.results) return p;
            put(ratPageKey(session.id, idx, p.pageNumber), { pageNumber: p.pageNumber, results: p.results });
            moved++;
            return ratPageSummary(p.pageNumber, p.results);
        });
    });
    return moved;
}

function ratUpgradeDb(d, tx, oldVersion) {
    if (!d.objectStoreNames.contains(RAT_STORE_SESSIONS)) d.createObjectStore(RAT_STORE_SESSIONS, { keyPath: "id" });
    if (!d.objectStoreNames.contains(RAT_STORE_RESULTS)) d.createObjectStore(RAT_STORE_RESULTS);
    if (!d.objectStoreNames.contains(RAT_STORE_PAGES)) d.createObjectStore(RAT_STORE_PAGES);
    if (!d.objectStoreNames.contains(RAT_STORE_LOGS)) d.createObjectStore(RAT_STORE_LOGS, { autoIncrement: true });
    if (!d.objectStoreNames.contains(RAT_STORE_ENGINES)) d.createObjectStore(RAT_STORE_ENGINES, { keyPath: "engine.id" });
    const logs = tx.objectStore(RAT_STORE_LOGS);
    if (!logs.indexNames.contains("sessionId")) logs.createIndex("sessionId", "sessionId");
    if (oldVersion > 0 && oldVersion < 9) {
        const pages = tx.objectStore(RAT_STORE_PAGES);
        const cur = tx.objectStore(RAT_STORE_SESSIONS).openCursor();
        cur.onsuccess = () => {
            const c = cur.result;
            if (!c) return;
            const s = c.value;
            if (ratSplitSessionPages(s, (key, value) => pages.put(value, key)) > 0) c.update(s);
            c.continue();
        };
    }
}

/** Opens (and if needed creates or upgrades) the database. */
function ratOpenDb(factory) {
    const idb = factory || indexedDB;
    return new Promise((resolve, reject) => {
        const request = idb.open(RAT_DB_NAME, RAT_DB_VERSION);
        request.onupgradeneeded = (e) => ratUpgradeDb(request.result, request.transaction, e.oldVersion);
        request.onsuccess = () => {
            const d = request.result;
            d.onversionchange = () => d.close();
            resolve(d);
        };
        request.onerror = () => reject(request.error || new Error("DB Error"));
        request.onblocked = () => console.warn("RAT database upgrade waits until other extension pages are closed.");
    });
}

function ratRequest(req) {
    return new Promise((resolve, reject) => {
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error);
    });
}

function ratTxDone(tx) {
    return new Promise((resolve, reject) => {
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
        tx.onabort = () => reject(tx.error || new Error("transaction aborted"));
    });
}

/** Full results of the scraped pages of one task, in page order: [{pageNumber, results}]. */
async function ratGetTaskPages(d, sessionId, taskIdx) {
    const list = await ratRequest(d.transaction(RAT_STORE_PAGES, "readonly").objectStore(RAT_STORE_PAGES)
        .getAll(ratKeyRange(sessionId, taskIdx)));
    return list.sort((a, b) => a.pageNumber - b.pageNumber);
}

async function ratGetPage(d, key) {
    return ratRequest(d.transaction(RAT_STORE_PAGES, "readonly").objectStore(RAT_STORE_PAGES).get(key));
}

/** Newest `limit` log lines of one study, oldest first. */
function ratGetLogs(d, sessionId, limit) {
    return new Promise(resolve => {
        const out = [];
        const req = d.transaction(RAT_STORE_LOGS, "readonly").objectStore(RAT_STORE_LOGS).index("sessionId")
            .openCursor(IDBKeyRange.only(sessionId), "prev");
        req.onsuccess = () => {
            const c = req.result;
            if (!c || (limit && out.length >= limit)) return resolve(out.reverse());
            out.push(c.value);
            c.continue();
        };
        req.onerror = () => resolve(out.reverse());
    });
}

/** Removes the oldest log lines of a study above `limit`. Returns the number removed. */
async function ratPruneLogs(d, sessionId, limit) {
    const tx = d.transaction(RAT_STORE_LOGS, "readwrite");
    const index = tx.objectStore(RAT_STORE_LOGS).index("sessionId");
    const total = await ratRequest(index.count(IDBKeyRange.only(sessionId)));
    let excess = total - limit;
    const removed = Math.max(0, excess);
    if (excess > 0) {
        const req = index.openCursor(IDBKeyRange.only(sessionId));
        req.onsuccess = () => {
            const c = req.result;
            if (!c || excess <= 0) return;
            c.delete();
            excess--;
            c.continue();
        };
    }
    await ratTxDone(tx);
    return removed;
}

/** Deletes a study with its pages, stored SERPs and logs. */
async function ratDeleteSessionData(d, sessionId) {
    const tx = d.transaction([RAT_STORE_SESSIONS, RAT_STORE_RESULTS, RAT_STORE_PAGES, RAT_STORE_LOGS], "readwrite");
    tx.objectStore(RAT_STORE_SESSIONS).delete(sessionId);
    tx.objectStore(RAT_STORE_RESULTS).delete(ratKeyRange(sessionId));
    tx.objectStore(RAT_STORE_PAGES).delete(ratKeyRange(sessionId));
    const req = tx.objectStore(RAT_STORE_LOGS).index("sessionId").openCursor(IDBKeyRange.only(sessionId));
    req.onsuccess = () => {
        const c = req.result;
        if (!c) return;
        c.delete();
        c.continue();
    };
    await ratTxDone(tx);
}

/** Deletes the stored pages and SERPs of one task (task reset). */
async function ratDeleteTaskData(d, sessionId, taskIdx) {
    const tx = d.transaction([RAT_STORE_RESULTS, RAT_STORE_PAGES], "readwrite");
    tx.objectStore(RAT_STORE_RESULTS).delete(ratKeyRange(sessionId, taskIdx));
    tx.objectStore(RAT_STORE_PAGES).delete(ratKeyRange(sessionId, taskIdx));
    await ratTxDone(tx);
}

function ratBase64ToBlob(b64, type) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new Blob([bytes], { type });
}

/** Screenshot as stored (Blob, or a base64 data URL from older versions) -> {data, base64, bytes}. */
function ratScreenshotForZip(shot) {
    if (!shot) return null;
    if (typeof shot === "string") {
        const b64 = shot.slice(shot.indexOf(",") + 1);
        return { data: b64, base64: true, bytes: Math.ceil(b64.length * 0.75) };
    }
    return { data: shot, base64: false, bytes: shot.size || 0 };
}

function ratFormatBytes(n) {
    if (n >= 1024 * 1024 * 1024) return (n / 1024 / 1024 / 1024).toFixed(1) + " GB";
    if (n >= 1024 * 1024) return Math.round(n / 1024 / 1024) + " MB";
    return Math.max(1, Math.round(n / 1024)) + " KB";
}

/**
 * Writes a large ZIP as several files of about `limitBytes` each into a subfolder of Downloads,
 * one at a time: a file is built, saved and released before the next one is started, so memory
 * stays bounded however big the study is.
 *   folder   subfolder of Downloads, e.g. "RAT-Export/my_study_2026-11-18_1200"
 *   base     file name without extension; "_part01", "_part02", ... is added when there is more
 *            than one file
 *   startPart(zip, number)  called for every new ZIP (files every part needs)
 *   beforeSave(zip, number) called just before a ZIP is written (files collected along the way)
 */
class RatPartWriter {
    constructor({ folder, base, limitBytes, startPart, beforeSave, onSaved, jszip, downloads }) {
        this.folder = folder;
        this.base = base;
        this.limitBytes = limitBytes;
        this.startPart = startPart || (() => { });
        this.beforeSave = beforeSave || (() => { });
        this.onSaved = onSaved || (() => { });
        this.JSZip = jszip || JSZip;
        this.downloads = downloads || chrome.downloads;
        this.number = 0;
        this.files = [];
        this.zip = null;
        this.bytes = 0;
        this.entries = 0;
    }

    current() {
        if (!this.zip) {
            this.number++;
            this.zip = new this.JSZip();
            this.bytes = 0;
            this.entries = 0;
            this.startPart(this.zip, this.number);
        }
        return this.zip;
    }

    add(path, data, bytes, options) {
        this.current().file(path, data, options);
        this.bytes += bytes || 0;
        this.entries++;
    }

    /** Counts data kept outside the ZIP until beforeSave (e.g. CSV rows) towards the part size. */
    addBytes(bytes) {
        this.current();
        this.bytes += bytes || 0;
    }

    /** Call after a unit that must not be split (one page): saves the part when it is full. */
    async unitDone() {
        if (this.zip && this.bytes >= this.limitBytes) await this.save(false);
    }

    async finish() {
        if (this.zip) await this.save(true);
        return this.files;
    }

    async save(last) {
        const zip = this.zip;
        this.zip = null;
        const single = last && this.number === 1;
        const name = `${this.folder}/${this.base}${single ? "" : "_part" + String(this.number).padStart(2, "0")}.zip`;
        await this.beforeSave(zip, this.number);
        const blob = await zip.generateAsync({ type: "blob", compression: "STORE" });
        const url = URL.createObjectURL(blob);
        try {
            const id = await this.downloads.download({ url, filename: name, saveAs: false, conflictAction: "uniquify" });
            await ratDownloadFinished(id, this.downloads);
        } finally {
            URL.revokeObjectURL(url);
        }
        this.files.push({ name, bytes: blob.size });
        this.onSaved(name, blob.size, this.number);
    }
}

function ratDownloadFinished(id, downloads) {
    const dl = downloads || chrome.downloads;
    return new Promise((resolve, reject) => {
        function check(delta) {
            if (delta.id !== id || !delta.state) return;
            if (delta.state.current === "complete") { dl.onChanged.removeListener(check); resolve(); }
            if (delta.state.current === "interrupted") {
                dl.onChanged.removeListener(check);
                reject(new Error("the file could not be saved (" + ((delta.error && delta.error.current) || "interrupted") + ")"));
            }
        }
        dl.onChanged.addListener(check);
        dl.search({ id }, (items) => {   // finished before the listener was added
            const it = items && items[0];
            if (it && it.state === "complete") { dl.onChanged.removeListener(check); resolve(); }
        });
    });
}

function ratTimestamp(date) {
    const d = date || new Date();
    const p = n => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`;
}

/** A delay in words for messages: "less than a minute", "12 min", "1 h 5 min", "2 days 3 h". */
function ratFormatLateness(ms) {
    const min = Math.floor(Math.max(0, ms) / 60000);
    if (min < 1) return "less than a minute";
    if (min < 60) return `${min} min`;
    const h = Math.floor(min / 60), rest = min % 60;
    if (h < 24) return rest ? `${h} h ${rest} min` : `${h} h`;
    const d = Math.floor(h / 24), hh = h % 24;
    return `${d} day${d > 1 ? "s" : ""}${hh ? ` ${hh} h` : ""}`;
}

/**
 * The text of a due repeat run (side panel banner, Chrome notification, webhook), e.g.
 * 'Coffee: run 3 of 7 was planned for 09:00 (1 h 5 min ago).' The date is added when it is not today.
 */
function ratRepeatDueText(name, run, of, plannedAt, now) {
    const planned = new Date(plannedAt), today = new Date(now);
    const sameDay = planned.toDateString() === today.toDateString();
    const p = n => String(n).padStart(2, "0");
    const when = `${sameDay ? "" : planned.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }) + ", "}` +
        `${p(planned.getHours())}:${p(planned.getMinutes())}`;
    return `${name}: run ${run} of ${of} was planned for ${when} (${ratFormatLateness(now - plannedAt)} ago).`;
}
