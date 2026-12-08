/**
 * Repeat runs ask first (extension 2.10.0): a due repeat run no longer starts by itself in the researcher's
 * browser. By default the side panel, the icon and a notification ask to start it, skip it or be reminded in
 * 15 minutes; "start automatically" is for a computer of its own, and asks too when the run is late (the browser
 * was closed at the planned time). Runs open in a window of their own; the export records planned and actual start.
 */
const fs = require('fs');
const path = require('path');

const bg = fs.readFileSync(path.resolve(__dirname, '../rat-extension/background.js'), 'utf8');
const sp = fs.readFileSync(path.resolve(__dirname, '../rat-extension/sidepanel.js'), 'utf8');
const html = fs.readFileSync(path.resolve(__dirname, '../rat-extension/sidepanel.html'), 'utf8');
const storage = fs.readFileSync(path.resolve(__dirname, '../rat-extension/lib/storage.js'), 'utf8');
const manifest = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../rat-extension/manifest.json'), 'utf8'));

function grab(src, name) {
    const start = src.indexOf(`function ${name}(`);
    if (start < 0) throw new Error(`function ${name} not found`);
    let depth = 0, i = src.indexOf(') {', start) + 2;            // after the parameters (they may contain "{}")
    for (; i < src.length; i++) { if (src[i] === '{') depth++; else if (src[i] === '}' && --depth === 0) break; }
    const head = src.lastIndexOf('async ', start) === start - 6 ? 'async ' : '';
    return head + src.slice(start, i + 1);
}

const lib = new Function(`${grab(storage, 'ratFormatLateness')}\n${grab(storage, 'ratRepeatDueText')}
return { ratFormatLateness, ratRepeatDueText };`)();
const { repeatDecision, nextRunNumbers, nextRepeatRun } = new Function(
    `${grab(bg, 'repeatDecision')}\n${grab(bg, 'nextRunNumbers')}\n${grab(bg, 'nextRepeatRun')}
return { repeatDecision, nextRunNumbers, nextRepeatRun };`)();

const at = (y, mo, d, h, mi) => new Date(y, mo - 1, d, h, mi).getTime();
const PLANNED = at(2026, 12, 9, 9, 0);
const done = extra => Object.assign({ status: 'DONE', nextRunAt: PLANNED, runNumber: 2 }, extra);

describe('texts', () => {
    test('lateness in words', () => {
        expect(lib.ratFormatLateness(20000)).toBe('less than a minute');
        expect(lib.ratFormatLateness(12 * 60000)).toBe('12 min');
        expect(lib.ratFormatLateness(65 * 60000)).toBe('1 h 5 min');
        expect(lib.ratFormatLateness(120 * 60000)).toBe('2 h');
        expect(lib.ratFormatLateness((51 * 60) * 60000)).toBe('2 days 3 h');
    });

    test('the due message names study, run, planned time and lateness (date only if not today)', () => {
        expect(lib.ratRepeatDueText('Coffee', 3, 7, PLANNED, at(2026, 12, 9, 10, 5)))
            .toBe('Coffee: run 3 of 7 was planned for 09:00 (1 h 5 min ago).');
        const nextDay = lib.ratRepeatDueText('Coffee', 3, 7, PLANNED, at(2026, 12, 10, 8, 0));
        expect(nextDay).toMatch(/^Coffee: run 3 of 7 was planned for .+, 09:00 \(23 h ago\)\.$/);
    });
});

describe('repeatDecision', () => {
    const ask = { repeatStart: 'ask', repeatAskIfLateMin: 30 };
    const auto = { repeatStart: 'auto', repeatAskIfLateMin: 30 };

    test('not due yet, not finished or no next run: wait', () => {
        expect(repeatDecision(PLANNED - 60000, done(), auto)).toBe('wait');
        expect(repeatDecision(PLANNED + 60000, done({ status: 'RUNNING' }), auto)).toBe('wait');
        expect(repeatDecision(PLANNED + 60000, done({ nextRunAt: null }), auto)).toBe('wait');
    });

    test('"ask me first" always asks', () => {
        expect(repeatDecision(PLANNED, done(), ask)).toBe('ask');
        expect(repeatDecision(PLANNED + 5 * 60000, done(), ask)).toBe('ask');
    });

    test('"start automatically" starts on time, but asks when it is late (browser opened at 10, planned 9)', () => {
        expect(repeatDecision(PLANNED + 60000, done(), auto)).toBe('start');
        expect(repeatDecision(PLANNED + 30 * 60000, done(), auto)).toBe('start');
        expect(repeatDecision(at(2026, 12, 9, 10, 0), done(), auto)).toBe('ask');
        expect(repeatDecision(PLANNED + 2 * 60000, done(), { repeatStart: 'auto', repeatAskIfLateMin: 0 })).toBe('ask');
    });

    test('"remind me in 15 min" waits until then', () => {
        const s = done({ repeatRemindAt: PLANNED + 15 * 60000 });
        expect(repeatDecision(PLANNED + 10 * 60000, s, ask)).toBe('wait');
        expect(repeatDecision(PLANNED + 16 * 60000, s, ask)).toBe('ask');
    });

    test('run numbers: run 2 done with 5 more runs -> run 3 of 7', () => {
        expect(nextRunNumbers({ runNumber: 2 }, { repeatTimes: 5 })).toEqual({ run: 3, of: 7 });
        expect(nextRunNumbers({}, { repeatTimes: 1 })).toEqual({ run: 2, of: 2 });
    });
});

describe('skip a run', () => {
    // skipDueRepeat with an in-memory study
    const make = (session) => new Function('session', 'nextRepeatRun', 'nextRunNumbers', `
        const getSettings = s => Object.assign({ repeatMode: 'interval', repeatEveryHours: 0, repeatTimes: 0 }, s.settings || {});
        const logs = [];
        const updateSession = async (id, fn) => { fn(session); return session; };
        const logToSession = (id, m) => logs.push(m);
        const clearRepeatNotification = () => {}, broadcastSessionList = () => {}, broadcastSessionStatus = () => {};
        const updateRepeatBadge = async () => {};
        ${grab(bg, 'skipDueRepeat')}
        return { skipDueRepeat, logs };`)(session, nextRepeatRun, nextRunNumbers);

    test('the run is gone, its number is used, the next one stays at the planned time', async () => {
        const s = done({ settings: { repeatTimes: 5, repeatMode: 'daily', repeatAt: '09:00' }, repeatDue: { plannedAt: PLANNED } });
        const { skipDueRepeat, logs } = make(s);
        const res = await skipDueRepeat('sess_1');
        expect(res.skipped).toBe(true);
        expect(s.settings.repeatTimes).toBe(4);
        expect(s.runNumber).toBe(3);
        expect(s.repeatDue).toBeNull();
        expect(new Date(res.nextRunAt).getHours()).toBe(9);                  // tomorrow 09:00 (now is later today)
        expect(logs[0]).toMatch(/^⏭️ Run 3 skipped \(planned .+\)\. Next run: .+\.$/);
    });

    test('skipping the last run ends the repeats', async () => {
        const s = done({ settings: { repeatTimes: 1, repeatMode: 'daily', repeatAt: '09:00' } });
        const { skipDueRepeat, logs } = make(s);
        const res = await skipDueRepeat('sess_1');
        expect(res.nextRunAt).toBeNull();
        expect(logs[0]).toContain('No more runs.');
    });
});

describe('wiring', () => {
    test('the watchdog asks or starts through handleDueRepeat and keeps the badge up to date', () => {
        const wd = grab(bg, 'watchdog');
        expect(wd).toContain('await handleDueRepeat(s, now)');
        expect(wd).toContain('await updateRepeatBadge()');
        expect(wd).not.toContain('await spawnNextRun(s)');
        const h = grab(bg, 'handleDueRepeat');
        expect(h).toContain('spawnNextRun(s, { startedBy: "schedule" })');
        expect(h).toContain('showRepeatNotification(s.id, text)');
        expect(h).toContain('notify(s.id, "attention"');
    });

    test('Start now / Skip / Remind reach the background, also from the notification', () => {
        expect(bg).toContain('case "REPEAT_START": return await startDueRepeat(p.sessionId, "user");');
        expect(bg).toContain('case "REPEAT_SKIP": return await skipDueRepeat(p.sessionId);');
        expect(bg).toContain('case "REPEAT_REMIND": return await remindDueRepeat(p.sessionId, 15);');
        expect(bg).toContain('chrome.notifications.onButtonClicked.addListener');
        expect(manifest.permissions).toContain('notifications');
    });

    test('runs open their tabs in a window of their own, closed when the study is finished or deleted', () => {
        expect(bg).toContain('const windowId = await runWindowFor(sessionId);');
        expect(bg).toContain('chrome.tabs.create({ windowId, url: phone ? "about:blank" : entryUrl, active: true }');
        expect(grab(bg, 'finishSession')).toContain('await closeRunWindow(sessionId)');
        expect(grab(bg, 'deleteSession')).toContain('await closeRunWindow(id)');
    });

    test('a started run records planned and actual start; the export carries it', () => {
        const spawn = grab(bg, 'spawnNextRun');
        expect(spawn).toContain('runInfo: { number: runNo, plannedStart: plannedAt || null, startedAt: Date.now(), startedBy }');
        const collectionSettings = new Function(`${grab(sp, 'collectionSettings')}\nreturn collectionSettings;`)();
        const c = collectionSettings({ settings: {}, metrics: {}, runInfo: { number: 3, plannedStart: PLANNED,
                                       startedAt: PLANNED + 65 * 60000, startedBy: 'user' } });
        expect(c.run).toEqual({ number: 3, planned_start: new Date(PLANNED).toISOString(),
                                started_at: new Date(PLANNED + 65 * 60000).toISOString(), started_by: 'user' });
        expect(collectionSettings({ settings: {}, metrics: {} }).run).toBeNull();
    });

    test('settings: new studies ask first, older ones keep starting by themselves', () => {
        expect(sp).toContain('<option value="ask">Before each run: ask me first</option>');
        expect(grab(bg, 'getSettings')).toContain('repeatStart: "auto", repeatAskIfLateMin: 30');
        expect(grab(sp, 'readBehaviorOpts')).toContain("repeatStart: document.getElementById(p + 'RepeatStart').value");
        const apply = new Function(`${grab(bg, 'applyRepeatSettings')}\nreturn applyRepeatSettings;`)();
        const st = {};
        apply(st, { repeatStart: 'ask', repeatAskIfLateMin: '45' });
        expect(st).toMatchObject({ repeatStart: 'ask', repeatAskIfLateMin: 45 });
        apply(st, { repeatStart: 'later', repeatAskIfLateMin: -1 });
        expect(st).toMatchObject({ repeatStart: 'ask', repeatAskIfLateMin: 45 });
    });

    test('the side panel shows a banner per due run with the three buttons', () => {
        expect(html).toContain('<div id="repeatDueList"></div>');
        const b = grab(sp, 'renderRepeatBanners');
        for (const act of ['REPEAT_START', 'REPEAT_SKIP', 'REPEAT_REMIND']) expect(b).toContain(`data-act="${act}"`);
        expect(b).toContain('ratRepeatDueText(');
        expect(grab(sp, 'renderList')).toContain('renderRepeatBanners(sessions)');
    });
});
