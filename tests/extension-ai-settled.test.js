/**
 * Complete AI answers (extension 2.8.1): search engines write their AI answer bit by bit. DuckDuckGo writes the
 * long answer after "Mehr anzeigen" for about 10 s, while its button shows "Stopp"; a fixed pause took the
 * screenshot with half an answer. The extension now waits until the answer is complete before the screenshot
 * and the extraction, and reads DuckDuckGo's short and long answer together.
 */
const fs = require('fs');
const path = require('path');

const content = fs.readFileSync(path.resolve(__dirname, '../rat-extension/content.js'), 'utf8');
const background = fs.readFileSync(path.resolve(__dirname, '../rat-extension/background.js'), 'utf8');
const engine = name => JSON.parse(fs.readFileSync(path.resolve(__dirname, `../rat-extension/engines/${name}.json`), 'utf8'));

function grab(src, name) {
    const start = src.indexOf(`function ${name}(`);
    if (start < 0) throw new Error(`function ${name} not found`);
    let depth = 0, i = src.indexOf('{', start);
    for (; i < src.length; i++) { if (src[i] === '{') depth++; else if (src[i] === '}' && --depth === 0) break; }
    return src.slice(start, i + 1);
}

const aiSettleStep = new Function(`${grab(content, 'aiSettleStep')}\nreturn aiSettleStep;`)();
const opts = { maxMs: 45000, quietMs: 3000, appearMs: 1500 };

describe('aiSettleStep', () => {
    test('waits while the answer still changes', () => {
        expect(aiSettleStep({ len: 900, busy: false, elapsed: 5000, sinceChange: 400 }, opts)).toBe('wait');
        expect(aiSettleStep({ len: 900, busy: false, elapsed: 5000, sinceChange: 3000 }, opts)).toBe('settled');
    });

    test('waits while the search engine says it is still writing, even if the text pauses', () => {
        expect(aiSettleStep({ len: 264, busy: true, elapsed: 8000, sinceChange: 8000 }, opts)).toBe('wait');
    });

    test('a page without an AI answer does not wait long', () => {
        expect(aiSettleStep({ len: 0, busy: false, elapsed: 800, sinceChange: 800 }, opts)).toBe('wait');
        expect(aiSettleStep({ len: 0, busy: false, elapsed: 1600, sinceChange: 1600 }, opts)).toBe('absent');
    });

    test('never waits longer than maxMs', () => {
        expect(aiSettleStep({ len: 900, busy: true, elapsed: 45000, sinceChange: 0 }, opts)).toBe('timeout');
        expect(aiSettleStep({ len: 900, busy: false, elapsed: 46000, sinceChange: 100 }, opts)).toBe('timeout');
    });
});

describe('wiring', () => {
    test('the content script answers WAIT_AI_SETTLED and measures the AI box and the busy selectors', () => {
        expect(content).toContain('if (msg.action === "WAIT_AI_SETTLED")');
        const fn = grab(content, 'waitForAiSettled');
        expect(fn).toContain('ai.container');
        expect(fn).toContain('aiBusySelectors');
        expect(fn).toContain('aiSettleStep(');
    });

    test('the background waits after the page is prepared and before the screenshot and the extraction', () => {
        const prepare = background.indexOf('await preparePage(tabId, engineConfig, settings, log);');
        const waitAi = background.indexOf('await waitForAiAnswer(tabId, engineConfig, log);');
        const shot = background.indexOf('screenshotData = await captureFullPage(tabId, engineConfig)');
        const scrape = background.indexOf('action: "SCRAPE_SERP"');
        expect(prepare).toBeGreaterThan(0);
        expect(waitAi).toBeGreaterThan(prepare);
        expect(shot).toBeGreaterThan(waitAi);
        expect(scrape).toBeGreaterThan(waitAi);
        expect(grab(background, 'waitForAiAnswer')).toContain('still changing after');
    });

    test('combineMatches reads all parts of the answer in page order', () => {
        expect(content).toContain('textConfig.combineMatches ? aiPartsInOrder(aiContainer, textConfig.selector)');
        expect(grab(content, 'aiPartsInOrder')).toContain('other.contains(el)');      // no part twice
    });
});

describe('DuckDuckGo (desktop and phone)', () => {
    for (const name of ['duckduckgo', 'duckduckgo_mobile']) {
        test(`${name}: the clicked "Mehr anzeigen" button counts as still writing; both parts are read`, () => {
            const e = engine(name);
            expect(e.behavior.aiBusySelectors).toEqual(['[data-testid="duckassist-stream-more-pill"][data-rat-clicked]']);
            expect(e.behavior.aiExpandSelectors).toContain('[data-testid="duckassist-stream-more-pill"]');
            const text = e.selectors.ai_overview.text;
            expect(text.selector).toContain('[data-testid="duckassist-expanded-answer-content"]');
            expect(text.combineMatches).toBe(true);
        });
    }
});
