/**
 * Local test 2026-11-30 (Google on phones): "Mehr anzeigen" under the AI overview opened a full-screen view, and
 * "Mehr anzeigen" in the knowledge panel a sheet over a grey backdrop; the screenshot showed that view instead of
 * the result page. After every expand click the extension now compares the page with before and closes such a
 * view (Escape, back, a close button, else the result page is loaded again).
 * Also: Google (mobile) finds its AI overview in ".FkX2oe > .mZJni" (the desktop block .pWvJNd is missing there).
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const read = (f) => fs.readFileSync(path.join(EXT, f), 'utf8');
const background = read('background.js');
const content = read('content.js');
const human = read('lib/human.js');

function source(code, name) {
    const start = code.indexOf(`function ${name}(`);
    const head = code.lastIndexOf('async ', start) === start - 6 ? start - 6 : start;
    let depth = 0, i = code.indexOf('{', start);
    for (; i < code.length; i++) { if (code[i] === '{') depth++; else if (code[i] === '}' && --depth === 0) break; }
    return code.slice(head, i + 1);
}

const openedView = new Function(`${source(background, 'openedView')}; return openedView;`)();
const page = { url: 'https://www.google.de/search?q=x', locked: false, layers: 0, results: 9 };

describe('an expand click that opened another view', () => {
    test('expanding in the page is no new view', () => {
        expect(openedView(page, { ...page })).toBe(false);
        expect(openedView(page, { ...page, url: page.url + '#frag' })).toBe(false);     // the address alone is no sign
    });
    test('the results disappeared, the page is locked, or a large layer appeared', () => {
        expect(openedView(page, { ...page, results: 0 })).toBe(true);
        expect(openedView(page, { ...page, locked: true })).toBe(true);
        expect(openedView(page, { ...page, layers: 1 })).toBe(true);
    });
    test('a page without results before is not judged by them; missing states change nothing', () => {
        expect(openedView({ ...page, results: 0 }, { ...page, results: 0 })).toBe(false);
        expect(openedView(null, page)).toBe(false);
        expect(openedView(page, null)).toBe(false);
    });
});

/** closeOpenedView with a fake tab: `states` are the page states the content script reports one after another. */
async function runClose(states, button = '') {
    const calls = [];
    let n = 0;
    const env = {
        sendToTab: async (tabId, msg) => {
            if (msg.action === 'VIEW_STATE') return states[Math.min(n++, states.length - 1)];
            if (msg.action === 'CLOSE_VIEW') { calls.push('button'); return { clicked: button }; }
            return null;
        },
        cdpPressSpecial: async (tabId, key) => calls.push(key),
        sleep: async () => { },
        chrome: { tabs: { goBack: async () => calls.push('back'), update: async (id, p) => calls.push('reload ' + p.url) },
                  scripting: { executeScript: async () => calls.push('inject') } },
        waitForTabSmart: async () => { },
    };
    const code = [source(background, 'openedView'), source(background, 'closeOpenedView')].join('\n');
    const fn = new Function(...Object.keys(env), `${code}; return closeOpenedView;`)(...Object.values(env));
    const how = await fn(1, {}, page, 'https://www.google.de/search?q=x&gl=de');
    return { how, calls };
}

describe('closing the view', () => {
    const open = { ...page, results: 0, locked: true };
    test('Escape first', async () => {
        expect(await runClose([page])).toEqual({ how: 'Escape', calls: ['Escape'] });
    });
    test('back only when the address changed', async () => {
        expect(await runClose([{ ...open, url: page.url + '#ai' }, page])).toEqual({ how: 'back', calls: ['Escape', 'back'] });
        const r = await runClose([open, page], 'Schließen');
        expect(r.calls).not.toContain('back');
        expect(r.how).toBe('button "Schließen"');
    });
    test('else the results page is loaded again', async () => {
        const r = await runClose([open], '');
        expect(r.how).toBe('reload');
        expect(r.calls).toEqual(['Escape', 'button', 'reload https://www.google.de/search?q=x&gl=de', 'inject']);
    });
    test('Escape is a key of the trusted input', () => {
        expect(human).toContain('Escape: { key: "Escape", code: "Escape", vk: 27 }');
    });
});

describe('in the expand step', () => {
    const expand = source(background, 'trustedExpand');
    test('the page is compared before and after every click', () => {
        expect(expand.indexOf('action: "VIEW_STATE"')).toBeLessThan(expand.indexOf('clickVerifiedTarget('));
        expect(expand).toContain('if (openedView(before, after)) {');
        expect(expand).toContain('const how = await closeOpenedView(tabId, engineConfig, before, startUrl);');
        expect(expand).toContain('if (how === "reload") break;');
        expect(background).toContain('await trustedExpand(tabId, engineConfig, guard, log, startUrl);');
    });
});

/** viewState and clickCloseButton of the content script on a tiny page. */
function fakeDom(specs, docState = {}) {
    const clicked = [];
    const els = specs.map(s => ({
        spec: s, tagName: (s.tag || 'div').toUpperCase(), innerText: s.text || '', title: '',
        getAttribute: (k) => (s.attrs || {})[k] ?? null, contains: (o) => (s.children || []).includes(o.spec.name),
        closest: (sel) => (sel === 'a' && s.inLink ? { getAttribute: () => s.inLink } : null),
        getClientRects: () => [1], getBoundingClientRect: () => s.rect || { top: 0, left: 0, width: 100, height: 40 },
        click: () => clicked.push(s.name),
    }));
    const env = {
        window: { innerWidth: 400, innerHeight: 800 },
        location: { href: 'https://www.google.de/search?q=x' },
        document: {
            documentElement: { name: 'html' }, body: { name: 'body', querySelectorAll: () => els },
            querySelectorAll: (sel) => sel === '.result' ? els.filter(e => e.spec.result) : els,
        },
        getComputedStyle: (el) => (el.name === 'html' || el.name === 'body')
            ? { overflowY: docState.locked ? 'hidden' : 'visible' }
            : { position: el.spec.position || 'static', visibility: 'visible', display: el.spec.hidden ? 'none' : 'block', opacity: '1' },
    };
    const code = [source(content, 'isVisible'), source(content, 'viewState'), source(content, 'clickCloseButton')].join('\n');
    return { ...new Function(...Object.keys(env), `${code}; return { viewState, clickCloseButton };`)(...Object.values(env)), clicked };
}

describe('the page state in the content script', () => {
    const config = { selectors: { organic: { container: '.result' } } };
    test('results, a full-screen layer with text and a locked page are seen', () => {
        const d = fakeDom([
            { name: 'r1', result: true }, { name: 'r2', result: true, hidden: true },
            { name: 'sheet', position: 'fixed', text: 'Ein iPhone ist eine Smartphone-Reihe von Apple', rect: { top: 0, left: 0, width: 400, height: 800 } },
            { name: 'emptyLayer', position: 'fixed', text: '', rect: { top: 0, left: 0, width: 400, height: 800 } },
            { name: 'smallBar', position: 'fixed', text: 'Ein kleiner Balken mit genug Text', rect: { top: 760, left: 0, width: 400, height: 40 } },
        ], { locked: true });
        expect(d.viewState(config)).toEqual({ url: 'https://www.google.de/search?q=x', locked: true, layers: 1, results: 1 });
    });
    test('a close button is clicked by its label in many languages, a link to another page never', () => {
        const d = fakeDom([
            { name: 'external', tag: 'a', attrs: { 'aria-label': 'Close', href: 'https://example.org' }, inLink: 'https://example.org' },
            { name: 'more', tag: 'button', text: 'Mehr anzeigen' },
            { name: 'close', tag: 'button', attrs: { 'aria-label': 'Schließen' } },
        ]);
        expect(d.clickCloseButton()).toBe('Schließen');
        expect(d.clicked).toEqual(['close']);
        const d2 = fakeDom([{ name: 'x', tag: 'button', text: '✕' }, { name: 'fr', tag: 'button', attrs: { 'aria-label': 'Fermer la vue' } }]);
        expect(d2.clickCloseButton()).toBe('✕');
        expect(fakeDom([{ name: 'none', tag: 'button', text: 'Weiter' }]).clickCloseButton()).toBe('');
    });
});

describe('AI overview on Google phones', () => {
    test.each(['google_mobile.json', 'google_not_personalized_mobile.json'])('%s', (f) => {
        const ai = JSON.parse(read(`engines/${f}`)).selectors.ai_overview;
        expect(ai.container).toBe('.pWvJNd, .FkX2oe > .mZJni');
        expect(ai.text.selector).toBe('.pWvJNd, .FkX2oe > .mZJni');
        expect(ai.text.elementsToRemove).toEqual(expect.arrayContaining(['.ftmDed', '.ejIOq']));   // its source panel
        expect(ai.excludeContainers).toContain('.related-question-pair');
    });
});
