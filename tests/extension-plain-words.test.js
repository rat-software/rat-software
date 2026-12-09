/**
 * The side panel uses the same words as RAT (UX walk-through 2026-11-26): "study" instead of "study session",
 * result pages instead of SERP in labels, no UULE / Canonical jargon up front, and no "avoid captchas" goal
 * (RAT never works around captchas; researchers solve them themselves).
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const read = (f) => fs.readFileSync(path.join(EXT, f), 'utf8');
const html = read('sidepanel.html');
const js = read('sidepanel.js');
const help = read('help.js');

describe('plain words in the side panel', () => {
    test.each([
        'avoid captchas', 'Human-like', 'Study Session', 'Your Sessions', 'Create RAT Session', 'Session Name',
        'Canonical Name', 'Save SERP', 'SERPs & Storage', 'Upload Extension Archive',
    ])('no "%s" in the side panel', (old) => {
        expect(html).not.toContain(old);
        expect(js).not.toContain(old);
        expect(help).not.toContain(old);
    });

    test('the new labels are there', () => {
        for (const text of ['+ New Study', 'Your studies', 'Study name', 'Result page screenshots',
            'Save each result page (screenshot and HTML)', 'Upload extension results']) {
            expect(html).toContain(text);
        }
        expect(js).toContain('No studies yet.');
    });

    test('the field ids the code relies on stay the same', () => {
        for (const id of ['createSessionBtn', 'sessionList', 'saveSerp', 'editSaveSerp', 'confLoc', 'editConfLoc']) {
            expect(html).toContain(`id="${id}"`);
        }
    });
});

describe('phone versions are not called prototypes', () => {
    const engines = fs.readdirSync(path.join(EXT, 'engines')).filter(f => f.endsWith('.json') && f !== 'index.json');

    test('no "prototype" in the side panel, its help or the engine descriptions', () => {
        expect(html.toLowerCase()).not.toContain('prototype');
        expect(js.toLowerCase()).not.toContain('prototype');
        for (const f of engines) {
            const engine = JSON.parse(read(`engines/${f}`));
            expect(String((engine.engine || {}).description || '')).not.toMatch(/prototype/i);
        }
    });

    test('the device choice has no debugging-bar note; the bar is explained where it matters', () => {
        expect(js).not.toContain('keep the debugging bar open');
        expect(html).not.toContain("Keep Chrome's debugging bar open");
        const background = read('background.js');
        expect(background).toContain('The phone view ended because Chrome\'s bar \\"RAT started debugging this browser\\" was closed.');
        // line endings depend on the checkout (CRLF on Windows with core.autocrlf)
        expect(html.replace(/\r\n/g, '\n')).toContain('If the bar\n          is closed, the phone view ends and the page is not saved.');
    });
});
