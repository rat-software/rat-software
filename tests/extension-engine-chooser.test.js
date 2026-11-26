/**
 * Side panel (2.6.0): the engine list had every engine twice (desktop and phone) and became hard to read. Now the
 * search engine is chosen once (grouped) and Desktop / Phone below it picks the version; the hidden select keeps
 * the engine id, so saving, countries and languages work as before.
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const read = (f) => fs.readFileSync(path.join(EXT, f), 'utf8');
const index = JSON.parse(read('engines/index.json'));
const engines = index.map(f => JSON.parse(read(`engines/${f}`)));

describe('phone engines name their desktop engine', () => {
    const ids = new Set(engines.map(e => e.engine.id));
    test.each(index.filter(f => f.endsWith('_mobile.json')))('%s', (f) => {
        const e = JSON.parse(read(`engines/${f}`));
        expect(ids.has(e.engine.phoneVersionOf)).toBe(true);
        const desktop = engines.find(d => d.engine.id === e.engine.phoneVersionOf);
        expect(desktop.device).toBeUndefined();
        expect(index.indexOf(f)).toBe(index.indexOf(`${f.replace('_mobile.json', '')}.json`) + 1);
    });
    test('YouTube keeps its old desktop id', () => {
        expect(JSON.parse(read('engines/youtube_mobile.json')).engine.phoneVersionOf).toBe('youtube_search');
    });
});

describe('the chooser in the side panel', () => {
    const html = read('sidepanel.html');
    const js = read('sidepanel.js');

    test.each(['conf', 'editConf'])('%s: engine list, device switch and the hidden select', (p) => {
        expect(html).toContain(`<select id="${p}EngineBase"`);
        expect(html).toContain(`id="${p}DeviceRow" role="radiogroup"`);
        expect(html).toContain(`name="${p}Device" value="desktop" checked`);
        expect(html).toContain(`name="${p}Device" value="mobile"`);
        expect(html).toMatch(new RegExp(`<select id="${p}EngineSelect" style="display:none"`));
        expect(js).toContain(`setupEngineChooser('${p}');`);
    });

    // run the chooser on a minimal DOM
    function chooser(available) {
        const start = js.indexOf('function setupEngineChooser(');
        let depth = 0, i = js.indexOf('{', start);
        for (; i < js.length; i++) { if (js[i] === '{') depth++; else if (js[i] === '}' && --depth === 0) break; }
        const el = (tag, props = {}) => Object.assign({ tag, children: [], listeners: {}, appendChild(c) { this.children.push(c); c.parentElement = this; },
            dispatchEvent(ev) { (this.listeners[ev.type] || []).forEach(f => f(ev)); }, addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); } }, props);
        const base = el('select', { value: '', _inner: '' });
        Object.defineProperty(base, 'innerHTML', { set() { this.children = []; }, get() { return ''; } });
        Object.defineProperty(base, 'options', { get() { return this.children.flatMap(g => g.children); } });
        const hidden = el('select', { value: '', changes: 0 });
        hidden.addEventListener('change', () => hidden.changes++);
        const desktop = { value: 'desktop', checked: true, disabled: false };
        const phone = { value: 'mobile', checked: false, disabled: false };
        const row = { querySelector: (s) => (s.includes('desktop') ? desktop : phone) };
        const note = { textContent: '' };
        const doc = { getElementById: (id) => ({ pEngineSelect: hidden, pEngineBase: base, pDeviceRow: row, pDeviceNote: note })[id],
                      createElement: (tag) => el(tag) };
        const fn = new Function('document', 'availableEngines', 'Event', `${js.slice(start, i + 1)}; return setupEngineChooser;`)(
            doc, available, function (t) { this.type = t; });
        fn('p');
        const pick = (id, device) => {
            base.value = id;
            if (device) { phone.checked = device === 'mobile'; desktop.checked = !phone.checked; }
            base.onchange();
        };
        return { base, hidden, phone, desktop, note, pick };
    }
    const list = [
        { engine: { id: 'google', name: 'Google' } },
        { engine: { id: 'google_mobile', name: 'Google (mobile)', phoneVersionOf: 'google' }, device: { type: 'mobile' } },
        { engine: { id: 'youtube_search', name: 'YouTube' } },
        { engine: { id: 'youtube_mobile', name: 'YouTube (mobile)', phoneVersionOf: 'youtube_search' }, device: { type: 'mobile' } },
        { engine: { id: 'bing_images', name: 'Bing Images' } },
        { engine: { id: 'custom', name: 'Custom' } },
    ];

    test('each engine once, grouped, phone versions hidden', () => {
        const c = chooser(list);
        expect(c.base.children.map(g => `${g.label}: ${g.children.map(o => o.textContent).join(', ')}`))
            .toEqual(['Web search: Custom, Google', 'Image search: Bing Images', 'Video: YouTube']);
    });

    test('Desktop / Phone sets the engine id of the hidden select', () => {
        const c = chooser(list);
        c.pick('google', 'mobile');
        expect(c.hidden.value).toBe('google_mobile');
        c.pick('youtube_search');                                       // the phone choice stays
        expect(c.hidden.value).toBe('youtube_mobile');
        c.pick('google', 'desktop');
        expect(c.hidden.value).toBe('google');
    });

    test('an engine without a phone version is desktop only', () => {
        const c = chooser(list);
        c.pick('custom', 'mobile');
        expect(c.hidden.value).toBe('custom');
        expect(c.phone.disabled).toBe(true);
        expect(c.note.textContent).toBe('no phone version');
    });
});
