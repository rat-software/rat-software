/**
 * Google (mobile), extension 2.5.0: the tab is set up as a phone before the search page is loaded, pages without
 * a "next" link are loaded by their URL, and the export marks every row with the device.
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const read = (f) => fs.readFileSync(path.join(EXT, f), 'utf8');

function contentFunction(name) {
    const src = read('content.js');
    const start = src.indexOf(`function ${name}(`);
    let depth = 0, i = src.indexOf('{', start);
    for (; i < src.length; i++) {
        if (src[i] === '{') depth++;
        else if (src[i] === '}' && --depth === 0) break;
    }
    return new Function(`${src.slice(start, i + 1)}; return ${name};`)();
}

describe('engine google_mobile.json', () => {
    const engine = JSON.parse(read('engines/google_mobile.json'));
    const google = JSON.parse(read('engines/google.json'));

    test('is a phone engine next to Google', () => {
        expect(engine.engine.id).toBe('google_mobile');
        expect(engine.engine.name).toBe('Google (mobile)');
        expect(engine.device).toMatchObject({ type: 'mobile', width: 412 });
        expect(JSON.parse(read('engines/index.json'))).toContain('google_mobile.json');
        expect(engine.request.supportedCountries).toEqual(google.request.supportedCountries);
    });

    test('has the rules of the mobile result page', () => {
        expect(engine.selectors.organic.container).toContain('.MjjYud:has(a.UBFage)');
        expect(engine.selectors.organic.title).toContain('[role="heading"]');
        expect(engine.request.features.resolveRedirects).toContain('/goto?url=');
        expect(engine.selectors.pagination).toMatchObject({ nextUrlParam: 'start', nextUrlStep: 10 });
    });

    test('desktop engines stay desktop', () => {
        expect(google.device).toBeUndefined();
    });
});

describe('next page by URL', () => {
    const nextPageUrl = contentFunction('nextPageUrl');
    const cfg = { selectors: { pagination: { nextUrlParam: 'start', nextUrlStep: 10 } } };

    test('counts the start parameter up', () => {
        expect(nextPageUrl(cfg, 'https://www.google.de/search?q=a+b&hl=de')).toBe('https://www.google.de/search?q=a+b&hl=de&start=10');
        expect(nextPageUrl(cfg, 'https://www.google.de/search?q=a&start=10')).toBe('https://www.google.de/search?q=a&start=20');
    });

    test('only for engines that ask for it', () => {
        expect(nextPageUrl({ selectors: { pagination: { nextButton: '#pnnext' } } }, 'https://x.org/?q=a')).toBeNull();
        expect(nextPageUrl(cfg, 'not a url')).toBeNull();
    });
});

describe('phone emulation in the background worker', () => {
    const bg = read('background.js');

    test('the tab is a phone before the search page is loaded', () => {
        const start = bg.indexOf('const phone = engineDevice(engineConfig);');
        const part = bg.slice(start, start + 1600);
        expect(part).toContain('phone ? "about:blank" : entryUrl');
        expect(part.indexOf('await emulatePhone(tabId, phone, task.config)')).toBeGreaterThan(-1);
        expect(part.indexOf('await emulatePhone(tabId, phone, task.config)')).toBeLessThan(part.indexOf('chrome.tabs.update(tabId, { url: entryUrl })'));
        expect(part.indexOf('await applySettingsCookie(tabId, engineConfig, task.config)')).toBeLessThan(part.indexOf('chrome.tabs.update(tabId, { url: entryUrl })'));
    });

    test('emulation sets screen, touch and user agent with client hints', () => {
        const fn = bg.slice(bg.indexOf('async function emulatePhone'), bg.indexOf('async function tabIsPhone'));
        ['Emulation.setDeviceMetricsOverride', 'Emulation.setTouchEmulationEnabled', 'Emulation.setUserAgentOverride',
            'mobile: true', 'platform: "Android"'].forEach(s => expect(fn).toContain(s));
        expect(fn).not.toContain('cdpDetach');                     // detaching would end the emulation
    });

    test('a page is never saved as a phone page once the emulation has ended', () => {
        const check = bg.indexOf('if (engineDevice(engineConfig) && !(await tabIsPhone(tabId)))');
        expect(check).toBeGreaterThan(0);
        expect(check).toBeLessThan(bg.indexOf('📸 CAPTURING: Full page screenshot'));
    });
});

describe('export', () => {
    const sp = read('sidepanel.js');

    test('every row ends with the device', () => {
        expect(sp).toContain('source_type,device\\n";');
        const rows = sp.split('\n').filter(l => l.trim().startsWith('csv += `${meta},'));
        expect(rows).toHaveLength(7);
        rows.forEach(r => expect(r.trim().endsWith(',${dev}\\n`;')).toBe(true));
        // same number of columns as the header: 14
        const header = 'query,engine,country,lang,page,type,rank,title,url,snippet,image_url,ai_full_text,source_type,device';
        expect(header.split(',')).toHaveLength(14);
    });

    test('a config remembers its device', () => {
        // one helper builds the entries of both forms (new study, add to a running study)
        expect(sp.match(/device: engine\.device && engine\.device\.type === "mobile" \? "mobile" : "desktop"/g)).toHaveLength(1);
        expect(sp.match(/configsForChoice\('(conf|editConf)'/g)).toHaveLength(2);
    });

    test('version and download package', () => {
        { const [a, b, c] = JSON.parse(read('manifest.json')).version.split('.').map(Number); expect(a * 10000 + b * 100 + c).toBeGreaterThanOrEqual(20500); }   // phone emulation since 2.5.0
    });
});
