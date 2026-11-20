/**
 * In-tool help of the side panel (extension 2.4.2): Help view with sections, links into it, a tour on the
 * first start only, the next step in the status box. All in English and offline.
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const html = fs.readFileSync(path.join(EXT, 'sidepanel.html'), 'utf8');
const help = fs.readFileSync(path.join(EXT, 'help.js'), 'utf8');
const sp = fs.readFileSync(path.join(EXT, 'sidepanel.js'), 'utf8');

const SECTIONS = ['start', 'running', 'captchas', 'export', 'backup', 'recapture', 'options', 'trouble'];

test('the Help view has every section and the table of contents points to them', () => {
    expect(html).toContain('<div id="helpView" class="view">');
    SECTIONS.forEach(s => {
        expect(html).toContain(`id="help-${s}"`);
        expect(html).toContain(`href="#help-${s}"`);
    });
});

test('every link into the help names an existing section', () => {
    const targets = [...(html + help + sp).matchAll(/data-help="([a-z]+)"/g)].map(m => m[1]);
    expect(targets.length).toBeGreaterThan(5);
    targets.forEach(t => expect(SECTIONS).toContain(t));
});

test('help is loaded after the side panel script and reachable from every main view', () => {
    expect(html.indexOf('<script src="help.js"></script>')).toBeGreaterThan(html.indexOf('<script src="sidepanel.js"></script>'));
    expect(html).toContain('id="helpBtn"');
    expect((html.match(/help-open-btn/g) || []).length).toBeGreaterThanOrEqual(3);      // start page, create, study
    const [major, minor, patch] = JSON.parse(fs.readFileSync(path.join(EXT, 'manifest.json'), 'utf8')).version.split('.').map(Number);
    expect(major * 10000 + minor * 100 + patch).toBeGreaterThanOrEqual(20402);           // help since 2.4.2
});

test('the help says that RAT never solves captchas', () => {
    expect(html).toContain('<b>RAT never solves captchas.</b>');
});

test('the tour starts only on the first start without studies and is remembered', () => {
    const fn = help.slice(help.indexOf('function maybeStartTour'));
    expect(fn).toContain('(sessions && sessions.length)');
    expect(fn).toContain('localStorage.getItem(RAT_TOUR_DONE)');
    expect(help).toContain('localStorage.setItem(RAT_TOUR_DONE');
    expect(sp).toContain("if (typeof maybeStartTour === 'function') maybeStartTour(sessions);");
    TOUR_IDS().forEach(id => expect(html).toContain(`id="${id}"`));
});

function TOUR_IDS() {
    return [...help.matchAll(/\{ el: '([A-Za-z]+)'/g)].map(m => m[1]);
}

test('the status box shows the next step', () => {
    expect(sp).toContain("if (typeof renderNextStep === 'function') renderNextStep(data);");
    expect(html).toContain('id="nextStepHint"');
    ['DONE', 'PAUSED_CAPTCHA'].forEach(s => expect(help).toContain(`data.status === '${s}'`));
});

test('no German words in the help (researcher interface is English)', () => {
    const view = html.slice(html.indexOf('<div id="helpView"'), html.indexOf('<div id="tourCard"'));
    [' und ', ' der ', ' die ', ' nicht ', 'Studie'].forEach(w => expect(view).not.toContain(w));
});
