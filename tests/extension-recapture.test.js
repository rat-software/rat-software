/**
 * Recapture of failed pages (rat-extension/lib/recapture.js, recapture-panel.js):
 * check pages are recognised (then the panel waits for the researcher, it never solves them),
 * and the result ZIP has the format RAT's import expects.
 */
const fs = require('fs');
const path = require('path');

const EXT = path.join(__dirname, '..', 'rat-extension');
const lib = fs.readFileSync(path.join(EXT, 'lib', 'recapture.js'), 'utf8');
const panel = fs.readFileSync(path.join(EXT, 'recapture-panel.js'), 'utf8');
// eslint-disable-next-line no-new-func
const { recaptureDetectBlock } = new Function(`${lib}\nreturn { recaptureDetectBlock };`)();

describe('recaptureDetectBlock', () => {
  test('check pages', () => {
    expect(recaptureDetectBlock({ html: '<title>Just a moment...</title><script>window._cf_chl_opt={}</script>', textLength: 60 })).toBe('cloudflare');
    expect(recaptureDetectBlock({ html: '<div id="px-captcha"></div>', textLength: 20 })).toBe('perimeterx');
    expect(recaptureDetectBlock({ html: '<h1>Verify you are human</h1>', textLength: 40 })).toBe('check page');
  });
  test('normal pages, also with a captcha script on a long page', () => {
    expect(recaptureDetectBlock({ html: '<p>Kaffee</p>', textLength: 5000 })).toBeNull();
    expect(recaptureDetectBlock({ html: '<script src="recaptcha/api.js"></script>' + '<p>x</p>'.repeat(10), textLength: 6000 })).toBeNull();
    expect(recaptureDetectBlock({ html: '', textLength: 0 })).toBeNull();
  });
});

describe('recapture panel', () => {
  test('waits for the researcher at a check page and never solves it', () => {
    expect(panel).toMatch(/while \(check\.blocked && !captureAnyway\)/);
    expect(panel).toMatch(/waitForUser\(/);
    expect(lib).not.toMatch(/Input\.dispatch(Mouse|Key)Event/);      // no clicks or typing on the page
  });
  test('result ZIP matches the RAT import', () => {
    expect(panel).toMatch(/format: 'rat-recapture-result'/);
    expect(panel).toMatch(/items\/\$\{entry\.folder\}\/source\.html/);
    expect(panel).toMatch(/items\/\$\{entry\.folder\}\/screenshot\.jpg/);
    expect(panel).toMatch(/study_id: task\.study_id/);
    expect(panel).toMatch(/task file from RAT|rat-recapture-tasks/);
    expect(panel).toMatch(/file_number: number/);
  });
  test('result files are saved by size, without dialog, and remembered for a later run', () => {
    expect(panel).toMatch(/partBytes >= partLimitBytes\(\)\) await savePart\(\)/);
    expect(panel).toMatch(/saveAs: false/);
    expect(panel).toMatch(/RAT-Recapture\/RAT_Recapture_study\$\{task\.study_id\}_/);
    expect(panel).toMatch(/chrome\.storage\.local\.set/);
    // pages only count as done after the file was written completely
    expect(panel.indexOf("await downloadFinished(id)")).toBeLessThan(panel.indexOf("items.forEach(i => saved.add(i.key))"));
    const html = fs.readFileSync(path.join(EXT, 'sidepanel.html'), 'utf8');
    expect(html).toMatch(/id="recapturePartMb" value="150"/);
  });
  test('wide pages are scaled down, long pages cut', () => {
    expect(lib).toMatch(/scale: Math\.min\(1, RECAPTURE_MAX_WIDTH \/ width\)/);
    expect(lib).toMatch(/RECAPTURE_MAX_HEIGHT = 20000/);
  });
  test('the service worker loads the capture part and answers the panel', () => {
    const bg = fs.readFileSync(path.join(EXT, 'background.js'), 'utf8');
    expect(bg).toMatch(/importScripts\([^)]*'lib\/recapture\.js'/);
    expect(bg).toMatch(/case "RECAPTURE_CAPTURE": return await recaptureCapture\(p\.tabId\)/);
    const html = fs.readFileSync(path.join(EXT, 'sidepanel.html'), 'utf8');
    expect(html).toMatch(/<script src="recapture-panel\.js"><\/script>/);
    expect(html).toMatch(/id="recaptureView"/);
  });
});

describe('cookie banners in the recapture (same script as RAT\'s scraper)', () => {
  const ext = fs.readFileSync(path.join(EXT, 'lib', 'cookie-banner.js'), 'utf8');
  const backend = fs.readFileSync(path.join(__dirname, '..', 'rat-backend', 'sources', 'libs', 'cookie_banner.js'), 'utf8');
  test('the extension copy is identical to the scraper\'s script', () => {
    expect(ext).toBe(backend);
    expect(() => new Function(ext)).not.toThrow();         // valid JavaScript
  });
  test('accept is clicked inside banners first, then the rest is hidden', () => {
    expect(ext).toMatch(/for \(const b of banners\(\)\) \{ if \(clickIn\(b\)\) return true; \}/);
    expect(ext.indexOf('clicked = clickAccept()')).toBeLessThan(ext.indexOf('try { hide(); }'));
    expect(ext).toMatch(/:not\(html\):not\(body\)/);
  });
  test('the panel runs it after a check page is passed, before the capture', () => {
    expect(lib).toMatch(/files: \['lib\/cookie-banner\.js'\]/);
    const cookies = panel.indexOf("bg('RECAPTURE_COOKIES'");
    expect(cookies).toBeGreaterThan(panel.indexOf('while (check.blocked && !captureAnyway)'));
    expect(cookies).toBeLessThan(panel.indexOf("bg('RECAPTURE_CAPTURE'"));
    expect(panel).toMatch(/entry\.cookie_banner = 'accepted'/);
  });
});
