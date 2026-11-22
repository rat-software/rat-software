/**
 * Text of AI answers (rat-extension/content.js): the interface of the answer (Google: disclaimer, copy / share /
 * feedback buttons and form) is removed before segmenting; punctuation right after a citation marker stays with
 * the cited sentence (Bing: segments started with "." and a last segment was only ".").
 */
const fs = require('fs');
const path = require('path');

const EXT = path.join(__dirname, '..', 'rat-extension');
const src = fs.readFileSync(path.join(EXT, 'content.js'), 'utf8');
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
const { leadingPunctuation, tidyPunctuationSpaces, dropFollowUpQuestion } = new Function(
  ['leadingPunctuation', 'tidyPunctuationSpaces', 'dropFollowUpQuestion'].map(extract).join('\n') +
  '\nreturn { leadingPunctuation, tidyPunctuationSpaces, dropFollowUpQuestion };')();

describe('leadingPunctuation', () => {
  test('the full stop after a citation marker belongs to the cited sentence', () => {
    expect(leadingPunctuation('. Allgemeine Informationen')).toBe('.');
    expect(leadingPunctuation('.')).toBe('.');
    expect(leadingPunctuation(' ), und dann')).toBe(' ),');
    expect(leadingPunctuation('?!')).toBe('?!');
  });
  test('ordinary text has none', () => {
    expect(leadingPunctuation('Enton ist ...')).toBe('');
    expect(leadingPunctuation('„Zitat“')).toBe('');
    expect(leadingPunctuation('')).toBe('');
    expect(leadingPunctuation(undefined)).toBe('');
  });
});

describe('tidyPunctuationSpaces', () => {
  test('removes the space a removed marker leaves before a full stop or comma', () => {
    expect(tidyPunctuationSpaces('erinnert sich oft nicht daran . Entwicklung')).toBe('erinnert sich oft nicht daran. Entwicklung');
    expect(tidyPunctuationSpaces('bekannt .')).toBe('bekannt.');
    expect(tidyPunctuationSpaces('Wasser , Eis')).toBe('Wasser, Eis');
  });
  test('leaves numbers, file names and other punctuation alone', () => {
    expect(tidyPunctuationSpaces('Version .NET und 0 .5 m')).toBe('Version .NET und 0 .5 m');
    expect(tidyPunctuationSpaces('Quoi ? Oui !')).toBe('Quoi ? Oui !');
  });
});

describe('content.js uses them', () => {
  test('interface elements are removed before the segments are extracted', () => {
    const block = src.slice(src.indexOf('let clone = textNode.cloneNode(true);'));
    expect(block.indexOf('textConfig.uiElements')).toBeGreaterThan(-1);
    expect(block.indexOf('textConfig.uiElements')).toBeLessThan(block.indexOf('extractSegmentedText('));
  });
  test('segments and full text are tidied', () => {
    expect(extract('extractSegmentedText')).toContain('leadingPunctuation(textFragment)');
    expect(extract('extractSegmentedText')).toContain('tidyPunctuationSpaces(');
    expect(src).toContain('tidyPunctuationSpaces(extractFormattedPlainText(clone.innerHTML))');
  });
});

describe('engine configs', () => {
  test("Google removes the answer's feedback block before segmenting", () => {
    const index = JSON.parse(fs.readFileSync(path.join(EXT, 'engines', 'index.json'), 'utf8'));
    const google = index.filter(f => /^google(?!_images)/.test(f));
    expect(google.length).toBeGreaterThanOrEqual(2);
    google.forEach(f => {
      const cfg = JSON.parse(fs.readFileSync(path.join(EXT, 'engines', f), 'utf8'));
      const sel = cfg.selectors || cfg;
      if (!sel.ai_overview || !sel.ai_overview.text) return;
      expect(sel.ai_overview.text.uiElements).toContain('.DBd2Wb');
    });
  });
});

describe('dropFollowUpQuestion (closing offers can reveal the provider)', () => {
  const google = JSON.parse(fs.readFileSync(path.join(EXT, 'engines', 'google.json'), 'utf8'));
  const pattern = (google.selectors || google).ai_overview.text.followUpQuestion;
  const drop = t => dropFollowUpQuestion(t, pattern);

  test('the offer at the end is removed, in several languages', () => {
    expect(drop('Enton ist ein Pokémon.\n\nMöchtest du mehr über Entons Attacken erfahren?')).toBe('Enton ist ein Pokémon.');
    expect(drop('Antwort.\n\nMöchten Sie einen Vergleich der Modelle sehen?')).toBe('Antwort.');
    expect(drop('Answer.\n\nWould you like me to compare the models?')).toBe('Answer.');
    expect(drop('Réponse.\n\nVoulez-vous en savoir plus ?')).toBe('Réponse.');
    expect(drop('Respuesta.\n\n¿Quieres saber más sobre el tema?')).toBe('Respuesta.');
  });
  test('a single-paragraph offer becomes empty', () => {
    expect(drop('Soll ich dir eine Liste erstellen?')).toBe('');
  });
  test('real questions and other last sentences stay', () => {
    expect(drop('Antwort.\n\nWarum hat Enton Kopfschmerzen?')).toBe('Antwort.\n\nWarum hat Enton Kopfschmerzen?');
    expect(drop('Was ist ein Enton?\n\nEin Pokémon.')).toBe('Was ist ein Enton?\n\nEin Pokémon.');
    expect(drop('Antwort.\n\nMöchtest du mehr wissen, lies den Pokédex.')).toBe('Antwort.\n\nMöchtest du mehr wissen, lies den Pokédex.');
    expect(drop('Möchtest du mehr wissen?\n\nDann lies weiter.')).toBe('Möchtest du mehr wissen?\n\nDann lies weiter.');
  });
  test('without or with a broken pattern nothing changes', () => {
    expect(dropFollowUpQuestion('Antwort.\n\nMöchtest du mehr?', undefined)).toBe('Antwort.\n\nMöchtest du mehr?');
    expect(dropFollowUpQuestion('Antwort.\n\nMöchtest du mehr?', '(')).toBe('Antwort.\n\nMöchtest du mehr?');
  });
  test('Google removes the follow-up block, both Google and Bing check the last paragraph', () => {
    ['google.json', 'google_not_personalized.json', 'google_mobile.json', 'bing.json'].forEach(f => {
      const cfg = JSON.parse(fs.readFileSync(path.join(EXT, 'engines', f), 'utf8'));
      expect((cfg.selectors || cfg).ai_overview.text.followUpQuestion).toBe(pattern);
    });
    expect((google.selectors || google).ai_overview.text.uiElements).toEqual(['.DBd2Wb', '.AHmQrc']);
    expect(src).toContain('lastSeg.text = dropFollowUpQuestion(lastSeg.text, textConfig.followUpQuestion);');
  });
});
