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

test('the study design (job file) is named after the study and the date', () => {
    const lib = fs.readFileSync(path.resolve(__dirname, '../rat-extension/lib/storage.js'), 'utf8');
    const grab = (src, name) => {
        const start = src.indexOf(`function ${name}(`);
        let depth = 0, i = src.indexOf('{', start);
        for (; i < src.length; i++) { if (src[i] === '{') depth++; else if (src[i] === '}' && --depth === 0) break; }
        return src.slice(start, i + 1);
    };
    const fileName = new Function(`${grab(lib, 'ratTimestamp')}\n${grab(sp, 'ratSafeName')}
${grab(sp, 'studyDesignFileName')}\nreturn studyDesignFileName;`)();
    const date = new Date(2026, 10, 20, 11, 5);
    expect(fileName('Kaffee Studie: Bäcker/Öl', date)).toBe('RAT_Study_Design_Kaffee_Studie_Bäcker_Öl_2026-11-20_1105.zip');
    expect(fileName('', date)).toBe('RAT_Study_Design_study_2026-11-20_1105.zip');
    expect(sp).not.toContain('rat_job_${sessionId}');
});

test('exports and backups lie directly in Downloads/RAT-Export and RAT-Backup, named after study and time', () => {
    expect(sp).toContain('folder: "RAT-Export",');
    expect(sp).toContain('base: `RAT_Export_${safeName}_${ratTimestamp()}`');
    expect(sp).toContain('folder: "RAT-Backup",');
    expect(sp).not.toMatch(/folder: `RAT-(Export|Backup)\//);
});
