/**
 * Bing reloads its results page on its own after it has loaded ("&rdr=1&rdrig=..."), which removes the content
 * script: the next message got no answer and the page counted as empty ("Content Script did not return data").
 * sendToTab now waits for the new page, injects the content script again and sends the message once more
 * (fix by Björn, main 2026-12-10). Messages that change the page are never sent twice: "message port closed"
 * can also mean that the page went on to the next one, and a second NAVIGATE_NEXT would skip a results page.
 * content.js reports a failed read of the page with its cause instead of closing the message channel.
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const background = fs.readFileSync(path.join(EXT, 'background.js'), 'utf8');
const content = fs.readFileSync(path.join(EXT, 'content.js'), 'utf8');

function source(code, name) {
    const start = code.indexOf(`function ${name}(`);
    const head = code.lastIndexOf('async ', start) === start - 6 ? start - 6 : start;
    let depth = 0, i = code.indexOf('{', start);
    for (; i < code.length; i++) { if (code[i] === '{') depth++; else if (code[i] === '}' && --depth === 0) break; }
    return code.slice(head, i + 1);
}
const constant = (name) => background.match(new RegExp(`const ${name} = .*;`))[0];

/** sendToTab with a fake Chrome: `answers` are the results of the sendMessage calls in turn. */
function setup(answers) {
    const sent = [], injected = [];
    const chrome = {
        tabs: { sendMessage: jest.fn((tabId, msg) => { sent.push(msg.action); const a = answers.shift();
            return a instanceof Error ? Promise.reject(a) : Promise.resolve(a); }) },
        scripting: { executeScript: jest.fn(async (o) => { injected.push(o.files[0]); }) },
    };
    const waitForTabSmart = jest.fn(async () => {});
    const sendToTab = new Function('chrome', 'waitForTabSmart',
        `${constant('NO_RECEIVER_RE')}\n${constant('NO_RETRY_ACTIONS')}\n${source(background, 'sendToTab')}\nreturn sendToTab;`
    )(chrome, waitForTabSmart);
    return { sendToTab, sent, injected, waitForTabSmart };
}

const gone = () => new Error('Could not establish connection. Receiving end does not exist.');
const closed = () => new Error('The message port closed before a response was received.');

describe('a page that reloaded itself', () => {
    test('the content script is injected again and the message sent once more', async () => {
        const t = setup([gone(), { data: { organic: [1] } }]);
        await expect(t.sendToTab(1, { action: 'SCRAPE_SERP' }, 50)).resolves.toEqual({ data: { organic: [1] } });
        expect(t.sent).toEqual(['SCRAPE_SERP', 'SCRAPE_SERP']);
        expect(t.injected).toEqual(['content.js']);
        expect(t.waitForTabSmart).toHaveBeenCalledTimes(1);
    });
    test('only once: a second failure gives no answer, as before', async () => {
        const t = setup([gone(), gone()]);
        await expect(t.sendToTab(1, { action: 'SCRAPE_SERP' }, 50)).resolves.toBeNull();
        expect(t.sent).toHaveLength(2);
    });
    test('other errors are not repeated', async () => {
        const t = setup([new Error('Tab was closed')]);
        await expect(t.sendToTab(1, { action: 'SCRAPE_SERP' }, 50)).resolves.toBeNull();
        expect(t.sent).toHaveLength(1);
    });
    test('an answer arrives as before', async () => {
        const t = setup([{ isCaptcha: false }]);
        await expect(t.sendToTab(1, { action: 'CHECK_CAPTCHA' }, 50)).resolves.toEqual({ isCaptcha: false });
        expect(t.injected).toEqual([]);
    });
});

describe('messages that change the page are never sent twice', () => {
    test.each(['NAVIGATE_NEXT', 'CLOSE_VIEW'])('%s', async (action) => {
        const t = setup([closed(), { success: true }]);
        await expect(t.sendToTab(1, { action }, 50)).resolves.toBeNull();     // as before: no answer, the study ends there
        expect(t.sent).toEqual([action]);
        expect(t.injected).toEqual([]);
    });
});

test('a failed read of the page is reported with its cause', () => {
    const handler = content.slice(content.indexOf('msg.action === "SCRAPE_SERP"'), content.indexOf('msg.action === "NAVIGATE_NEXT"'));
    expect(handler).toMatch(/catch \(e\)[\s\S]*error: String\(\(e && e\.stack\) \|\| e\)/);
    expect(background).toContain('if (response && response.error) throw new Error("Scrape failed in content script: "');
});
