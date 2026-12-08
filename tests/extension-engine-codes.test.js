/**
 * Country and language codes (extension 2.10.1): every engine offers the same plain codes ("de", "gb"), as Google
 * and Bing always did. DuckDuckGo had its URL values in the lists ("de-de", "de_DE", "uk-en"), so studies and RAT
 * showed "DuckDuckGo (de_DE)" and "duckduckgo_de-de_de_de". Its URL values are now a mapping (request.paramValues)
 * used when the search address is built; codes of older studies are used as they are.
 */
const fs = require('fs');
const path = require('path');

const bg = fs.readFileSync(path.resolve(__dirname, '../rat-extension/background.js'), 'utf8');
const engine = name => JSON.parse(fs.readFileSync(path.resolve(__dirname, `../rat-extension/engines/${name}.json`), 'utf8'));

function grab(src, name) {
    const start = src.indexOf(`function ${name}(`);
    if (start < 0) throw new Error(`function ${name} not found`);
    let depth = 0, i = src.indexOf(') {', start) + 2;
    for (; i < src.length; i++) { if (src[i] === '{') depth++; else if (src[i] === '}' && --depth === 0) break; }
    return src.slice(start, i + 1);
}

const { engineParamValue, buildSearchUrl } = new Function(
    `${grab(bg, 'engineParamValue')}\n${grab(bg, 'generateUule')}\n${grab(bg, 'buildSearchUrl')}
return { engineParamValue, buildSearchUrl };`)();

const ENGINES = fs.readdirSync(path.resolve(__dirname, '../rat-extension/engines'))
    .filter(f => f.endsWith('.json') && f !== 'index.json').map(f => f.replace(/\.json$/, ''));

test('every engine offers plain two-letter country and language codes', () => {
    for (const name of ENGINES) {
        const r = engine(name).request;
        for (const c of [...(r.supportedCountries || []), ...(r.supportedLanguages || [])]) {
            expect(`${name}: ${c.code}`).toMatch(/: [a-z]{2}$/);
        }
    }
});

test('DuckDuckGo maps every offered code to the value of its URL', () => {
    for (const name of ['duckduckgo', 'duckduckgo_mobile']) {
        const r = engine(name).request;
        for (const c of r.supportedCountries) expect(r.paramValues.country[c.code]).toMatch(/^[a-z]{2}-[a-z]{2}$/);
        for (const l of r.supportedLanguages) expect(r.paramValues.language[l.code]).toMatch(/^[a-z]{2}_[A-Z]{2}$/);
        expect(r.paramValues.country.de).toBe('de-de');
        expect(r.paramValues.country.gb).toBe('uk-en');        // ISO code in the study, DuckDuckGo's value in the URL
        expect(r.paramValues.language.de).toBe('de_DE');
    }
});

test('the search address gets DuckDuckGo values, Google keeps its codes, older studies keep theirs', () => {
    const ddg = engine('duckduckgo');
    const url = new URL(buildSearchUrl('kaffee', { countryCode: 'de', langCode: 'de' }, ddg));
    expect(url.searchParams.get('kl')).toBe('de-de');
    expect(url.searchParams.get('kad')).toBe('de_DE');
    const old = new URL(buildSearchUrl('kaffee', { countryCode: 'de-de', langCode: 'de_DE' }, ddg));
    expect(old.searchParams.get('kl')).toBe('de-de');
    expect(old.searchParams.get('kad')).toBe('de_DE');
    const google = new URL(buildSearchUrl('kaffee', { countryCode: 'de', langCode: 'de', domain: 'www.google.de' }, engine('google')));
    expect(google.searchParams.get('gl')).toBe('de');
    expect(google.searchParams.get('hl')).toBe('de');
    expect(engineParamValue({}, 'country', 'de')).toBe('de');
});

test('home page (typed search) and the locale check use the same values', () => {
    expect(grab(bg, 'buildHomeUrl')).toContain('engineParamValue(engineConfig, "country", taskConfig.countryCode)');
    expect(grab(bg, 'enforceLocale')).toContain('engineParamValue(engineConfig, "language", task.config.langCode)');
});
