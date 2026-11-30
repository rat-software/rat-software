/**
 * Local test 2026-11-27 (Google "kaffee"): the extension scrolls with real wheel events while the mouse rests at
 * one point. When the local map passed under the mouse, the map took the wheel: the page stood still and the map
 * zoomed in step by step (screenshot: a green, extremely zoomed-in map). Now the mouse is moved to a free point
 * before every wheel step, and where there is none the page is scrolled by script.
 * Also: desktop screenshots are taken at a fixed width (1280 px) instead of the width of the browser window, and the
 * side panel's start buttons sit in one grid (same size at the narrowest panel).
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const read = (f) => fs.readFileSync(path.join(EXT, f), 'utf8');
const background = read('background.js');
const content = read('content.js');
const panel = read('sidepanel.html');

function source(code, name) {
    const start = code.indexOf(`function ${name}(`);
    const head = code.lastIndexOf('async ', start) === start - 6 ? start - 6 : start;
    let depth = 0, i = code.indexOf('{', start);
    for (; i < code.length; i++) { if (code[i] === '{') depth++; else if (code[i] === '}' && --depth === 0) break; }
    return code.slice(head, i + 1);
}

/** trustedScroll with fake page metrics: the mouse rests at (300, 250); free points come from `points`. */
function runScroll(points) {
    const calls = [];
    let scrollY = 0, step = 0;
    const page = { scrollHeight: 3000, innerHeight: 700 };
    const env = {
        mousePos: new Map([[1, { x: 300, y: 250 }]]),
        sendToTab: async (tabId, msg) => {
            calls.push(['metrics', msg.payload && msg.payload.mouse]);
            return { ...page, scrollY, wheelPoint: points(step++) };
        },
        cdpMouseMove: async (tabId, p) => { calls.push(['move', p]); env.mousePos.set(tabId, p); },
        cdpWheelScroll: async (tabId, px, dir) => { calls.push(['wheel', dir]); scrollY = Math.max(0, scrollY + px * dir); },
        cdpSend: async (tabId, method, params) => {
            calls.push(['script', params.expression]);
            const px = Number(/scrollBy\(0, (-?\d+)\)/.exec(params.expression)[1]);
            scrollY = Math.max(0, scrollY + px);
        },
        sleep: async () => { }, rndInt: (a) => a, lognormalMs: () => 0,
    };
    const code = [source(background, 'metricsForWheel'), source(background, 'scriptScroll'), source(background, 'trustedScroll')].join('\n');
    const fn = new Function(...Object.keys(env), `${code}; return trustedScroll;`)(...Object.values(env));
    return fn(1).then(() => calls);
}

describe('wheel scrolling never over a map', () => {
    test('the mouse moves to the free point before the wheel turns', async () => {
        const calls = await runScroll(() => ({ x: 26, y: 262 }));
        const firstWheel = calls.findIndex(c => c[0] === 'wheel');
        const move = calls.findIndex(c => c[0] === 'move');
        expect(move).toBeGreaterThanOrEqual(0);
        expect(move).toBeLessThan(firstWheel);
        expect(calls[move][1]).toEqual({ x: 26, y: 262 });
        expect(calls.filter(c => c[0] === 'move')).toHaveLength(1);       // stays there while it is free
    });

    test('the mouse position is sent along, so the page can check it', async () => {
        const calls = await runScroll(() => ({ x: 300, y: 250 }));
        expect(calls[0]).toEqual(['metrics', { x: 300, y: 250 }]);
        expect(calls.some(c => c[0] === 'move')).toBe(false);             // already free: no movement
    });

    test('no free point: the page is scrolled by script, never by wheel', async () => {
        const calls = await runScroll(() => null);
        expect(calls.some(c => c[0] === 'wheel')).toBe(false);
        expect(calls.some(c => c[0] === 'script')).toBe(true);
    });

    test('the page reports a free point for the wheel', () => {
        expect(content).toContain('wheelPoint: safeWheelPoint(at ? at.x : null, at ? at.y : null)');
        const check = source(content, 'wheelScrollsPage');
        for (const part of ['img|canvas|iframe', "role') === 'application'", 'overflowY', 'querySelectorAll(\'img, canvas\')']) {
            expect(check).toContain(part);
        }
    });
});

describe('desktop screenshots in a fixed width', () => {
    // captureFullPage prepares the page; captureWithCdp sets the width and takes the picture
    const capture = source(background, 'captureFullPage') + '\n' + source(background, 'captureWithCdp');

    test('1280 px wide, scale 1, cleared afterwards', () => {
        expect(background).toContain('const RAT_DESKTOP_CAPTURE_WIDTH = 1280;');
        expect(capture).toContain('width: RAT_DESKTOP_CAPTURE_WIDTH');
        expect(capture).toContain('deviceScaleFactor: 1, mobile: false');
        expect(capture).toContain('Emulation.clearDeviceMetricsOverride');
        expect(capture.indexOf('setDeviceMetricsOverride')).toBeLessThan(capture.indexOf('Page.captureScreenshot'));
    });

    test('phone engines keep their phone emulation', () => {
        expect(capture).toContain('const desktop = !engineDevice(engineConfig);');
        expect(capture).toMatch(/if \(desktop\) \{\s*const m = await sendToTab/);
    });
});

describe('side panel start buttons', () => {
    test('one grid with the same size for all buttons', () => {
        expect(panel).toContain('.action-grid { display: grid; grid-template-columns: 1fr 1fr;');
        expect(panel).toContain('white-space: nowrap');
        for (const id of ['createSessionBtn', 'importDesignBtn', 'manageEnginesBtn', 'openRecaptureBtn', 'exportAllBtn', 'importBtn']) {
            const tag = panel.slice(panel.indexOf(`id="${id}"`) - 10, panel.indexOf('>', panel.indexOf(`id="${id}"`)));
            expect(tag).not.toContain('style=');                          // no own font size or padding any more
        }
        expect(panel).toMatch(/<div class="action-grid">\s*<button id="createSessionBtn" class="btn-primary wide">/);
    });
});

describe('no sound from the search tab', () => {
    test('the tab is muted right after it is opened', () => {
        const open = background.indexOf('const tab = await new Promise(r => chrome.tabs.create(');
        const mute = background.indexOf('chrome.tabs.update(tab.id, { muted: true })');
        expect(open).toBeGreaterThan(0);
        expect(mute).toBeGreaterThan(open);
        expect(mute - open).toBeLessThan(400);
    });
});
