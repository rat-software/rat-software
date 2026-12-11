/**
 * Prompt templates for the LLM classifier (rat-frontend/app/static/llm_templates.js):
 * complete, and every template asks for a JSON answer whose keys the export finds
 * (same regular expressions as expected_llm_keys in rat-frontend/app/views/export.py).
 */
const fs = require('fs');
const path = require('path');

const src = fs.readFileSync(path.join(__dirname, '..', 'rat-frontend', 'app', 'static', 'llm_templates.js'), 'utf8');
const window = {};
// eslint-disable-next-line no-new-func
new Function('window', src)(window);
const templates = window.RAT_LLM_TEMPLATES;

function exportKeys(prompt) {
  const block = prompt.match(/\{[\s\S]*\}/);
  if (!block) return [];
  return [...block[0].matchAll(/"([a-zA-Z0-9_-]+)"\s*:/g)].map(m => m[1].toLowerCase());
}

test('there are templates with unique ids', () => {
  expect(templates.length).toBeGreaterThanOrEqual(6);
  expect(new Set(templates.map(t => t.id)).size).toBe(templates.length);
});

describe.each(templates.map(t => [t.id, t]))('template %s', (id, t) => {
  test('is complete', () => {
    for (const key of ['group', 'title', 'description', 'display_name', 'prompt', 'system_prompt']) {
      expect(typeof t[key]).toBe('string');
      expect(t[key].trim().length).toBeGreaterThan(0);
    }
    expect(['all', 'organic', 'ai_overview', 'ai_source']).toContain(t.target_type);
    expect(t.max_tokens).toBeGreaterThanOrEqual(150);
    expect(t.display_name).toMatch(/^[A-Za-z0-9 ]+$/);         // becomes the indicator name LLM_<name>
  });

  test('asks for a JSON object the export can split into columns', () => {
    const keys = exportKeys(t.prompt);
    expect(keys.length).toBeGreaterThanOrEqual(1);
    // the example answer itself is valid JSON
    const example = t.prompt.slice(t.prompt.lastIndexOf('\n{'));
    expect(() => JSON.parse(example)).not.toThrow();
    expect(Object.keys(JSON.parse(example)).map(k => k.toLowerCase())).toEqual(keys);
    expect(t.prompt).toMatch(/ONLY/);                            // answer only with JSON
  });

  test('uses only the {query} placeholder', () => {
    const placeholders = t.prompt.match(/\{[a-z_]+\}/g) || [];
    placeholders.forEach(p => expect(p).toBe('{query}'));
  });
});

test('the stance template is the one from the RAT team', () => {
  const stance = templates.find(t => t.id === 'stance');
  expect(stance.prompt).toContain('Target Question / Search Query: "{query}"');
  expect(exportKeys(stance.prompt)).toEqual(['reasoning', 'stance']);
});

test('a template reads the text unless it asks for the HTML with a matching input length', () => {
  templates.forEach(t => {
    expect([undefined, 'text', 'html']).toContain(t.input_format);
    if (t.input_format === 'html') expect(t.max_context).toBeGreaterThanOrEqual(10000);   // HTML is longer
  });
  const links = templates.find(t => t.id === 'links');
  expect(links.input_format).toBe('html');
  expect(exportKeys(links.prompt)).toEqual(['reasoning', 'outgoing_links', 'affiliate_links', 'advertising_marked']);
});
