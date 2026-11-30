/**
 * Bing (mobile), extension 2.5.2: Bing as a phone sees it. The rules were checked against Bing's mobile result page
 * (November 2026): titles sit inside the link (a > h2), the AI answer is #b_genserp_container .gs_text with markers
 * span.gs_cit_txt[data-sups] that wrap the cited sentence, and Bing ignores a scripted click on its "next" link.
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const read = (f) => fs.readFileSync(path.join(EXT, f), 'utf8');
const content = read('content.js');

describe('engine bing_mobile.json', () => {
    const engine = JSON.parse(read('engines/bing_mobile.json'));
    const bing = JSON.parse(read('engines/bing.json'));
    const googleMobile = JSON.parse(read('engines/google_mobile.json'));
    const s = engine.selectors;

    test('is a phone engine next to Bing', () => {
        expect(engine.engine).toMatchObject({ id: 'bing_mobile', name: 'Bing (mobile)' });
        expect(engine.device).toEqual(googleMobile.device);              // the same phone as Google (mobile)
        expect(engine.request).toEqual(bing.request);                    // same countries, languages, redirects
        const index = JSON.parse(read('engines/index.json'));
        expect(index.indexOf('bing_mobile.json')).toBe(index.indexOf('bing.json') + 1);
        expect(bing.device).toBeUndefined();                              // Bing itself stays desktop
    });

    test('organic results: the link wraps the heading on phones', () => {
        expect(s.organic.title.split(',')[0].trim()).toBe('.b_algoheader h2');
        expect(s.organic.url.split(',')[0].trim()).toBe('.b_algoheader a');
        expect(s.organic.snippet.selector).toContain('.b_rcGenCap p');  // rich cards keep their summary elsewhere
    });

    test('AI answer: text, sources and citation markers of the mobile page', () => {
        expect(s.ai_overview.container.startsWith('#b_genserp_container')).toBe(true);
        expect(s.ai_overview.text.selector.startsWith('#b_genserp_container .gs_text')).toBe(true);
        expect(s.ai_overview.text.uiElements).toContain('.gs_sm_cit');  // the number of sources, before segmenting
        // local test 2026-11-30: Bing on phones also shows the desktop answer (markers .md_citlink after the sentence)
        expect(s.ai_overview.inline_citations).toEqual({ selector: 'span.gs_cit_txt, .md_citlink', dataAttribute: 'data-sups', wrapsText: 'span.gs_cit_txt' });
        expect(s.ai_overview.sources[0].container).toContain('#b_genserp_container .gs_cit');
        expect(s.ai_overview.sources[0].title).toContain('.gs_cit_title_text');
    });

    test('pages: the address of the "next" link is opened', () => {
        expect(s.pagination.followHref).toBe(true);
        expect(s.pagination.nextButton).toMatch(/^a\.sb_fullnpl, a\.sb_halfnext,/);
        expect(bing.selectors.pagination.followHref).toBeUndefined();  // desktop Bing still clicks
    });

    test('ads and videos keep the desktop rules (same on phones)', () => {
        expect(s.ads).toEqual(bing.selectors.ads);
        expect(s.videos).toEqual(bing.selectors.videos);
    });
});

describe('content.js options used by Bing (mobile)', () => {
    test('a citation marker that wraps its sentence keeps the sentence in the segment', () => {
        const at = content.indexOf('if (wraps) node.childNodes.forEach(child => walkDOM(child));');
        expect(at).toBeGreaterThan(0);
        expect(at).toBeLessThan(content.indexOf("currentCitations.push({ text: wraps ? '' : citeText", at));
        // true: every marker wraps; a selector: only the markers it names (the others follow their sentence)
        expect(content).toContain("const wraps = inlineConfig.wrapsText === true");
        expect(content).toContain("|| (typeof inlineConfig.wrapsText === 'string' && node.matches(inlineConfig.wrapsText));");
    });

    test('followHref opens the link instead of clicking it, only for web addresses', () => {
        const nav = content.slice(content.indexOf('async function navigateToNext'));
        const follow = nav.indexOf('pg.followHref && nextBtn.href && /^https?:/.test(nextBtn.href)');
        expect(follow).toBeGreaterThan(0);
        expect(follow).toBeLessThan(nav.indexOf('nextBtn.click()'));
    });

    test('version and download package', () => {
        const [a, b, c] = JSON.parse(read('manifest.json')).version.split('.').map(Number);
        expect(a * 10000 + b * 100 + c).toBeGreaterThanOrEqual(20502);
    });
});
