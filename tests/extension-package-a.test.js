/**
 * Extension fixes from the larger test study:
 * - DuckDuckGo ad links (/y.js -> Bing /aclick) decoded locally, never requested
 * - DuckDuckGo AI sources and the Bing AI container in the engine configs
 * - trusted input gives up as soon as input events are throttled (hidden window)
 */
const fs = require('fs');
const path = require('path');

const EXT = path.join(__dirname, '..', 'rat-extension');
const contentSrc = fs.readFileSync(path.join(EXT, 'content.js'), 'utf8');
function extract(src, name) {
  const start = src.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`function ${name} not found`);
  let depth = 0;
  for (let i = src.indexOf('{', start); i < src.length; i++) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}' && --depth === 0) return src.slice(start, i + 1);
  }
  throw new Error(`function ${name} is not closed`);
}
const window = { location: { origin: 'https://duckduckgo.com' } };
const atob = s => Buffer.from(s, 'base64').toString('binary');
// eslint-disable-next-line no-new-func
const { decodeUrl } = new Function('window', 'atob',
  `${extract(contentSrc, 'bingAdTarget')}\n${extract(contentSrc, 'decodeUrl')}\nreturn { decodeUrl };`)(window, atob);

const b64 = s => Buffer.from(encodeURIComponent(s)).toString('base64');
const target = 'https://www.roastmarket.de/kaffeezubehoer?utm_source=bing&msclkid=abc';
const aclick = `https://www.bing.com/aclick?ld=XYZ&u=${b64(target)}&rlid=1`;
const yjs = `https://duckduckgo.com/y.js?ad_domain=roastmarket.de&ad_provider=bingv7aa&u3=${encodeURIComponent(aclick)}&vqd=4-1`;

describe('DuckDuckGo link decoding (urlDecodingMethod "duckduckgo")', () => {
  test('ad link: target from the embedded Bing click link', () => {
    expect(decodeUrl(yjs, 'duckduckgo')).toBe(target);
  });
  test('ad link without a decodable click link: advertiser domain', () => {
    expect(decodeUrl('https://duckduckgo.com/y.js?ad_domain=tchibo.de&u3=https%3A%2F%2Fwww.bing.com%2Faclick%3Fld%3Dx', 'duckduckgo'))
      .toBe('https://tchibo.de/');
  });
  test('ad link with nothing usable stays as it is', () => {
    const u = 'https://duckduckgo.com/y.js?ad_domain=%3Cscript%3E';
    expect(decodeUrl(u, 'duckduckgo')).toBe(u);
  });
  test('/l/?uddg= links and normal links', () => {
    expect(decodeUrl('https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fa', 'duckduckgo')).toBe('https://example.org/a');
    expect(decodeUrl('https://example.org/x', 'duckduckgo')).toBe('https://example.org/x');
  });
  test('Bing ad links (/aclk) still decode with bing_base64', () => {
    const aclk = `https://www.bing.com/aclk?ld=1&u=${b64(target)}`;
    expect(decodeUrl(aclk, 'bing_base64')).toBe(target);
  });
  test('the decoder never makes a request', () => {
    expect(extract(contentSrc, 'bingAdTarget')).not.toMatch(/fetch|XMLHttpRequest/);
  });
});

describe('engine configs', () => {
  const load = f => JSON.parse(fs.readFileSync(path.join(EXT, 'engines', f), 'utf8'));
  test('DuckDuckGo decodes its own links and takes AI sources from the links in the answer', () => {
    const ddg = load('duckduckgo.json');
    expect(ddg.request.features.urlDecodingMethod).toBe('duckduckgo');
    expect(ddg.selectors.ai_overview.sources[0].container).toContain('[data-react-module-id="wikinlp"] a[href^="http"]');
  });
  test('Bing: a news block (li.b_ans.b_top without AI text) is no AI overview', () => {
    const c = load('bing.json').selectors.ai_overview.container;
    expect(c).toContain('li.b_ans.b_top:has(.cht_mdroot)');
    expect(c.split(',').map(s => s.trim())).not.toContain('li.b_ans.b_top');
  });
});

describe('trusted input gives up when input events are throttled', () => {
  const humanSrc = fs.readFileSync(path.join(EXT, 'lib', 'human.js'), 'utf8');
  let delays;
  let api;
  beforeEach(() => {
    jest.useFakeTimers();
    delays = {};
    const chrome = {
      runtime: {},
      debugger: {
        onDetach: { addListener: () => {} },
        sendCommand: (target, method, params, cb) => setTimeout(() => cb({}), delays[method] || 5),
        attach: (t, v, cb) => cb(), detach: (t, cb) => cb(),
      },
      tabs: { onRemoved: { addListener: () => {} }, get: async () => ({ windowId: 1, active: true }), update: async () => {} },
      windows: { update: async () => {} },
    };
    // eslint-disable-next-line no-new-func
    api = new Function('chrome', `${humanSrc}\nreturn { cdpSend, setCdpBudget, withCdp };`)(chrome);
  });
  afterEach(() => jest.useRealTimers());

  async function send(method) {
    const p = api.cdpSend(1, method).then(() => 'ok', e => e.message);
    await jest.advanceTimersByTimeAsync(20000);
    return p;
  }

  test('fast input keeps working', async () => {
    api.setCdpBudget(180000);
    expect(await send('Input.dispatchMouseEvent')).toBe('ok');
    expect(await send('Input.dispatchMouseEvent')).toBe('ok');
  });

  test('one slow input event -> the next one fails at once', async () => {
    api.setCdpBudget(180000);
    delays['Input.dispatchMouseEvent'] = 3000;
    expect(await send('Input.dispatchMouseEvent')).toBe('ok');
    delays['Input.dispatchMouseEvent'] = 5;
    expect(await send('Input.dispatchMouseEvent')).toMatch(/throttled/);
  });

  test('a timed-out input event also stops further input', async () => {
    api.setCdpBudget(180000);
    delays['Input.dispatchMouseEvent'] = 16000;
    expect(await send('Input.dispatchMouseEvent')).toMatch(/timed out/);
    expect(await send('Input.dispatchKeyEvent')).toMatch(/throttled/);
  });

  test('slow non-input commands do not count', async () => {
    api.setCdpBudget(180000);
    delays['Runtime.evaluate'] = 3000;
    expect(await send('Runtime.evaluate')).toBe('ok');
    expect(await send('Input.dispatchMouseEvent')).toBe('ok');
  });

  test('a new budget or a new session starts fresh', async () => {
    api.setCdpBudget(180000);
    delays['Input.dispatchMouseEvent'] = 3000;
    await send('Input.dispatchMouseEvent');
    delays['Input.dispatchMouseEvent'] = 5;
    api.setCdpBudget(180000);
    expect(await send('Input.dispatchMouseEvent')).toBe('ok');
    delays['Input.dispatchMouseEvent'] = 3000;
    await send('Input.dispatchMouseEvent');
    delays['Input.dispatchMouseEvent'] = 5;
    const p = api.withCdp(1, () => api.cdpSend(1, 'Input.dispatchMouseEvent').then(() => 'ok', e => e.message));
    await jest.advanceTimersByTimeAsync(20000);
    expect(await p).toBe('ok');
  });
});
