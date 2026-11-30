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
        expect(html).toContain(`name="${p}Device" value="both"`);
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
        const both = { value: 'both', checked: false, disabled: false };
        const row = { dataset: {}, querySelector: (s) => (s.includes('desktop') ? desktop : s.includes('both') ? both : phone) };
        const note = { textContent: '' };
        const doc = { getElementById: (id) => ({ pEngineSelect: hidden, pEngineBase: base, pDeviceRow: row, pDeviceNote: note })[id],
                      createElement: (tag) => el(tag) };
        const fn = new Function('document', 'availableEngines', 'Event', `${js.slice(start, i + 1)}; return setupEngineChooser;`)(
            doc, available, function (t) { this.type = t; });
        fn('p');
        const pick = (id, device) => {
            base.value = id;
            if (device) { phone.checked = device === 'mobile'; both.checked = device === 'both'; desktop.checked = device === 'desktop'; }
            base.onchange();
        };
        return { base, hidden, phone, desktop, both, row, note, pick };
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
        expect(c.both.disabled).toBe(true);
        expect(c.note.textContent).toBe('no phone version');
    });

    test('Both: the form shows the desktop engine, the phone version is remembered for adding', () => {
        const c = chooser(list);
        c.pick('google', 'both');
        expect(c.hidden.value).toBe('google');                         // countries and languages of the desktop engine
        expect(c.row.dataset.phoneId).toBe('google_mobile');
        expect(c.both.disabled).toBe(false);
        c.pick('google', 'desktop');
        expect(c.row.dataset.phoneId).toBe('');
        c.pick('google', 'mobile');
        expect(c.row.dataset.phoneId).toBe('');
    });
});

describe('adding with "Both" and the device in the lists', () => {
    const js = read('sidepanel.js');
    const bg = read('background.js');
    const source = (code, name) => {
        const start = code.indexOf(`function ${name}(`);
        let depth = 0, i = code.indexOf('{', start);
        for (; i < code.length; i++) { if (code[i] === '{') depth++; else if (code[i] === '}' && --depth === 0) break; }
        return code.slice(start, i + 1);
    };
    const country = (code, name) => ({ code, name, domain: '' });
    const available = [
        { engine: { id: 'google', name: 'Google' }, request: { supportedCountries: [country('de', 'Germany'), country('at', 'Austria')] } },
        { engine: { id: 'google_mobile', name: 'Google (mobile)', phoneVersionOf: 'google' }, device: { type: 'mobile' },
          request: { supportedCountries: [country('de', 'Germany')] } },
    ];
    function configsFor(phoneId, countryCode) {
        const row = { dataset: { phoneId } };
        const doc = { getElementById: () => row };
        const code = [source(js, 'buildEngineConfig'), source(js, 'configsForChoice')].join('\n');
        return new Function('document', 'availableEngines', `${code}; return configsForChoice;`)(doc, available)(
            'conf', 'google', countryCode, 'de', 'Hamburg');
    }

    test('Both adds the desktop and the phone version with the same country, language and location', () => {
        const { configs, missing } = configsFor('google_mobile', 'de');
        expect(configs.map(c => [c.engineId, c.device, c.countryCode, c.langCode, c.location]))
            .toEqual([['google', 'desktop', 'de', 'de', 'Hamburg'], ['google_mobile', 'mobile', 'de', 'de', 'Hamburg']]);
        expect(missing).toBeNull();
    });

    test('one version when Both is not chosen', () => {
        expect(configsFor('', 'de').configs.map(c => c.engineId)).toEqual(['google']);
    });

    test('a phone version without the country is named, the desktop version is still added', () => {
        const { configs, missing } = configsFor('google_mobile', 'at');
        expect(configs.map(c => c.engineId)).toEqual(['google']);
        expect(missing).toBe('Google (mobile)');
    });

    test('both forms add through the same helper', () => {
        expect(js).toContain("configsForChoice('conf', engineId, countryCode, langCode, location)");
        expect(js).toContain("configsForChoice('editConf', engineId, countryCode, langCode, location)");
        expect(js).toContain('newConfigs: configs');
    });

    test('device icon in the task list and both engine lists', () => {
        const deviceIcon = new Function(`${source(js, 'deviceIcon')}; return deviceIcon;`)();
        expect(deviceIcon({ device: 'mobile' })).toBe('📱');
        expect(deviceIcon({ engineName: 'Bing (mobile)' })).toBe('📱');           // entries from before "device"
        expect(deviceIcon({ engine: 'Google', device: 'desktop' })).toBe('💻');
        expect(js.match(/\$\{deviceIcon\((c|conf|t)\)\}/g)).toHaveLength(3);
        expect(bg).toContain('device: taskDevice(t.config),');
    });

    test('the metrics table names the device of every row', () => {
        const variantLabel = new Function(`${source(js, 'deviceIcon')}\n${source(js, 'variantLabel')}; return variantLabel;`)();
        expect(variantLabel('Google|de|de')).toBe('Google | 💻 desktop | de | de');
        expect(variantLabel('Google (mobile)|de|de')).toBe('Google | 📱 phone | de | de');
        expect(variantLabel('Bing (mobile)|us|en')).toBe('Bing | 📱 phone | us | en');
        expect(js).toContain('<th>Engine | device | country | lang</th>');
        expect(js).toContain('<td>${esc(variantLabel(k))}</td>');
    });

    test('the status line and the log name the device of the current task', () => {
        const fns = new Function(`${source(bg, 'taskDevice')}\n${source(bg, 'taskEngineLabel')}; return { taskDevice, taskEngineLabel };`)();
        expect(fns.taskEngineLabel({ engineName: 'Google', device: 'desktop' })).toBe('Google, 💻 desktop');
        expect(fns.taskEngineLabel({ engineName: 'Google (mobile)', device: 'mobile' })).toBe('Google, 📱 phone');
        expect(fns.taskEngineLabel({ engineName: 'Bing (mobile)' })).toBe('Bing, 📱 phone');      // entries from before "device"
        expect(fns.taskDevice({ engineName: 'Google (📍 Hamburg)' })).toBe('desktop');
        expect(bg).toContain('currentQuery: current ? `${current.term} (${taskEngineLabel(current.config)})` : "Done",');
        expect(bg).toContain('using ${engineConfig.engine.name} (${taskDevice(task.config) === "mobile" ? "📱 phone" : "💻 desktop"})');
    });
});
