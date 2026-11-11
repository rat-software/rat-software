/**
 * Helpers of the SERP extractor in rat-extension/content.js:
 * selector priority (titles), values from (JSON) attributes (Bing video URL/title)
 * and snippet text without badges ("Gesponsert").
 */
const fs = require('fs');
const path = require('path');

const src = fs.readFileSync(path.join(__dirname, '..', 'rat-extension', 'content.js'), 'utf8');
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
// eslint-disable-next-line no-new-func
const { splitSelectorList, querySelectorByPriority, valueFromAttributeRules, textWithout } = new Function(
  ['splitSelectorList', 'querySelectorByPriority', 'valueFromAttributeRules', 'textWithout']
    .map(extract).join('\n') + '\nreturn { splitSelectorList, querySelectorByPriority, valueFromAttributeRules, textWithout };')();

/** Minimal element: matches/querySelector by exact selector string, attributes, text, children. */
function el({ sel = [], attrs = {}, text = '', children = [] } = {}) {
  const node = {
    sel, attrs, children, ownText: text,
    matches: s => sel.includes(s),
    getAttribute: a => (a in attrs ? attrs[a] : null),
    querySelectorAll: s => {
      const out = [];
      const walk = n => n.children.forEach(c => { if (c.sel.includes(s)) out.push(c); walk(c); });
      walk(node);
      return out;
    },
    querySelector: s => node.querySelectorAll(s)[0] || null,
    get textContent() { return node.ownText + node.children.map(c => c.textContent).join(''); },
    innerText: '',
    cloneNode: () => clone(node),
    remove() { if (node.parent) node.parent.children = node.parent.children.filter(c => c !== node); },
  };
  children.forEach(c => { c.parent = node; });
  return node;
}
function clone(n) {
  return el({ sel: n.sel, attrs: { ...n.attrs }, text: n.ownText, children: n.children.map(clone) });
}

describe('splitSelectorList', () => {
  test('splits at top-level commas only', () => {
    expect(splitSelectorList(".a, .g:has(.x, .y), [q='a,b'], h3")).toEqual(['.a', '.g:has(.x, .y)', "[q='a,b']", 'h3']);
  });
  test('empty input', () => {
    expect(splitSelectorList('')).toEqual([]);
    expect(splitSelectorList(undefined)).toEqual([]);
  });
});

describe('querySelectorByPriority', () => {
  // Google video: the [role="heading"] wrapper comes first in the document and contains
  // title + channel + date; .cHaqb is only the title. Config order must win.
  const titleOnly = el({ sel: ['.cHaqb'], text: 'Wie funktioniert ein SMARTPHONE' });
  const heading = el({ sel: ['[role="heading"]'], children: [titleOnly, el({ text: 'YouTube · WIE-GEHT-DAS?' })] });
  const item = el({ children: [heading] });

  test('the first selector in the list wins, not the first element in the document', () => {
    expect(querySelectorByPriority(item, '.cHaqb, [role="heading"]')).toBe(titleOnly);
    expect(querySelectorByPriority(item, '[role="heading"], .cHaqb')).toBe(heading);
  });
  test('falls back to later selectors and returns null when nothing matches', () => {
    expect(querySelectorByPriority(item, '.missing, [role="heading"]')).toBe(heading);
    expect(querySelectorByPriority(item, '.missing')).toBeNull();
  });
  test('an invalid selector is skipped', () => {
    const throwing = { querySelector: s => { if (s === ':::') throw new Error('bad'); return s === 'h3' ? 'H3' : null; } };
    expect(querySelectorByPriority(throwing, ':::, h3')).toBe('H3');
  });
});

describe('valueFromAttributeRules (Bing video tiles)', () => {
  const vrhm = JSON.stringify({ murl: 'https://www.youtube.com/watch?v=abc', vt: 'Was ist ein Smartphone?' });
  const rulesUrl = [
    { selector: '.vrhdata', attribute: 'vrhm', jsonKey: 'murl' },
    { selector: '.mc_vtvc_con_rc', attribute: 'ourl' },
  ];

  test('reads a key of a JSON attribute', () => {
    const tile = el({ children: [el({ sel: ['.vrhdata'], attrs: { vrhm } })] });
    expect(valueFromAttributeRules(tile, rulesUrl)).toBe('https://www.youtube.com/watch?v=abc');
    expect(valueFromAttributeRules(tile, { selector: '.vrhdata', attribute: 'vrhm', jsonKey: 'vt' })).toBe('Was ist ein Smartphone?');
  });
  test('falls back to the next rule when the JSON is broken or the key missing', () => {
    const tile = el({ children: [
      el({ sel: ['.vrhdata'], attrs: { vrhm: '{"murl": "https://x' } }),
      el({ sel: ['.mc_vtvc_con_rc'], attrs: { ourl: 'https://www.youtube.com/watch?v=def' } }),
    ] });
    expect(valueFromAttributeRules(tile, rulesUrl)).toBe('https://www.youtube.com/watch?v=def');
  });
  test('a single rule object (old config form) still works, and the item itself can match', () => {
    const tile = el({ sel: ['.mc_vtvc_con_rc'], attrs: { ourl: 'https://t.example/v' } });
    expect(valueFromAttributeRules(tile, { selector: '.mc_vtvc_con_rc', attribute: 'ourl' })).toBe('https://t.example/v');
  });
  test('nothing found -> null', () => {
    expect(valueFromAttributeRules(el(), rulesUrl)).toBeNull();
    expect(valueFromAttributeRules(el(), [null, {}])).toBeNull();
  });
});

describe('textWithout (snippets without badges)', () => {
  test('removes the "Gesponsert" badge and collapses whitespace', () => {
    const badge = el({ sel: ['acf-badge'], text: 'Gesponsert' });
    const desc = el({ children: [badge, el({ text: 'roastmarket -\n der   Kaffee Online Shop.' })] });
    expect(textWithout(desc, ['acf-badge'])).toBe('roastmarket - der Kaffee Online Shop.');
    // the page itself is not changed
    expect(desc.textContent).toContain('Gesponsert');
  });
  test('without removable parts the text is only normalized', () => {
    expect(textWithout(el({ text: '  a\n\nb  ' }), ['acf-badge'])).toBe('a b');
    expect(textWithout(el({ text: 'x  y' }))).toBe('x y');
    expect(textWithout(null, ['acf-badge'])).toBe('');
  });
});

describe('engine configs use the new options correctly', () => {
  const load = f => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'rat-extension', 'engines', f), 'utf8')).selectors;
  test('Bing videos read URL and title from the tile JSON first', () => {
    const v = load('bing.json').videos;
    expect(v.urlFromAttribute[0]).toEqual({ selector: '.vrhdata', attribute: 'vrhm', jsonKey: 'murl' });
    expect(v.titleFromAttribute[0]).toEqual({ selector: '.vrhdata', attribute: 'vrhm', jsonKey: 'vt' });
  });
  test('Bing searches the top area (#b_pole) for the shopping carousel', () => {
    expect(splitSelectorList(load('bing.json').organic.mainCol)).toContain('#b_pole');
  });
  test.each(['google.json', 'google_not_personalized.json'])('%s: AI follow-up questions are not AI sources', f => {
    const s = load(f);
    expect(s.ai_overview.excludeSourcesWithin).toContain('[data-q]');
    expect(splitSelectorList(s.videos.title)[0]).toBe('.cHaqb');
  });
});
