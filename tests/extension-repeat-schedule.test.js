/**
 * Repeat a study at a fixed time (extension 2.9.0): besides "every X hours after a run ended", a study can repeat
 * every day at HH:MM or every week on a weekday at HH:MM (local time), so the waves of a study start at the same
 * time of day. Before, the start moved with the length of every run.
 */
const fs = require('fs');
const path = require('path');

const bg = fs.readFileSync(path.resolve(__dirname, '../rat-extension/background.js'), 'utf8');
const sp = fs.readFileSync(path.resolve(__dirname, '../rat-extension/sidepanel.js'), 'utf8');

function grab(src, name) {
    const start = src.indexOf(`function ${name}(`);
    if (start < 0) throw new Error(`function ${name} not found`);
    let depth = 0, i = src.indexOf(') {', start) + 2;            // after the parameters (they may contain "{}")
    for (; i < src.length; i++) { if (src[i] === '{') depth++; else if (src[i] === '}' && --depth === 0) break; }
    return src.slice(start, i + 1);
}

const { nextRepeatRun, applyRepeatSettings } = new Function(
    `${grab(bg, 'nextRepeatRun')}\n${grab(bg, 'applyRepeatSettings')}\nreturn { nextRepeatRun, applyRepeatSettings };`)();

const at = (y, mo, d, h, mi) => new Date(y, mo - 1, d, h, mi).getTime();      // local time, like the extension
const WED_1030 = at(2026, 12, 9, 10, 30);                                       // Wednesday, 9 Dec 2026, 10:30

describe('nextRepeatRun', () => {
    test('no more runs or no repeat: null', () => {
        expect(nextRepeatRun(WED_1030, { repeatTimes: 0, repeatMode: 'daily', repeatAt: '09:00' })).toBeNull();
        expect(nextRepeatRun(WED_1030, { repeatTimes: 3, repeatMode: 'interval', repeatEveryHours: 0 })).toBeNull();
        expect(nextRepeatRun(WED_1030, null)).toBeNull();
    });

    test('every X hours counts from the end of the run, as before (also for older studies without a mode)', () => {
        expect(nextRepeatRun(WED_1030, { repeatTimes: 2, repeatEveryHours: 24 })).toBe(WED_1030 + 24 * 3600000);
        expect(nextRepeatRun(WED_1030, { repeatTimes: 2, repeatMode: 'interval', repeatEveryHours: 1.5 }))
            .toBe(WED_1030 + 1.5 * 3600000);
    });

    test('every day at a time: today if still ahead, else tomorrow', () => {
        const daily = t => ({ repeatTimes: 5, repeatMode: 'daily', repeatAt: t });
        expect(nextRepeatRun(WED_1030, daily('14:00'))).toBe(at(2026, 12, 9, 14, 0));
        expect(nextRepeatRun(WED_1030, daily('09:00'))).toBe(at(2026, 12, 10, 9, 0));
        expect(nextRepeatRun(WED_1030, daily('10:30'))).toBe(at(2026, 12, 10, 10, 30));     // now is not "ahead"
        expect(nextRepeatRun(at(2026, 12, 31, 23, 0), daily('6:05'))).toBe(at(2027, 1, 1, 6, 5));
    });

    test('a long run that ends after the time starts the next one the next day at that time, not at once', () => {
        const ended = at(2026, 12, 9, 9, 40);                      // run started 9:00 and took 40 minutes
        expect(nextRepeatRun(ended, { repeatTimes: 5, repeatMode: 'daily', repeatAt: '09:00' })).toBe(at(2026, 12, 10, 9, 0));
    });

    test('every week on a weekday at a time', () => {
        const weekly = (day, t) => ({ repeatTimes: 4, repeatMode: 'weekly', repeatWeekday: day, repeatAt: t });
        expect(nextRepeatRun(WED_1030, weekly(1, '09:00'))).toBe(at(2026, 12, 14, 9, 0));      // next Monday
        expect(nextRepeatRun(WED_1030, weekly(3, '18:00'))).toBe(at(2026, 12, 9, 18, 0));      // today, later
        expect(nextRepeatRun(WED_1030, weekly(3, '09:00'))).toBe(at(2026, 12, 16, 9, 0));      // today, passed
        expect(nextRepeatRun(WED_1030, weekly(0, '20:00'))).toBe(at(2026, 12, 13, 20, 0));     // Sunday
    });

    test('an invalid time or weekday does not schedule anything', () => {
        expect(nextRepeatRun(WED_1030, { repeatTimes: 2, repeatMode: 'daily', repeatAt: '25:00' })).toBeNull();
        expect(nextRepeatRun(WED_1030, { repeatTimes: 2, repeatMode: 'daily', repeatAt: '' })).toBeNull();
        expect(nextRepeatRun(WED_1030, { repeatTimes: 2, repeatMode: 'weekly', repeatAt: '09:00', repeatWeekday: 7 })).toBeNull();
    });
});

describe('settings', () => {
    test('applyRepeatSettings keeps only valid values', () => {
        const st = { repeatMode: 'interval', repeatAt: '09:00', repeatWeekday: 1 };
        applyRepeatSettings(st, { repeatMode: 'weekly', repeatAt: '07:15', repeatWeekday: '5', repeatTimes: '3' });
        expect(st).toMatchObject({ repeatMode: 'weekly', repeatAt: '07:15', repeatWeekday: 5, repeatTimes: 3 });
        applyRepeatSettings(st, { repeatMode: 'hourly', repeatAt: 'soon', repeatWeekday: 9 });
        expect(st).toMatchObject({ repeatMode: 'weekly', repeatAt: '07:15', repeatWeekday: 5 });
    });

    test('every place that planned the next run uses nextRepeatRun', () => {
        expect(bg).not.toContain('Date.now() + st.repeatEveryHours * 3600000');
        expect(grab(bg, 'finishSession')).toContain('nextRepeatRun(Date.now(), st)');
        expect(grab(bg, 'spawnNextRun')).toContain('nextRepeatRun(Date.now(), st) === null');
        expect(grab(bg, 'updateSessionBehavior')).toContain('applyRepeatSettings(st, payload)');
        expect(grab(bg, 'createNewSession')).toContain('applyRepeatSettings(settings, payload)');
    });

    test('the form has the kind, weekday and time, and sends them', () => {
        for (const id of ['RepeatMode', 'RepeatWeekday', 'RepeatAt', 'RepeatHours', 'RepeatTimes']) {
            expect(sp).toContain('id="${p}' + id + '"');
        }
        const read = grab(sp, 'readBehaviorOpts');
        expect(read).toContain("repeatMode: document.getElementById(p + 'RepeatMode').value");
        expect(read).toContain("repeatAt:");
        expect(read).toContain("repeatWeekday: num('RepeatWeekday', 1)");
        expect(grab(sp, 'fillBehaviorOpts')).toContain('showRepeatFields(p)');
    });
});
