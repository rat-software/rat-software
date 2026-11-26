/**
 * Extension 2.6.0: phone versions of the search engines and the light design (local test 2026-11-26: screenshots
 * came out dark when Chrome or the computer was in dark mode).
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const read = (f) => fs.readFileSync(path.join(EXT, f), 'utf8');
const engine = (f) => JSON.parse(read(`engines/${f}`));
const index = JSON.parse(read('engines/index.json'));
const phone = engine('google_mobile.json').device;

describe('phone versions', () => {
    // every desktop engine has one
    const desktop = index.filter(f => !f.endsWith('_mobile.json'));
    const withoutPhone = [];

    test.each(desktop.filter(f => !withoutPhone.includes(f)))('%s has a phone version right after it', (f) => {
        const m = f.replace('.json', '_mobile.json');
        expect(index.indexOf(m)).toBe(index.indexOf(f) + 1);
        const e = engine(m);
        expect(e.device).toEqual(phone);
        expect(e.engine.id).toBe(m.replace('.json', ''));
        expect(e.engine.name).toMatch(/mobile\)$/);
        expect(engine(f).device).toBeUndefined();                     // the desktop engine stays desktop
    });

    test('same request as the desktop engine (countries, languages, address)', () => {
        ['duckduckgo', 'bing_images', 'youtube', 'google_not_personalized'].forEach(n => {
            expect(engine(`${n}_mobile.json`).request.baseUrl).toBe(engine(`${n}.json`).request.baseUrl);
            expect(engine(`${n}_mobile.json`).request.supportedCountries).toEqual(engine(`${n}.json`).request.supportedCountries);
        });
    });

    test('DuckDuckGo and Bing Images: the phone pages have the same markup', () => {
        ['duckduckgo', 'bing_images'].forEach(n => expect(engine(`${n}_mobile.json`).selectors).toEqual(engine(`${n}.json`).selectors));
    });

    test('Google (not personalized, mobile): the rules of Google (mobile), no typed search', () => {
        const e = engine('google_not_personalized_mobile.json');
        expect(e.selectors).toEqual(engine('google_mobile.json').selectors);
        expect(e.request.baseUrl).toContain('peek_pws=0');
        expect(e.typing).toBeUndefined();
    });

    test('YouTube (mobile): the components of m.youtube.com, Shorts left out', () => {
        const s = engine('youtube_mobile.json').selectors;
        expect(s.organic.container).toMatch(/^ytm-video-with-context-renderer:not\(grid-shelf-view-model \*\)/);
        expect(s.organic.title).toContain('h3.media-item-headline');
        expect(s.organic.snippet.selector).toBe('ytm-badge-and-byline-renderer');
        expect(s.pagination).toEqual({ type: 'infinite_scroll', nextButton: 'ytm-continuation-item-renderer' });
        expect(engine('youtube_mobile.json').behavior.cookieConsentSelectors[0]).toBe('ytm-button-renderer.eom-accept button');
    });

    test('Google Images (mobile): the page of an image comes from data-lpage of the result', () => {
        ['google_images', 'google_images_not_personalized'].forEach(n => {
            const e = engine(`${n}_mobile.json`);
            expect(e.request.baseUrl).toBe(engine(`${n}.json`).request.baseUrl);
            expect(e.selectors.images.container).toBe('.ivg-i');
            expect(e.selectors.images.url.split(',')[0]).toBe('a.LGWUSd');
            expect(e.selectors.images.urlFromAttribute).toEqual([{ attribute: 'data-lpage' }]);
            expect(e.request.features.resolveRedirects).toContain('/goto?url=');
        });
    });

    test('YouTube links of the phone site are saved as www.youtube.com', () => {
        const re = /^https?:\/\/m\.youtube\.com\//i;
        expect(read('content.js')).toContain("finalUrl = finalUrl.replace(" + re.toString() + ", 'https://www.youtube.com/');");
        expect('https://m.youtube.com/watch?v=abc'.replace(re, 'https://www.youtube.com/')).toBe('https://www.youtube.com/watch?v=abc');
    });
});

describe('light design', () => {
    const bg = read('background.js');

    test('phone engines ask for it before the page is loaded', () => {
        const fn = bg.slice(bg.indexOf('async function emulatePhone'), bg.indexOf('async function tabIsPhone'));
        expect(fn.indexOf('await forceLightScheme(tabId)')).toBeGreaterThan(-1);
        expect(fn.indexOf('await forceLightScheme(tabId)')).toBeLessThan(fn.indexOf('Emulation.setUserAgentOverride'));
        expect(bg).toContain('"Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] }');
    });

    test('every screenshot is taken after switching the page to light', () => {
        const fn = bg.slice(bg.indexOf('async function captureFullPage'));
        expect(fn.indexOf('await forceLightScheme(tabId)')).toBeGreaterThan(-1);
        expect(fn.indexOf('await forceLightScheme(tabId)')).toBeLessThan(fn.indexOf('Page.captureScreenshot'));
    });

    test('the side panel asks for Chrome in light mode while it is dark', () => {
        expect(read('sidepanel.html')).toContain('id="darkModeNote"');
        const sp = read('sidepanel.js');
        expect(sp).toContain("window.matchMedia('(prefers-color-scheme: dark)')");
        expect(sp).toContain("dark.addEventListener('change', showDarkNote)");
    });

    test('version', () => {
        const [a, b, c] = JSON.parse(read('manifest.json')).version.split('.').map(Number);
        expect(a * 10000 + b * 100 + c).toBeGreaterThanOrEqual(20600);
    });
});

describe('app sheets on phone pages', () => {
    // local test 2026-11-26: Bing (mobile) showed "Weiter in ... Microsoft Bing-App / Browser" over a dark backdrop
    const content = read('content.js');
    const fn = content.slice(content.indexOf('function clearAppSheets()'), content.indexOf('// --- ENHANCED HUMAN ACTIONS ---'));

    test('hidden right before the screenshot, only for phone engines', () => {
        const dims = content.slice(content.indexOf('if (msg.action === "GET_DIMENSIONS")'));
        expect(dims.indexOf('if (config && config.device && config.device.type === "mobile") clearAppSheets();'))
            .toBeLessThan(dims.indexOf('sendResponse({ width:'));
    });

    test('app offers and an empty backdrop are hidden; nothing is clicked', () => {
        const APP = new RegExp(fn.match(/const APP = \/(.*)\/;/)[1]);
        ['Weiter in... Microsoft Bing-App Öffnen Browser Weiter', 'Open in app', 'Continue in the YouTube App']
            .forEach(t => expect(APP.test(t)).toBe(true));
        ['Alle Web Mode KI-Modus Shopping Bilder Videos', 'Weiter', 'Apps', 'Happy'].forEach(t => expect(APP.test(t)).toBe(false));
        expect(fn).toContain("!text && r.width >= vw * 0.9 && r.height >= vh * 0.6");
        expect(fn).not.toMatch(/\.click\(/);
    });
});

describe('language and country on phone pages (local test 2026-11-26: English / USA)', () => {
    const bg = read('background.js');
    const fn = (name) => {
        const start = bg.indexOf(`function ${name}(`);
        let depth = 0, i = bg.indexOf('{', start);
        for (; i < bg.length; i++) { if (bg[i] === '{') depth++; else if (bg[i] === '}' && --depth === 0) break; }
        return new Function(`${bg.slice(start, i + 1)}; return ${name};`)();
    };
    const acceptLanguageFor = fn('acceptLanguageFor');

    test('the browser language follows the study, in the codes of every engine', () => {
        expect(acceptLanguageFor({ langCode: 'en', countryCode: 'us' })).toBe('en-US,en;q=0.9');            // Google, Bing
        expect(acceptLanguageFor({ langCode: 'en_US', countryCode: 'us-en' })).toBe('en-US,en;q=0.9');      // DuckDuckGo
        expect(acceptLanguageFor({ langCode: 'de', countryCode: 'de' })).toBe('de-DE,de;q=0.9');
        expect(acceptLanguageFor({ langCode: 'fr' })).toBe('fr,fr;q=0.9');
        expect(acceptLanguageFor({})).toBeNull();
        expect(bg).toContain('...(acceptLanguage ? { acceptLanguage } : {})');
    });

    test('YouTube (mobile) keeps language and country in its settings cookie (m.youtube.com drops gl and hl)', () => {
        expect(engine('youtube_mobile.json').request.features.settingsCookie).toEqual({
            url: 'https://m.youtube.com', name: 'PREF', domain: '.youtube.com', keys: { hl: 'language', gl: 'country' } });
        const apply = bg.slice(bg.indexOf('async function applySettingsCookie'), bg.indexOf('async function emulatePhone'));
        expect(apply).toContain('new URLSearchParams(old ? old.value : "")');                 // other entries stay
        expect(apply).toContain('"Network.setCookie"');
    });

    test('no "next" link: engines that page by address go on, also with trusted input', () => {
        const nav = bg.slice(bg.indexOf('async function goToNextPage'));
        expect(nav).toContain('if (r && r.found === false && !pg.nextUrlParam) return { success: false };');
        expect(nav).toContain('if (settings.behavior.trustedInput && !infinite && !pg.followHref)');
    });

    test('Bing (mobile): a short page without "next" link goes on by address', () => {
        expect(engine('bing_mobile.json').selectors.pagination).toMatchObject({ followHref: true, nextUrlParam: 'first', nextUrlStep: 10 });
    });
});
