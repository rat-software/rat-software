/**
 * toAbsoluteUrl() in the real rat-extension/content.js:
 * relative links from the result page (e.g. Google Maps citations "/s?tbm=map...")
 * must be stored as absolute URLs, otherwise the scraper cannot fetch them.
 */
const fs = require('fs');
const path = require('path');

const src = fs.readFileSync(path.join(__dirname, '..', 'rat-extension', 'content.js'), 'utf8');
const fnSource = src.match(/function toAbsoluteUrl\(url\) \{[\s\S]*?\n    \}/)[0];

function loadToAbsoluteUrl(pageUrl) {
  // eslint-disable-next-line no-new-func
  return new Function('window', `return (${fnSource});`)({ location: { href: pageUrl } });
}

describe('toAbsoluteUrl (content.js)', () => {
  const toAbsoluteUrl = loadToAbsoluteUrl('https://www.google.de/search?q=cafe&hl=de');

  test.each([
    ['/s?tbm=map&gs_ri=maps&suggest=p', 'https://www.google.de/s?tbm=map&gs_ri=maps&suggest=p'],
    ['https://example.org/a', 'https://example.org/a'],
    ['//cdn.example.org/x', 'https://cdn.example.org/x'],
    ['data:image/png;base64,AAA', 'data:image/png;base64,AAA'],
    ['N/A', 'N/A'],
    ['', ''],
    [null, null],
  ])('%p -> %p', (input, expected) => {
    expect(toAbsoluteUrl(input)).toBe(expected);
  });

  test('uses the site of the current result page', () => {
    expect(loadToAbsoluteUrl('https://www.bing.com/search?q=x')('/maps?q=cafe'))
      .toBe('https://www.bing.com/maps?q=cafe');
  });

  test('every citation that is pushed goes through toAbsoluteUrl', () => {
    const pushes = src.match(/currentCitations\.push\(\{[^}]*\}\)/g) || [];
    expect(pushes.length).toBeGreaterThan(0);
    pushes.forEach(p => expect(p).toMatch(/url: toAbsoluteUrl\(/));
  });
});
