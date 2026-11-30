/**
 * Only real external links are captured by the extension (rat-extension/content.js).
 * Relative links in a result page (e.g. "/s?tbm=map...", "/maps/place/...") point to
 * the search engine itself and are not SERP elements: they must be dropped.
 */
const fs = require('fs');
const path = require('path');

const src = fs.readFileSync(path.join(__dirname, '..', 'rat-extension', 'content.js'), 'utf8');
/** Source of a top-level function in content.js, found by matching braces. */
function extract(name) {
  const start = src.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`function ${name} not found in content.js`);
  let depth = 0;
  for (let i = src.indexOf('{', start); i < src.length; i++) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}' && --depth === 0) return src.slice(start, i + 1);
  }
  throw new Error(`function ${name} is not closed`);
}

const window = { location: { origin: 'https://www.google.de', href: 'https://www.google.de/search?q=cafe' } };
// eslint-disable-next-line no-new-func
const { externalUrlOrNull, isValidSourceUrl } = new Function('window',
  `${extract('externalUrlOrNull')}\n${extract('isValidSourceUrl')}\nreturn { externalUrlOrNull, isValidSourceUrl };`)(window);

const googleConfig = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'rat-extension', 'engines', 'google.json'), 'utf8'));

describe('externalUrlOrNull (content.js)', () => {
  test.each([
    ['https://example.org/a', 'https://example.org/a'],
    ['http://example.org/a', 'http://example.org/a'],
    ['//cdn.example.org/x', 'https://cdn.example.org/x'],
    ['/s?tbm=map&gs_ri=maps&suggest=p', null],
    ['/maps/place/Cafe+Ahrensburg', null],
    ['search?q=x', null],
    ['javascript:void(0)', null],
    ['data:image/png;base64,AAA', null],
    ['', null],
    [null, null],
    // a missing link written as text by the page (local test 2026-11-30: AI source "https://null/")
    ['//null', null],
    ['https://null/', null],
    ['https://undefined/x', null],
    ['http://localhost:8080/', null],
  ])('%p -> %p', (input, expected) => {
    expect(externalUrlOrNull(input)).toBe(expected);
  });
});

describe('isValidSourceUrl (content.js) with the Google engine', () => {
  test('relative links are never a source', () => {
    expect(isValidSourceUrl('/maps/place/Cafe+Ahrensburg', googleConfig)).toBe(false);
    expect(isValidSourceUrl('/s?tbm=map&gs_ri=maps&suggest=p', googleConfig)).toBe(false);
  });

  test('Google-internal map links are excluded even when absolute', () => {
    expect(isValidSourceUrl('https://www.google.de/s?tbm=map&gs_ri=maps&suggest=p', googleConfig)).toBe(false);
  });

  test('normal external links are sources', () => {
    expect(isValidSourceUrl('https://www.werkenntdenbesten.de/cafe/ahrensburg', googleConfig)).toBe(true);
  });
});

test('every AI-overview citation goes through externalUrlOrNull', () => {
  const pushes = src.match(/currentCitations\.push\(\{[^}]*\}\)/g) || [];
  expect(pushes.length).toBeGreaterThan(0);
  pushes.forEach(p => expect(p).toMatch(/url: externalUrlOrNull\(/));
  expect(src).not.toMatch(/toAbsoluteUrl/);
});

describe('decodeUrl bing_base64 (content.js)', () => {
  // eslint-disable-next-line no-new-func
  const decodeUrl = new Function('window', `${extract('bingAdTarget')}\n${extract('decodeUrl')}\nreturn decodeUrl;`)(window);
  const b64 = s => Buffer.from(s, 'utf8').toString('base64');

  test('organic result links (ck/a, u=a1...)', () => {
    const u = 'a1' + b64('https://de.wikipedia.org/wiki/Tee').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    expect(decodeUrl(`https://www.bing.com/ck/a?!&&p=abc&u=${u}&ntb=1`, 'bing_base64')).toBe('https://de.wikipedia.org/wiki/Tee');
  });

  test('ad links (aclk, u=Base64 of the URL-encoded target)', () => {
    const u = b64(encodeURIComponent('https://www.paulsen-tee.de/?utm_source=bing'));
    expect(decodeUrl(`https://www.bing.com/aclk?ld=e8xyz&u=${u}&rlid=1&ntb=1`, 'bing_base64'))
      .toBe('https://www.paulsen-tee.de/?utm_source=bing');
  });

  test('unknown formats stay unchanged', () => {
    expect(decodeUrl('https://www.bing.com/aclk?ld=e8xyz', 'bing_base64')).toBe('https://www.bing.com/aclk?ld=e8xyz');
    expect(decodeUrl('https://example.org/x', 'none')).toBe('https://example.org/x');
  });
});

test('Bing engine: every ad is its own container with an aclk title link', () => {
  const bing = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'rat-extension', 'engines', 'bing.json'), 'utf8'));
  expect(bing.selectors.ads.container).toContain("h2 a[href*='/aclk']");
  expect(bing.selectors.ads.url).toContain('/aclk');
});

describe('Bing engine: ads from all page areas, shopping ads, videos', () => {
  const bing = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'rat-extension', 'engines', 'bing.json'), 'utf8'));

  test('top shopping area, top area, results and right column are searched', () => {
    expect(bing.selectors.organic.mainCol.split(',').map(s => s.trim())).toEqual(['#b_pole', '#b_topw', '#b_results', '#b_context']);
  });

  test('shopping ads (.pa_item) are ads with their product title', () => {
    expect(bing.selectors.ads.container).toContain('.pa_item');
    expect(bing.selectors.ads.title).toContain('.pa_title');
    expect(bing.selectors.ads.snippet.selector).toContain('.pa_caption');
  });

  test('video tiles take the real video URL from the tile JSON, else the "ourl" attribute', () => {
    expect(bing.selectors.videos.container).toBe('.mc_vtvc');
    expect(bing.selectors.videos.urlFromAttribute).toEqual([
      { selector: '.vrhdata', attribute: 'vrhm', jsonKey: 'murl' },
      { selector: '.mc_vtvc_con_rc', attribute: 'ourl' },
    ]);
  });

  test('content.js searches every mainCol area and supports urlFromAttribute', () => {
    expect(src).toMatch(/document\.querySelectorAll\(areaSelector\)/);
    expect(src).toMatch(/mainAreas\.some\(area => area\.contains\(item\)\)/);
    expect(src).toMatch(/rule\.urlFromAttribute/);
  });
});

describe('titles and snippets (content.js)', () => {
  test('a description that mentions a short title is not discarded', () => {
    // before: blocks containing the title text were skipped, so "Kaffee ist ein ..." was lost for title "Kaffee"
    expect(src).not.toMatch(/!b\.innerText\.includes\(title\)/);
    expect(src).toMatch(/b\.contains\(titleEl\) \|\| titleEl\.contains\(b\)/);
  });

  test('text that is not visibly rendered falls back to the HTML text', () => {
    expect(src).toMatch(/const textOf = el =>/);
    expect(src).toMatch(/el\.textContent/);
  });

  test('Google ads use the current description classes', () => {
    for (const f of ['google.json', 'google_not_personalized.json']) {
      const g = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'rat-extension', 'engines', f), 'utf8'));
      expect(g.selectors.ads.snippet.selector).toContain('.p4wth');
    }
  });
});
