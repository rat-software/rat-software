/**
 * Smaller extraction details (rat-extension/content.js, engines/bing.json):
 * - AI source chips that group several sources ("Lavazza DE +3") do not name each source
 * - a video embedded in an AI overview leaves no segment that is only its duration
 * - Bing short videos take their description from the link's aria-label
 * - Bing entity panel: only the AI summary is the AI text, with its sources
 */
const fs = require('fs');
const path = require('path');

const EXT = path.join(__dirname, '..', 'rat-extension');
const content = fs.readFileSync(path.join(EXT, 'content.js'), 'utf8');
function extract(name) {
  const start = content.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`function ${name} not found`);
  let depth = 0;
  for (let i = content.indexOf('{', start); i < content.length; i++) {
    if (content[i] === '{') depth++;
    else if (content[i] === '}' && --depth === 0) return content.slice(start, i + 1);
  }
  throw new Error(`function ${name} is not closed`);
}

describe('aiChipTitle', () => {
  // eslint-disable-next-line no-new-func
  const aiChipTitle = new Function(`${extract('aiChipTitle')}\nreturn aiChipTitle;`)();
  test.each([
    ['Wikipedia', 'Wikipedia'],
    ['Lavazza DE +3', null],
    ['\u2060samsung.com +2 samsung.com +2', null],
    ['\u2060Wikipedia Wikipedia', 'Wikipedia'],
    ['  Verbraucherportal  Bayern ', 'Verbraucherportal Bayern'],
    ['ab', null],
    ['', null],
    [undefined, null],
  ])('%p -> %p', (input, expected) => expect(aiChipTitle(input)).toBe(expected));
});

// The tests have no DOM; the behaviour was checked against saved Google result pages.
describe('extractSegmentedText: embedded video', () => {
  const src = extract('extractSegmentedText');
  test('the video title is also looked up next to the thumbnail link', () => {
    expect(src).toMatch(/node\.querySelector\(mediaTitleSel\) \|\| \(mediaBox && mediaBox\.querySelector\(mediaTitleSel\)\)/);
  });
  test('a segment that is only the video duration names the video or hands its citation on', () => {
    expect(src).toContain(String.raw`/^(\d{1,2}:)?\d{1,2}:\d{2}$/`);
    expect(src).toMatch(/\[Video: /);
    expect(src).toMatch(/next\.text\.startsWith\(media\.text\)/);
  });
});

describe('Bing engine', () => {
  const bing = JSON.parse(fs.readFileSync(path.join(EXT, 'engines', 'bing.json'), 'utf8'));
  test('short videos: description from the link aria-label, without "click to play"', () => {
    expect(bing.selectors.videos.snippetFromAttribute).toEqual([{ selector: 'a.mc_vtvc_link', attribute: 'aria-label' }]);
    expect(content).toMatch(/rule\.snippetFromAttribute/);
    expect(content).toMatch(/klicken\|click/);
  });
  test('entity panel: AI text is the summary, its source tiles are AI sources', () => {
    expect(bing.selectors.ai_overview.text.selector).toContain('.l_genaibdy .l_wptnewdescov');
    expect(bing.selectors.ai_overview.sources[0].container).toContain('a.l_genai_attr_item');
    expect(bing.selectors.ai_overview.sources[0].title).toContain('.l_genai_attritem_ttl');
  });
  test('the text element is looked up inside the detected overview first', () => {
    expect(content).toMatch(/aiContainer\.matches\(textConfig\.selector\) \? aiContainer : aiContainer\.querySelector\(textConfig\.selector\)/);
  });
});
