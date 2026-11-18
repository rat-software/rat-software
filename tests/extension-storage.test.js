/**
 * Local storage of the extension (rat-extension/lib/storage.js), database version 9:
 * page results live outside the study record, old studies are moved by the upgrade, logs are
 * read through an index and limited per study, and big backups / exports are written as several
 * files of bounded size.
 */
const fs = require('fs');
const path = require('path');
const { IDBFactory, IDBKeyRange } = require('fake-indexeddb');

const EXT = path.join(__dirname, '..', 'rat-extension');
const src = fs.readFileSync(path.join(EXT, 'lib', 'storage.js'), 'utf8');
const NAMES = ['RAT_DB_VERSION', 'ratOpenDb', 'ratPageKey', 'ratPageSummary', 'ratSplitSessionPages', 'ratCountOnEarlierPages',
  'ratGetTaskPages', 'ratGetPage', 'ratGetLogs', 'ratPruneLogs', 'ratDeleteSessionData', 'ratDeleteTaskData',
  'ratScreenshotForZip', 'ratFormatBytes', 'RatPartWriter', 'ratRequest', 'ratTxDone'];
// eslint-disable-next-line no-new-func
const lib = new Function('indexedDB', 'IDBKeyRange', 'URL', `${src}\nreturn { ${NAMES.join(', ')} };`)(
  undefined, IDBKeyRange, { createObjectURL: () => 'blob:x', revokeObjectURL: () => { } });

const results = (n, prefix = 'u') => ({ organic: Array.from({ length: n }, (_, i) => ({ url: `${prefix}${i}`, rank: i + 1 })), ads: [{ url: 'ad' }] });

/** A version 8 database as written by extension 2.2 (results inside the study record). */
function createV8(factory, sessions, logs) {
  return new Promise((resolve, reject) => {
    const req = factory.open('RAT_Database', 8);
    req.onupgradeneeded = () => {
      const d = req.result;
      d.createObjectStore('sessions', { keyPath: 'id' });
      d.createObjectStore('results');
      d.createObjectStore('logs', { autoIncrement: true });
      d.createObjectStore('engines', { keyPath: 'engine.id' });
      const tx = req.transaction;
      sessions.forEach(s => tx.objectStore('sessions').put(s));
      (logs || []).forEach(l => tx.objectStore('logs').add(l));
    };
    req.onsuccess = () => { req.result.close(); resolve(); };
    req.onerror = () => reject(req.error);
  });
}

describe('database version 9', () => {
  test('upgrade from version 8 moves page results out of the study record', async () => {
    const factory = new IDBFactory();
    const study = {
      id: 'sess_1', name: 'old study', tasks: [
        { term: 'coffee', pages: [{ pageNumber: 1, results: results(10) }, { pageNumber: 2, results: results(8, 'p2_') }] },
        { term: 'tea', pages: [] }]
    };
    await createV8(factory, [study], [{ sessionId: 'sess_1', msg: 'a' }, { sessionId: 'sess_2', msg: 'b' }]);

    const d = await lib.ratOpenDb(factory);
    expect(d.version).toBe(lib.RAT_DB_VERSION);
    const s = await lib.ratRequest(d.transaction('sessions').objectStore('sessions').get('sess_1'));
    expect(s.tasks[0].pages).toEqual([
      { pageNumber: 1, counts: { organic: 10, images: 0, videos: 0, ads: 1 } },
      { pageNumber: 2, counts: { organic: 8, images: 0, videos: 0, ads: 1 } }]);
    expect(JSON.stringify(s)).not.toContain('p2_0');                       // no results left in the record
    const pages = await lib.ratGetTaskPages(d, 'sess_1', 0);
    expect(pages.map(p => p.pageNumber)).toEqual([1, 2]);
    expect(pages[1].results.organic[0].url).toBe('p2_0');
    // the counts continue the ranks exactly like the full pages did
    expect(lib.ratCountOnEarlierPages(s.tasks[0].pages, 'organic')).toBe(18);
    // logs of version 8 are found through the new index
    expect((await lib.ratGetLogs(d, 'sess_1')).map(l => l.msg)).toEqual(['a']);
    d.close();
  });

  test('a new database has all stores and the log index', async () => {
    const d = await lib.ratOpenDb(new IDBFactory());
    expect([...d.objectStoreNames].sort()).toEqual(['engines', 'logs', 'pages', 'results', 'sessions']);
    expect([...d.transaction('logs').objectStore('logs').indexNames]).toEqual(['sessionId']);
    d.close();
  });

  test('pages of study sess_1 are not mixed up with sess_12', async () => {
    const d = await lib.ratOpenDb(new IDBFactory());
    const tx = d.transaction('pages', 'readwrite');
    tx.objectStore('pages').put({ pageNumber: 1, results: results(1, 'one') }, lib.ratPageKey('sess_1', 0, 1));
    tx.objectStore('pages').put({ pageNumber: 1, results: results(1, 'twelve') }, lib.ratPageKey('sess_12', 0, 1));
    tx.objectStore('pages').put({ pageNumber: 1, results: results(1, 'task10') }, lib.ratPageKey('sess_1', 10, 1));
    await lib.ratTxDone(tx);
    expect((await lib.ratGetTaskPages(d, 'sess_1', 0)).map(p => p.results.organic[0].url)).toEqual(['one0']);
    await lib.ratDeleteTaskData(d, 'sess_1', 1);                 // must not touch task 10
    expect(await lib.ratGetPage(d, 'sess_1_10_1')).toBeTruthy();
    await lib.ratDeleteSessionData(d, 'sess_1');
    expect(await lib.ratGetPage(d, 'sess_1_0_1')).toBeUndefined();
    expect(await lib.ratGetPage(d, 'sess_1_10_1')).toBeUndefined();
    expect(await lib.ratGetPage(d, 'sess_12_0_1')).toBeTruthy();
    d.close();
  });
});

describe('logs', () => {
  async function dbWithLogs(entries) {
    const d = await lib.ratOpenDb(new IDBFactory());
    const tx = d.transaction('logs', 'readwrite');
    entries.forEach(e => tx.objectStore('logs').add(e));
    await lib.ratTxDone(tx);
    return d;
  }

  test('newest lines of one study, oldest first', async () => {
    const entries = [];
    for (let i = 0; i < 30; i++) entries.push({ sessionId: i % 3 === 0 ? 'a' : 'b', msg: `m${i}` });
    const d = await dbWithLogs(entries);
    expect((await lib.ratGetLogs(d, 'a', 3)).map(l => l.msg)).toEqual(['m21', 'm24', 'm27']);
    expect((await lib.ratGetLogs(d, 'a', 0)).length).toBe(10);
    d.close();
  });

  test('pruning keeps the newest lines of that study only', async () => {
    const entries = [];
    for (let i = 0; i < 50; i++) entries.push({ sessionId: i < 40 ? 'a' : 'b', msg: `m${i}` });
    const d = await dbWithLogs(entries);
    expect(await lib.ratPruneLogs(d, 'a', 15)).toBe(25);
    const kept = await lib.ratGetLogs(d, 'a', 0);
    expect(kept.length).toBe(15);
    expect(kept[0].msg).toBe('m25');
    expect((await lib.ratGetLogs(d, 'b', 0)).length).toBe(10);
    expect(await lib.ratPruneLogs(d, 'a', 15)).toBe(0);
    d.close();
  });

  test('deleting a study removes its logs', async () => {
    const d = await dbWithLogs([{ sessionId: 'a', msg: 1 }, { sessionId: 'b', msg: 2 }]);
    await lib.ratDeleteSessionData(d, 'a');
    expect(await lib.ratGetLogs(d, 'a', 0)).toEqual([]);
    expect((await lib.ratGetLogs(d, 'b', 0)).length).toBe(1);
    d.close();
  });
});

describe('screenshots', () => {
  test('old base64 data URLs and new Blobs both go into the ZIP as bytes', () => {
    const old = lib.ratScreenshotForZip('data:image/jpeg;base64,QUJDRA==');
    expect(old).toEqual({ data: 'QUJDRA==', base64: true, bytes: 6 });
    const blob = { size: 1234 };
    expect(lib.ratScreenshotForZip(blob)).toEqual({ data: blob, base64: false, bytes: 1234 });
    expect(lib.ratScreenshotForZip(null)).toBeNull();
  });

  test('background.js stores SERP screenshots as JPEG Blobs at lower quality', () => {
    const bg = fs.readFileSync(path.join(EXT, 'background.js'), 'utf8');
    expect(bg).toMatch(/quality: RAT_SCREENSHOT_QUALITY/);
    expect(bg).toMatch(/return ratBase64ToBlob\(res\.data, "image\/jpeg"\)/);
    expect(src).toMatch(/const RAT_SCREENSHOT_QUALITY = 80;/);
    // page results go to the pages store, the study keeps a summary
    expect(bg).toMatch(/tx\.objectStore\(STORE_PAGES\)\.put\(\{ pageNumber: pageNum, results \}, key\)/);
    expect(bg).toMatch(/task\.pages\.push\(ratPageSummary\(currentPage, data\)\)/);
  });
});

describe('RatPartWriter', () => {
  class FakeZip {
    constructor() { this.files = {}; }
    file(name, data) { this.files[name] = data; }
    async generateAsync() { return { size: Object.keys(this.files).length * 100, files: this.files }; }
  }
  function fakeDownloads() {
    const saved = [];
    return {
      saved,
      download: async (opts) => { saved.push(opts.filename); return saved.length; },
      search: (q, cb) => cb([{ id: q.id, state: 'complete' }]),
      onChanged: { addListener() { }, removeListener() { } }
    };
  }

  test('splits after a full part, never inside a page, and numbers the files', async () => {
    const downloads = fakeDownloads();
    const zips = [];
    const writer = new lib.RatPartWriter({
      folder: 'RAT-Export/study', base: 'RAT_Export_study', limitBytes: 1000, jszip: FakeZip, downloads,
      startPart: (zip, n) => { zips.push(zip); zip.file('manifest.json', String(n)); },
      beforeSave: (zip) => zip.file('rat_results.csv', 'rows')
    });
    writer.current();
    for (let page = 1; page <= 5; page++) {
      writer.add(`screenshots/p${page}.jpg`, 'x', 400);
      writer.add(`html/p${page}.html`, 'y', 200);       // one page: 600 bytes, stays in one file
      await writer.unitDone();
    }
    const files = await writer.finish();
    expect(downloads.saved).toEqual(['RAT-Export/study/RAT_Export_study_part01.zip', 'RAT-Export/study/RAT_Export_study_part02.zip',
      'RAT-Export/study/RAT_Export_study_part03.zip']);
    expect(files.length).toBe(3);
    expect(Object.keys(zips[0].files).sort()).toEqual(['html/p1.html', 'html/p2.html', 'manifest.json', 'rat_results.csv',
      'screenshots/p1.jpg', 'screenshots/p2.jpg']);
    expect(Object.keys(zips[2].files)).toContain('screenshots/p5.jpg');
    zips.forEach(z => expect(z.files['rat_results.csv']).toBe('rows'));
  });

  test('a small export is one file without part number', async () => {
    const downloads = fakeDownloads();
    const writer = new lib.RatPartWriter({ folder: 'f', base: 'b', limitBytes: 1e9, jszip: FakeZip, downloads });
    writer.current();
    writer.add('a.txt', 'a', 10);
    await writer.unitDone();
    await writer.finish();
    expect(downloads.saved).toEqual(['f/b.zip']);
  });

  test('an empty study still gives one file (CSV header, log)', async () => {
    const downloads = fakeDownloads();
    const writer = new lib.RatPartWriter({ folder: 'f', base: 'b', limitBytes: 100, jszip: FakeZip, downloads });
    writer.current();
    await writer.finish();
    expect(downloads.saved).toEqual(['f/b.zip']);
  });

  test('a failed save stops the export with an error', async () => {
    const downloads = fakeDownloads();
    downloads.search = (q, cb) => cb([{ id: q.id, state: 'in_progress' }]);
    let listener;
    downloads.onChanged = { addListener: (f) => { listener = f; }, removeListener() { } };
    const writer = new lib.RatPartWriter({ folder: 'f', base: 'b', limitBytes: 1, jszip: FakeZip, downloads });
    writer.add('a', 'a', 10);
    const p = writer.unitDone();
    await new Promise(r => setTimeout(r, 0));
    listener({ id: 1, state: { current: 'interrupted' }, error: { current: 'FILE_NO_SPACE' } });
    await expect(p).rejects.toThrow(/FILE_NO_SPACE/);
  });
});

describe('side panel', () => {
  const panel = fs.readFileSync(path.join(EXT, 'sidepanel.js'), 'utf8');
  const html = fs.readFileSync(path.join(EXT, 'sidepanel.html'), 'utf8');

  test('backup, restore and export use the part writer and the shared schema', () => {
    expect(html).toMatch(/<script src="lib\/storage\.js"><\/script>\s*<script src="sidepanel\.js">/);
    expect(html).toMatch(/id="importFile" accept="\.zip" multiple/);
    expect(html).toMatch(/id="storageInfo"/);
    expect(panel).not.toMatch(/indexedDB\.open\(/);
    expect(panel).toMatch(/async function performFullBackup\(\)[\s\S]*new RatPartWriter/);
    expect(panel).toMatch(/async function performExportDataAsZip\(sessionId\)[\s\S]*new RatPartWriter/);
    expect(panel).toMatch(/format: "rat-extension-backup", version: 2/);
    // restore also reads backups of older versions (screenshots as data URLs, results in the study)
    expect(panel).toMatch(/content\.screenshot\.startsWith\("data:"\)/);
    expect(panel).toMatch(/ratSplitSessionPages\(s,/);
    // engines and logs are part of the backup and come back on restore (without doubling the log)
    expect(panel).toMatch(/zip\.file\("engines\.json", JSON\.stringify\(engines\), RAT_ZIP_TEXT\)/);
    expect(panel).toMatch(/writer\.add\(`logs\/\$\{sess\.id\}\.json`/);
    expect(panel).toContain('zip.file(/^logs\\/.+\\.json$/)');
    expect(panel).toMatch(/index\("sessionId"\)\.openCursor\(IDBKeyRange\.only\(sid\)\)/);
  });

  test('restore: nothing is awaited while a transaction is open (it would end the transaction)', () => {
    const start = panel.indexOf('async function performImport(');
    const body = panel.slice(start, panel.indexOf('\nasync function performFullBackup(', start));
    const opened = [...body.matchAll(/const (\w+) = dbLocal\.transaction\(/g)];
    expect(opened.length).toBeGreaterThanOrEqual(4);
    for (const m of opened) {
      const end = body.indexOf(`await ratTxDone(${m[1]})`, m.index);
      expect(end).toBeGreaterThan(m.index);
      expect(body.slice(m.index, end)).not.toMatch(/\bawait\b/);
    }
  });

  test('text in export and backup ZIPs is compressed, screenshots are not', () => {
    expect(src).toMatch(/const RAT_ZIP_TEXT = \{ compression: "DEFLATE"/);
    expect(panel).toMatch(/writer\.add\(`html\/\$\{baseFileName\}\.html`, extra\.html, extra\.html\.length, RAT_ZIP_TEXT\)/);
    expect(panel).toMatch(/writer\.add\(`results\/\$\{key\}\.html`, data\.html, data\.html\.length, RAT_ZIP_TEXT\)/);
    expect(panel).toMatch(/zip\.file\("rat_results\.csv", CSV_HEADER \+ csvRows\.join\(""\), RAT_ZIP_TEXT\)/);
    expect(panel).toMatch(/\.jpg`, shot\.data, shot\.bytes, \{ base64: shot\.base64 \}\)/);
  });

  test('background.js opens the database through lib/storage.js', () => {
    const bg = fs.readFileSync(path.join(EXT, 'background.js'), 'utf8');
    expect(bg).toMatch(/importScripts\('lib\/storage\.js'/);
    expect(bg).not.toMatch(/indexedDB\.open\(/);
    expect(bg).toMatch(/ratPruneLogs\(db, sessionId, RAT_LOG_LIMIT_PER_STUDY\)/);
  });

  test('the formats sizes readably', () => {
    expect(lib.ratFormatBytes(512)).toBe('1 KB');
    expect(lib.ratFormatBytes(250 * 1024 * 1024)).toBe('250 MB');
    expect(lib.ratFormatBytes(4.3 * 1024 * 1024 * 1024)).toBe('4.3 GB');
  });
});
