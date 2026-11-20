/**
 * Creating a study session in the side panel (extension 2.4.1):
 * - adding a second engine with infinite scroll (image searches, YouTube) keeps the number of results entered
 * - "Create & Queue" shows why a session could not be created instead of doing nothing
 */
const fs = require('fs');
const path = require('path');

const sp = fs.readFileSync(path.resolve(__dirname, '../rat-extension/sidepanel.js'), 'utf8');

test('infinite-scroll engines switch to "Results" only once and keep the number entered', () => {
    const start = sp.indexOf('pagination.type === "infinite_scroll") {');
    const block = sp.slice(start, start + 600);
    expect(block).toMatch(/if \(limitTypeSelect\.value !== 'RESULTS'\) \{\s*limitTypeSelect\.value = 'RESULTS';\s*document\.getElementById\('sessLimit'\)\.value = 10;\s*\}/);
});

test('Create & Queue reports a failed or missing answer of the background', () => {
    const start = sp.indexOf('chrome.runtime.sendMessage({ action: "CREATE_SESSION", payload }');
    const before = sp.slice(start - 900, start);
    const after = sp.slice(start, start + 700);
    expect(before).toContain('btn.disabled = true');                     // no second session by a double click
    expect(before).toContain('setTimeout(() => fail("no answer from the extension');
    expect(after).toContain('if (lastError || !res || res.error || !res.sessionId)');
    expect(after).toContain('fail(');
    expect(before).toContain("errorDiv.style.display = 'block'");
});
