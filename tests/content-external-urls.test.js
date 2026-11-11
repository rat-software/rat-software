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
  const decodeUrl = new Function('window', `${extract('decodeUrl')}\nreturn decodeUrl;`)(window);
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
