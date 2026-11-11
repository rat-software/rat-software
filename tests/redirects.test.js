/**
 * rat-extension/lib/redirects.js: search-engine redirect links (Google /goto?url=...)
 * are replaced by their real target, read from the 302 Location header via webRequest.
 */
const path = require('path');

function loadModule(redirectTable) {
  jest.resetModules();
  let listener = null;
  global.chrome = { webRequest: { onHeadersReceived: { addListener: fn => { listener = fn; global.__ratListener = fn; } } } };
  global.fetch = jest.fn(url => {
    const location = redirectTable[url];
    // the browser reports the response headers to webRequest before fetch resolves
    if (listener) listener({ tabId: -1, url, statusCode: location ? 302 : 200,
                             responseHeaders: location ? [{ name: 'Location', value: location }] : [] });
    return Promise.resolve({ type: location ? 'opaqueredirect' : 'basic' });
  });
  return require(path.join(__dirname, '..', 'rat-extension', 'lib', 'redirects.js'));
}

const PATTERNS = ['/goto?url=', '/url?'];
const GOTO_A = 'https://www.google.de/goto?url=CAESYwAAA';
const GOTO_B = 'https://www.google.de/goto?url=CAESYwBBB';

describe('lib/redirects.js', () => {
  test('resolves organic, ads and AI-source links and keeps the original', async () => {
    const m = loadModule({ [GOTO_A]: 'https://www.roastmarket.de/kaffee.html', [GOTO_B]: 'https://de.wikipedia.org/wiki/Kaffee' });
    const data = {
      organic: [{ url: GOTO_A }, { url: 'https://example.org/direct' }],
      ads: [{ url: GOTO_B }],
      ai_overview: { sources: [{ url: GOTO_A }] },
    };
    const r = await m.ratResolveRedirectsInResults(data, PATTERNS);
    expect(r).toEqual({ total: 3, resolved: 3 });
    expect(data.organic[0]).toEqual({ url: 'https://www.roastmarket.de/kaffee.html', redirect_url: GOTO_A });
    expect(data.organic[1]).toEqual({ url: 'https://example.org/direct' });
    expect(data.ads[0].url).toBe('https://de.wikipedia.org/wiki/Kaffee');
    expect(data.ai_overview.sources[0].url).toBe('https://www.roastmarket.de/kaffee.html');
    expect(global.fetch).toHaveBeenCalledTimes(2);                    // each unique link requested once
    expect(global.fetch.mock.calls[0][1]).toMatchObject({ redirect: 'manual', credentials: 'omit' });
  });

  test('follows a redirect chain inside the search engine', async () => {
    const m = loadModule({ [GOTO_A]: 'https://www.google.de/url?sa=t&url=https%3A%2F%2Fwww.eilles.de%2Fkaffee' });
    expect(await m.ratResolveRedirect(GOTO_A, PATTERNS)).toBe('https://www.eilles.de/kaffee');
    expect(global.fetch).toHaveBeenCalledTimes(1);                    // second hop decoded from the parameter
  });

  test('decodes /url?q= links without any request', async () => {
    const m = loadModule({});
    expect(await m.ratResolveRedirect('https://www.google.de/url?q=https://www.ndr.de/kaffee&sa=U', PATTERNS))
      .toBe('https://www.ndr.de/kaffee');
    expect(global.fetch).not.toHaveBeenCalled();
  });

  test('keeps the original link when it cannot be resolved', async () => {
    const m = loadModule({});                                         // no redirect answer
    const data = { organic: [{ url: GOTO_A }] };
    const r = await m.ratResolveRedirectsInResults(data, PATTERNS);
    expect(r).toEqual({ total: 1, resolved: 0 });
    expect(data.organic[0]).toEqual({ url: GOTO_A });
  });

  test('does nothing for engines without redirect patterns', async () => {
    const m = loadModule({});
    const data = { organic: [{ url: GOTO_A }] };
    expect(await m.ratResolveRedirectsInResults(data, [])).toEqual({ total: 0, resolved: 0 });
    expect(global.fetch).not.toHaveBeenCalled();
  });

  test('ignores responses of browser tabs', () => {
    const m = loadModule({});
    const waiter = jest.fn();
    m._ratRedirectWaiters.set(GOTO_A, waiter);
    // a page in a browser tab loading the same URL must not answer our own request
    global.__ratListener({ tabId: 7, url: GOTO_A, statusCode: 302, responseHeaders: [{ name: 'Location', value: 'https://evil.example' }] });
    expect(waiter).not.toHaveBeenCalled();
    global.__ratListener({ tabId: -1, url: GOTO_A, statusCode: 302, responseHeaders: [{ name: 'location', value: '/relative-target' }] });
    expect(waiter).toHaveBeenCalledWith('https://www.google.de/relative-target');
  });
});
