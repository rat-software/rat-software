/**
 * Local test 2026-11-30 (Google "events in hamburg"): Google's floating "Frage stellen" box stood in the middle of
 * the full-page screenshot and covered lines of the AI overview. Before the screenshot the page goes to the top and
 * floating (fixed / sticky) elements are released; afterwards everything is restored, because the saved HTML is read
 * after the screenshot and must show the page as the search engine sent it.
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const content = fs.readFileSync(path.join(EXT, 'content.js'), 'utf8');
const background = fs.readFileSync(path.join(EXT, 'background.js'), 'utf8');

function source(code, name) {
    const start = code.indexOf(`function ${name}(`);
    const head = code.lastIndexOf('async ', start) === start - 6 ? start - 6 : start;
    let depth = 0, i = code.indexOf('{', start);
    for (; i < code.length; i++) { if (code[i] === '{') depth++; else if (code[i] === '}' && --depth === 0) break; }
    return code.slice(head, i + 1);
}

/** A tiny page: elements with a position, a box and an optional style attribute. */
function fakePage(specs) {
    const removed = [];
    const els = specs.map(s => {
        const attrs = new Map(s.style != null ? [['style', s.style]] : []);
        const set = new Map();
        return {
            name: s.name, spec: s, set,
            contains: (o) => o === undefined ? false : (s.children || []).includes(o.name),
            hasAttribute: (k) => attrs.has(k), getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
            setAttribute: (k, v) => attrs.set(k, String(v)), removeAttribute: (k) => attrs.delete(k), attrs,
            style: { setProperty: (k, v) => { set.set(k, v); attrs.set('style', [...set].map(([a, b]) => `${a}: ${b} !important`).join('; ')); } },
            getClientRects: () => [1], getBoundingClientRect: () => s.rect, closest: () => null,
        };
    });
    const byName = Object.fromEntries(els.map(e => [e.name, e]));
    els.forEach(e => { const kids = e.spec.children || []; e.contains = (o) => kids.includes(o.name); });
    let scrolled = null;
    const env = {
        window: { innerWidth: 1280, innerHeight: 800, scrollTo: (x, y) => { scrolled = [x, y]; } },
        document: {
            body: { querySelectorAll: () => els },
            documentElement: { offsetHeight: 0 },
            querySelectorAll: (sel) => sel === '[data-rat-float]' ? els.filter(e => e.attrs.has('data-rat-float'))
                : sel === '#rat-capture-style' ? [{ remove: () => removed.push('style') }]
                : els.filter(e => (e.spec.matches || []).includes(sel)),
        },
        getComputedStyle: (el) => ({ position: el.set.get('position') || el.spec.position || 'static',
                                     visibility: 'visible', display: el.set.get('display') || 'block', opacity: '1' }),
    };
    const code = [source(content, 'isVisible'), source(content, 'releaseFloating'), source(content, 'restoreFloating')].join('\n');
    const fns = new Function(...Object.keys(env), `${code}; return { releaseFloating, restoreFloating };`)(...Object.values(env));
    return { ...fns, byName, removed, scrolled: () => scrolled };
}

const box = (top, height, width = 600) => ({ top, left: 0, width, height });

describe('floating elements before the screenshot', () => {
    test('the page goes to the top first', () => {
        const page = fakePage([]);
        page.releaseFloating();
        expect(page.scrolled()).toEqual([0, 0]);
    });

    test('sticky stays in place, a fixed bar at the top goes to the page top, other fixed boxes are hidden', () => {
        const page = fakePage([
            { name: 'header', position: 'fixed', rect: box(0, 70, 1280) },
            { name: 'askBox', position: 'fixed', rect: box(560, 60) },          // the "Frage stellen" box
            { name: 'stickyPanel', position: 'sticky', rect: box(300, 200, 300), style: 'top: 80px' },
            { name: 'result', position: 'static', rect: box(400, 120) },
        ]);
        expect(page.releaseFloating()).toBe(3);
        expect(page.byName.header.set.get('position')).toBe('absolute');
        expect(page.byName.askBox.set.get('display')).toBe('none');
        expect(page.byName.stickyPanel.set.get('position')).toBe('static');
        expect(page.byName.result.set.size).toBe(0);
    });

    test("a side bar from the top of the window is shown once at the top (Google's left bar)", () => {
        const page = fakePage([{ name: 'rail', position: 'fixed', rect: box(0, 800, 64) }]);
        expect(page.releaseFloating()).toBe(1);
        expect(page.byName.rail.set.get('position')).toBe('absolute');
        expect(page.byName.rail.set.has('display')).toBe(false);
    });

    test('a layer that covers most of the window holds the page itself and is left alone', () => {
        const page = fakePage([{ name: 'app', position: 'fixed', rect: box(0, 800, 1280) }]);
        expect(page.releaseFloating()).toBe(0);
        expect(page.byName.app.set.size).toBe(0);
    });

    test('what floats inside such a layer is still handled (Google: the logo of the left bar)', () => {
        const page = fakePage([
            { name: 'layer', position: 'fixed', rect: box(0, 800, 1280), children: ['logo'] },
            { name: 'logo', position: 'sticky', rect: box(32, 44, 92) },
        ]);
        expect(page.releaseFloating()).toBe(1);
        expect(page.byName.layer.set.size).toBe(0);
        expect(page.byName.logo.set.get('position')).toBe('static');
    });

    test("the engine's headers: a fixed one goes to the top, one in the flow of the page stays (Bing on phones)", () => {
        const page = fakePage([
            { name: 'bingHeader', position: 'static', rect: box(0, 120, 1280), matches: ['#b_header'] },
            { name: 'bigFixedHeader', position: 'fixed', rect: box(0, 800, 1280), matches: ['header'] },
        ]);
        expect(page.releaseFloating(['#b_header', 'header', 'not a [valid selector'])).toBe(1);
        expect(page.byName.bingHeader.set.size).toBe(0);
        expect(page.byName.bigFixedHeader.set.get('position')).toBe('absolute');
        page.restoreFloating();
        expect(page.byName.bigFixedHeader.attrs.has('style')).toBe(false);
    });

    test('only the outermost floating element is changed', () => {
        const page = fakePage([
            { name: 'outer', position: 'fixed', rect: box(600, 80), children: ['inner'] },
            { name: 'inner', position: 'sticky', rect: box(610, 40) },
        ]);
        expect(page.releaseFloating()).toBe(1);
        expect(page.byName.inner.set.size).toBe(0);
    });

    test('afterwards every element gets its own style attribute back, the header style is removed', () => {
        const page = fakePage([
            { name: 'askBox', position: 'fixed', rect: box(560, 60) },
            { name: 'stickyPanel', position: 'sticky', rect: box(300, 200, 300), style: 'top: 80px' },
        ]);
        page.releaseFloating();
        expect(page.restoreFloating()).toBe(2);
        expect(page.byName.askBox.attrs.has('style')).toBe(false);
        expect(page.byName.stickyPanel.attrs.get('style')).toBe('top: 80px');
        [page.byName.askBox, page.byName.stickyPanel].forEach(e => expect(e.attrs.has('data-rat-float')).toBe(false));
        expect(page.removed).toEqual(['style']);
    });
});

describe('order of the capture', () => {
    const capture = source(background, 'captureFullPage');
    const dims = content.slice(content.indexOf('if (msg.action === "GET_DIMENSIONS")'), content.indexOf('if (msg.action === "RESTORE_AFTER_CAPTURE")'));

    test('released when the screenshot is prepared, with the engine headers; no style sheet any more', () => {
        const call = 'releaseFloating((config && config.behavior && config.behavior.stickyHeaderSelectors) || []);';
        expect(dims.indexOf(call)).toBeGreaterThan(dims.indexOf('restoreFloating();'));
        expect(dims.indexOf(call)).toBeLessThan(dims.indexOf('sendResponse({ width:'));
        expect(dims).not.toContain('position: absolute !important; }');
    });

    test('restored after the screenshot, also when it fails, before the HTML is read', () => {
        expect(capture).toMatch(/try \{\s*return await captureWithCdp\(tabId, engineConfig\);\s*\} finally \{\s*await sendToTab\(tabId, \{ action: "RESTORE_AFTER_CAPTURE" \}/);
        expect(content).toContain('sendResponse({ restored: restoreFloating() });');
        const loop = background.slice(background.indexOf('screenshotData = await captureFullPage('));
        expect(loop.indexOf('captureFullPage(')).toBeLessThan(loop.indexOf('action: "SCRAPE_SERP"'));
    });
});
