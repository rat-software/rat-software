/**
 * Decisions of 2026-11-19 (M22, revised the same day):
 * - Real clicks on the result page stay on (needed to expand AI answers and their sources).
 * - Mouse movement and irregular pacing are on by default; typing errors are a separate option, off.
 * - After a captcha the study waits and retries with the same address; switching the proxy is an option, off.
 * - The export says how the results were collected (export_manifest.json "collection").
 */
const fs = require("fs");
const path = require("path");

const EXT = path.join(__dirname, "..", "rat-extension");
const background = fs.readFileSync(path.join(EXT, "background.js"), "utf8");
const sidepanel = fs.readFileSync(path.join(EXT, "sidepanel.js"), "utf8");

function extractFunction(src, name) {
    const start = src.indexOf(`function ${name}(`);
    if (start < 0) throw new Error(`${name} not found`);
    let depth = 0, i = src.indexOf("{", start);
    for (; i < src.length; i++) {
        if (src[i] === "{") depth++;
        else if (src[i] === "}" && --depth === 0) break;
    }
    return src.slice(start, i + 1);
}

describe("default behaviour", () => {
    const block = background.slice(background.indexOf("const DEFAULT_BEHAVIOR"), background.indexOf("};", background.indexOf("const DEFAULT_BEHAVIOR")));
    test("mouse movement and pacing are on, typing errors off, real clicks on", () => {
        expect(block).toMatch(/humanPacing:\s*true/);
        expect(block).toMatch(/humanize:\s*true/);
        expect(block).toMatch(/typos:\s*false/);
        expect(block).toMatch(/trustedInput:\s*true/);
    });
    test("switching the proxy after a captcha is off", () => {
        expect(background).toMatch(/rotateOnCaptcha:\s*false/);
    });
    test("new sessions show the defaults", () => {
        expect(sidepanel).toContain('id="${p}Humanize" checked>');
        expect(sidepanel).toContain('id="${p}HumanPacing" checked>');
        expect(sidepanel).toContain('id="${p}Typos">');
        expect(sidepanel).toContain('id="${p}ProxyRotateOnCaptcha">');
        expect(sidepanel).toContain('id="${p}TrustedInput" checked>');
    });
});

describe("captcha handling", () => {
    const fn = extractFunction(background, "handleCaptchaEvent");
    test("the proxy is switched only when the researcher chose so", () => {
        expect(fn).toContain("if (hasProxies && settings.rotateOnCaptcha)");
        expect(fn).not.toMatch(/if \(hasProxies\) \{\s*const r = await proxyRotate/);
    });
    test("otherwise the study waits and retries", () => {
        expect(fn).toContain("enterWaitMode(sessionId, tabId, waitMin)");
    });
});

describe("mouse movement and typing errors follow their options", () => {
    test("every mouse wander is behind the option", () => {
        const calls = background.split("\n").filter(l => l.includes("await cdpWander(") && !l.includes("async function"));
        expect(calls.length).toBeGreaterThan(0);
        calls.forEach(l => expect(background.slice(background.indexOf(l) - 200, background.indexOf(l) + l.length)).toMatch(/behavior\.humanize/));
    });
    test("typing errors depend on the option", () => {
        expect(background).toContain("typoChance: settings.behavior.typos ? 0.025 : 0");
    });
});

describe("collection settings in the export", () => {
    const collectionSettings = new Function(`${extractFunction(sidepanel, "collectionSettings")}; return collectionSettings;`)();
    test("defaults", () => {
        const c = collectionSettings({ settings: {}, metrics: {}, delays: { min: 5000, max: 10000 } });
        expect(c).toMatchObject({ real_clicks: true, mouse_movement: true, irregular_pacing: true, typing_errors: false, proxies: false,
                                  switch_proxy_after_captcha: false, captchas: 0, delays_seconds: { min: 5, max: 10 } });
    });
    test("chosen options and counts are reported", () => {
        const c = collectionSettings({
            settings: { useProxies: true, proxyMode: "gateway", rotateOnCaptcha: true, proxyBudget: 50,
                        behavior: { humanize: false, humanPacing: true, typedSearch: true, typos: true } },
            metrics: { captchas: 3, rotations: 2 }
        });
        expect(c).toMatchObject({ mouse_movement: false, irregular_pacing: true, typed_search: true, typing_errors: true, proxies: true,
                                  proxy_mode: "gateway", switch_proxy_after_captcha: true, switch_proxy_after_requests: 50,
                                  captchas: 3, proxy_switches: 2 });
    });
    test("pauses are given in seconds (the session keeps milliseconds)", () => {
        expect(collectionSettings({ settings: {}, metrics: {}, delays: { min: 5000, max: 15000 } }).delays_seconds)
            .toEqual({ min: 5, max: 15 });
        expect(collectionSettings({ settings: {}, metrics: {} }).delays_seconds).toBeNull();
    });
    test("the manifest of every export part carries them", () => {
        expect(sidepanel).toContain("collection: collectionSettings(session)");
    });
});
