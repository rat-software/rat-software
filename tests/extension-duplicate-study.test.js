/**
 * Duplicate a study and import a study design (extension 2.8.0):
 * - both open the form "New study" with the set-up (name, queries, engines, limits, options), never results,
 *   progress, proxies or the webhook
 * - a name that is taken in this browser gets the next free number ("Coffee #2"); repeat runs ("Coffee (run 2)")
 *   and earlier copies count as the same study
 */
const fs = require('fs');
const path = require('path');
const fc = require('fast-check');

const sp = fs.readFileSync(path.resolve(__dirname, '../rat-extension/sidepanel.js'), 'utf8');
const html = fs.readFileSync(path.resolve(__dirname, '../rat-extension/sidepanel.html'), 'utf8');

function grab(src, name) {
    const start = src.indexOf(`function ${name}(`);
    if (start < 0) throw new Error(`function ${name} not found`);
    let depth = 0, i = src.indexOf('{', start);
    for (; i < src.length; i++) { if (src[i] === '{') depth++; else if (src[i] === '}' && --depth === 0) break; }
    return src.slice(start, i + 1);
}

const { nextStudyName, studyFormValues, sanitizeStudyDesign } = new Function(
    `${grab(sp, 'nextStudyName')}\n${grab(sp, 'studyFormValues')}\n${grab(sp, 'sanitizeStudyDesign')}
return { nextStudyName, studyFormValues, sanitizeStudyDesign };`)();

describe('nextStudyName', () => {
    test('a free name stays as it is', () => {
        expect(nextStudyName('Coffee', [])).toBe('Coffee');
        expect(nextStudyName('Coffee #2', ['Coffee'])).toBe('Coffee #2');     // e.g. imported on another computer
        expect(nextStudyName('  Tea ', ['Coffee'])).toBe('Tea');
        expect(nextStudyName('', [])).toBe('Study');
    });

    test('a taken name gets the next free number', () => {
        expect(nextStudyName('Coffee', ['Coffee'])).toBe('Coffee #2');
        expect(nextStudyName('Coffee', ['Coffee', 'Coffee #2'])).toBe('Coffee #3');
        expect(nextStudyName('Coffee', ['Coffee', 'Coffee #3'])).toBe('Coffee #2');      // the first gap
    });

    test('copies of copies and of repeat runs count as the same study', () => {
        expect(nextStudyName('Coffee #2', ['Coffee', 'Coffee #2'])).toBe('Coffee #3');   // not "Coffee #2 #2"
        expect(nextStudyName('Coffee (run 2)', ['Coffee', 'Coffee (run 2)'])).toBe('Coffee #2');
    });

    test('the result is never a name that is taken', () => {
        fc.assert(fc.property(
            fc.string({ maxLength: 12 }),
            fc.array(fc.string({ maxLength: 15 }), { maxLength: 15 }),
            (name, taken) => !taken.map(t => t.trim()).includes(nextStudyName(name, taken))
        ));
    });
});

describe('studyFormValues', () => {
    const configA = { engineId: 'google', engineName: 'Google', countryCode: 'de', langCode: 'de', device: 'desktop' };
    const configB = { engineId: 'bing_mobile', engineName: 'Bing', countryCode: 'de', langCode: 'de', device: 'mobile' };
    const session = {
        id: 'sess_1', name: 'Coffee (run 2)', baseName: 'Coffee', runNumber: 2, status: 'DONE',
        globalCount: 20, limitType: 'PAGES', delays: { min: 7000, max: 21000 },
        originalQueries: ['coffee', 'espresso', 'decaf'], originalConfigs: [configA, configB],
        tasks: [
            { term: 'coffee', config: configA, status: 'DONE', pages: [{ url: 'x' }], totalOrganic: 9 },
            { term: 'coffee', config: configB, status: 'DONE', pages: [], totalOrganic: 3 },
            { term: 'espresso', config: configA, status: 'FAILED', pages: [] },
            { term: 'espresso', config: configB, status: 'DONE', pages: [] },
            { term: 'decaf', config: configA, status: 'CANCELLED', pages: [] },
            { term: 'decaf', config: configB, status: 'CANCELLED', pages: [] }
        ],
        settings: {
            saveSerp: true, serpLimit: 30, useProxies: true, proxyList: ['http://user:secret@proxy:8080'],
            proxyMode: 'gateway', proxyUsernameTemplate: 'user-{session}', webhookUrl: 'https://hooks.example/x',
            behavior: { humanPacing: true, shuffle: true, breakEvery: 25 }, maxCaptchaRounds: 4,
            repeatEveryHours: 24, repeatTimes: 3
        },
        metrics: { pages: 12 }, logs: ['started'], nextRunAt: 123
    };

    test('takes over the set-up of the study', () => {
        const v = studyFormValues(session);
        expect(v.name).toBe('Coffee');                                   // the study, not the repeat run
        expect(v.queries).toEqual(['coffee', 'espresso']);                // "decaf" was removed (cancelled)
        expect(v.configs).toEqual([configA, configB]);
        expect(v.limit).toBe(20);
        expect(v.limitType).toBe('PAGES');
        expect(v.delaysSec).toEqual({ min: 7, max: 21 });
        expect(v.saveSerp).toBe(true);
        expect(v.serpLimit).toBe(30);
        // repeat settings incl. the kind and time (extension 2.9.0); older studies: every X hours
        expect(v.options).toEqual({ behavior: { humanPacing: true, shuffle: true, breakEvery: 25 },
                                    maxCaptchaRounds: 4, repeatEveryHours: 24, repeatTimes: 3,
                                    repeatMode: 'interval', repeatAt: '09:00', repeatWeekday: 1,
                                    repeatStart: 'ask', repeatAskIfLateMin: 30, webhookUrl: '' });
    });

    test('never results, progress, proxies or the webhook', () => {
        const text = JSON.stringify(studyFormValues(session));
        for (const secret of ['secret', 'proxy:8080', 'hooks.example', 'user-{session}', 'totalOrganic', '"pages"',
                              'metrics', 'nextRunAt', 'started', 'sess_1']) {
            expect(text).not.toContain(secret);
        }
    });

    test('the original study is not changed', () => {
        const before = JSON.stringify(session);
        const v = studyFormValues(session);
        v.configs[0].engineName = 'changed';
        v.queries.push('new');
        expect(JSON.stringify(session)).toBe(before);
    });

    test('a study design file (job file) gives the same values', () => {
        const design = sanitizeStudyDesign(session);
        const v = studyFormValues(sanitizeStudyDesign(JSON.parse(JSON.stringify(design))));
        expect(v.name).toBe('Coffee');
        expect(v.queries).toEqual(['coffee', 'espresso']);
        expect(v.configs).toEqual([configA, configB]);
        expect(JSON.stringify(v)).not.toContain('secret');
    });

    test('older designs without originalQueries / originalConfigs use their tasks', () => {
        const v = studyFormValues({ name: 'Old', tasks: [
            { term: 'a', config: configA, status: 'OPEN' }, { term: 'a', config: configB, status: 'OPEN' },
            { term: 'b', config: configA, status: 'OPEN' }] });
        expect(v.queries).toEqual(['a', 'b']);
        expect(v.configs).toEqual([configA, configB]);
        expect(v.limitType).toBe('RESULTS');
        expect(v.delaysSec).toEqual({ min: null, max: null });
    });
});

describe('side panel', () => {
    test('a study has a Duplicate button that opens the form "New study"', () => {
        expect(html).toContain('id="duplicateStudyBtn"');
        const start = sp.indexOf("getElementById('duplicateStudyBtn').addEventListener");
        const block = sp.slice(start, start + 700);
        expect(block).toContain('localGetSession(currentSessionId)');
        expect(block).toContain('openStudyForm(studyFormValues(s)');
    });

    test('import no longer stores the study directly but opens the form', () => {
        const fn = grab(sp, 'performImportStudyDesign');
        expect(fn).toContain('openStudyForm(values');
        expect(fn).not.toContain('store.put(');
    });

    test('the form numbers a taken name and says what was not copied', () => {
        const fn = grab(sp, 'openStudyForm');
        expect(fn).toContain('nextStudyName(values.name, names)');
        expect(fn).toContain('Proxies and the webhook are never copied');
        expect(html).toContain('id="createFromNote"');
        expect(grab(sp, 'resetCreateForm')).toContain("getElementById('createFromNote').style.display = 'none'");
    });
});
