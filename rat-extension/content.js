/**
 * @file content.js - Version 2.4 (Infinite Scroll State Fix)
 * Content script for the Result Assessment Tool (RAT).
 */

if (!window.ratListenerAdded) {
    window.ratListenerAdded = true;

    // --- CAPTCHA DETECTION ---
    function isCaptchaPage(config) {
        if (!config || !config.captcha) return false;
        
        const bodyText = document.body.innerText.toLowerCase();
        
        let hasUrlIndicator = config.captcha.urlIndicators.some(ind => window.location.href.toLowerCase().includes(ind));
        let hasTextIndicator = config.captcha.textIndicators.some(txt => bodyText.includes(txt));
        let hasSelector = config.captcha.selectors.some(sel => document.querySelector(sel) !== null);

        if (hasUrlIndicator || (hasTextIndicator && hasSelector)) {
            if (!window.captchaAlreadyLogged) {
                 console.warn(`🤖 RAT: CAPTCHA DETECTED by ${config.engine.name} rules!`);
                 window.captchaAlreadyLogged = true;
            }
            return true;
        }
        return false;
    }

    // --- MESSAGE LISTENER ---
    chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
        const config = msg.payload?.config;

        if (msg.action === "SCROLL_AND_PREPARE") {
            if (isCaptchaPage(config)) sendResponse({ success: false, isCaptcha: true });
            else performHumanActions(config, msg.payload || {}).then(() => sendResponse({ success: true, isCaptcha: false }));
            return true;
        }

        if (msg.action === "VIEW_STATE") {
            sendResponse(viewState(config));
            return true;
        }

        if (msg.action === "CLOSE_VIEW") {
            sendResponse({ clicked: clickCloseButton() });
            return true;
        }

        if (msg.action === "GET_METRICS") {
            const at = msg.payload && msg.payload.mouse;
            sendResponse({
                scrollHeight: Math.max(document.body ? document.body.scrollHeight : 0, document.documentElement.scrollHeight),
                innerHeight: window.innerHeight,
                innerWidth: window.innerWidth,
                scrollY: window.scrollY || 0,
                // where the mouse may stand for the next wheel scroll (null: nowhere, scroll by script)
                wheelPoint: safeWheelPoint(at ? at.x : null, at ? at.y : null)
            });
            return true;
        }

        if (msg.action === "GET_ELEMENT_RECT") {
            const sels = (msg.payload && msg.payload.selectors || []).filter(Boolean);
            for (const sel of sels) {
                let el = null;
                try { el = Array.from(document.querySelectorAll(sel)).find(isVisible); } catch (e) { }
                if (el) { sendResponse({ found: true, rect: rectAfterScroll(el) }); return true; }
            }
            sendResponse({ found: false });
            return true;
        }

        if (msg.action === "GET_CLICK_TARGET") {
            sendResponse(findClickTarget(config, msg.payload && msg.payload.kind));
            return true;
        }

        if (msg.action === "VERIFY_TARGET") {
            sendResponse(verifyTarget());
            return true;
        }

        if (msg.action === "GET_NEXT_RECT") {
            if (isCaptchaPage(config)) { sendResponse({ isCaptcha: true }); return true; }
            const btn = findNextButton(config);
            if (!btn) { sendResponse({ found: false }); return true; }
            const anchor = btn.tagName === 'A' ? btn : btn.closest('a');
            let href = anchor ? (anchor.href || "") : "";
            if (!href || href.toLowerCase().startsWith("javascript:")) href = null;
            sendResponse({ found: true, rect: rectAfterScroll(btn), href });
            return true;
        }
        
        if (msg.action === "SCRAPE_SERP") {
            if (isCaptchaPage(config)) sendResponse({ success: false, isCaptcha: true, data: null });
            else {
                try {
                    const data = scrapeGenericData(config, msg.payload.startRank);
                    sendResponse({ success: true, isCaptcha: false, data: data, html_content: document.documentElement.outerHTML });
                } catch (e) {
                    // Report the real error instead of letting the message channel close silently.
                    sendResponse({ success: false, isCaptcha: false, data: null, error: String((e && e.stack) || e) });
                }
            }
            return true;
        }
        
        if (msg.action === "NAVIGATE_NEXT") {
            if (isCaptchaPage(config)) sendResponse({ success: false, isCaptcha: true });
            else navigateToNext(config).then(sendResponse);
            return true;
        }
        
        if (msg.action === "GET_DIMENSIONS") {
            // phone pages: an "open in the app" sheet with a dark backdrop must not cover the screenshot
            if (config && config.device && config.device.type === "mobile") clearAppSheets();
            restoreFloating();
            releaseFloating((config && config.behavior && config.behavior.stickyHeaderSelectors) || []);
            sendResponse({ width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight, deviceScaleFactor: window.devicePixelRatio });
            return true;
        }
        
        if (msg.action === "RESTORE_AFTER_CAPTURE") {
            // the saved HTML is read after the screenshot: it shows the page as the search engine sent it
            sendResponse({ restored: restoreFloating() });
            return true;
        }

        if (msg.action === "CHECK_CAPTCHA") {
            sendResponse({ isCaptcha: isCaptchaPage(config) });
            return true;
        }

        if (msg.action === "WAIT_AI_SETTLED") {
            waitForAiSettled(config, msg.payload || {}).then(sendResponse);
            return true;
        }
    });

    /**
     * One look at an AI answer that may still be written (streamed): "wait", "settled" (text unchanged for quietMs
     * and nothing says it is still running), "absent" (no answer after appearMs) or "timeout" (maxMs reached).
     * state: { len: characters of the answer, busy: an aiBusySelectors element is visible, elapsed, sinceChange } (ms).
     */
    function aiSettleStep(state, opts) {
        if (state.elapsed >= opts.maxMs) return "timeout";
        if (state.busy) return "wait";
        if (state.len === 0) return state.elapsed >= opts.appearMs ? "absent" : "wait";
        return state.sinceChange >= opts.quietMs ? "settled" : "wait";
    }

    /**
     * Waits until the AI answer of the page is complete, before the screenshot and the extraction: search engines
     * write it bit by bit, DuckDuckGo's long answer ("Mehr anzeigen") takes about 10 s (test 2026-12-08), and
     * a fixed pause took screenshots with half an answer and a "Stopp" button. Done when the text of the AI box
     * (selectors.ai_overview.container) has not changed for quietMs and no behavior.aiBusySelectors element is
     * visible; at most maxMs. Pages without an AI box return after appearMs.
     */
    async function waitForAiSettled(config, opts) {
        const ai = config && config.selectors && config.selectors.ai_overview;
        if (!ai || !ai.container) return { present: false, outcome: "absent", ms: 0 };
        const o = { maxMs: opts.maxMs || 45000, quietMs: opts.quietMs || 3000, appearMs: opts.appearMs || 1500 };
        const busySels = (config.behavior && config.behavior.aiBusySelectors) || [];
        const length = () => {
            let n = 0;
            try { document.querySelectorAll(ai.container).forEach(el => { if (isVisible(el)) n += (el.innerText || "").length; }); } catch (e) { }
            return n;
        };
        const busy = () => busySels.some(sel => {
            try { return Array.from(document.querySelectorAll(sel)).some(isVisible); } catch (e) { return false; }
        });
        const start = Date.now();
        let last = length(), changedAt = start, outcome = "wait";
        while (outcome === "wait") {
            await wait(400);
            const now = Date.now(), len = length();
            if (len !== last) { last = len; changedAt = now; }
            outcome = aiSettleStep({ len, busy: busy(), elapsed: now - start, sinceChange: now - changedAt }, o);
        }
        return { present: last > 0, outcome, ms: Date.now() - start, length: last };
    }

    /**
     * Wheel events go to the element under the mouse. Over a map (Google's local map), a picture, an embedded
     * frame or a box with its own scrolling they zoom or scroll that element instead of the page: in a local test
     * (2026-11-27) the page stood still while the map under the resting mouse zoomed in step by step, and the
     * screenshot showed a green, extremely zoomed-in map. True if a wheel at (x, y) scrolls the page.
     */
    function wheelScrollsPage(x, y) {
        const hit = document.elementFromPoint(x, y);
        if (!hit) return false;
        const MEDIA = /^(img|canvas|iframe|video|svg|embed|object|picture)$/i;
        let depth = 0;
        for (let el = hit; el && el !== document.body && el !== document.documentElement; el = el.parentElement, depth++) {
            if (MEDIA.test(el.tagName)) return false;
            if (el.getAttribute('role') === 'application' || /map|karte|carte|mapa|mappa|kaart/i.test(el.getAttribute('aria-roledescription') || '')) return false;
            const style = getComputedStyle(el);
            if (/(auto|scroll)/.test(style.overflowY) && el.scrollHeight > el.clientHeight + 4) return false;
            if (depth < 8) {
                // a box that is mostly a picture (the static map, a pin on it): its own handlers may take the wheel
                const box = el.getBoundingClientRect();
                if (box.width >= 150 && box.height >= 100) {
                    for (const m of [...el.querySelectorAll('img, canvas')].slice(0, 6)) {
                        const r = m.getBoundingClientRect();
                        if (r.width * r.height >= 0.6 * box.width * box.height) return false;
                    }
                }
            }
        }
        return true;
    }

    /** The mouse position if a wheel scrolls the page there, otherwise a free point (page margin first), or null. */
    function safeWheelPoint(x, y) {
        if (x != null && y != null && wheelScrollsPage(x, y)) return { x, y };
        const w = window.innerWidth, h = window.innerHeight;
        for (const fy of [0.5, 0.35, 0.65, 0.2, 0.8]) {
            for (const fx of [0.03, 0.95, 0.5, 0.25, 0.75, 0.12, 0.88]) {
                const p = { x: Math.round(w * fx), y: Math.round(h * fy) };
                if (wheelScrollsPage(p.x, p.y)) return p;
            }
        }
        return null;
    }

    /**
     * Local test 2026-11-30 (Google on phones): "Mehr anzeigen" under the AI overview did not open it in the page but
     * in a full-screen view, and "Mehr anzeigen" in the knowledge panel opened a sheet over a grey backdrop. The
     * screenshot then showed that view instead of the result page. What the page looks like, to compare before and
     * after an expand click: the address, whether the page is locked (no scrolling), the large fixed layers with
     * text, and how many results are visible.
     */
    function viewState(config) {
        const vw = window.innerWidth, vh = window.innerHeight;
        const locked = [document.documentElement, document.body].some(n => n && getComputedStyle(n).overflowY === 'hidden');
        const layers = [...document.body.querySelectorAll('*')].filter(el => {
            const st = getComputedStyle(el);
            const dialog = el.getAttribute('role') === 'dialog' || el.getAttribute('aria-modal') === 'true';
            if (st.position !== 'fixed' && !dialog) return false;
            if (!isVisible(el)) return false;
            const r = el.getBoundingClientRect();
            if (r.width * r.height < (dialog ? 0.3 : 0.5) * vw * vh) return false;
            return (el.innerText || '').trim().length >= 20;
        });
        const outer = layers.filter(el => !layers.some(o => o !== el && o.contains(el)));
        let results = 0;
        const sel = config && config.selectors && config.selectors.organic && config.selectors.organic.container;
        if (sel) { try { results = [...document.querySelectorAll(sel)].filter(isVisible).length; } catch (e) { } }
        return { url: location.href, locked, layers: outer.length, results };
    }

    /** A visible close / back button (scripted click). Returns its label, or "" if there is none. */
    function clickCloseButton() {
        const WORDS = /^(schließen|close|zurück|back|fertig|done|ok|×|✕|x|cerrar|fermer|chiudi|sluiten|fechar|stäng|luk|sulje|zamknij|закрыть|閉じる)$/i;
        const PART = /(schließen|close|zurück|back|cerrar|fermer|chiudi|sluiten|fechar)/i;
        for (const el of document.querySelectorAll('button, [role="button"], a[aria-label], div[aria-label][jsaction]')) {
            if (!isVisible(el)) continue;
            const text = (el.innerText || '').trim();
            const label = (el.getAttribute('aria-label') || el.title || '').trim();
            if (!(WORDS.test(text) || WORDS.test(label) || (label && label.length < 40 && PART.test(label)))) continue;
            const a = el.tagName === 'A' ? el : el.closest('a');
            if (a && /^https?:/i.test(a.getAttribute('href') || '')) continue;         // never leave the page
            el.click();
            return (label || text).slice(0, 40);
        }
        return "";
    }

    /**
     * Phone pages (local test 2026-11-26, Bing mobile): a bottom sheet "Weiter in ... Microsoft Bing-App [Öffnen] /
     * Browser [Weiter]" with a dark backdrop covered the result page in the screenshot. Fixed elements that offer
     * an app are hidden, and so is a fixed backdrop without text that covers the window; nothing is clicked (a link
     * could leave the page). A scroll lock the sheet set is lifted. Returns the number of hidden elements.
     */
    function clearAppSheets() {
        const APP = /Weiter in|Fortfahren in|Continue in|Open in|Öffnen in|In der App|in the app|-App\b|\bApp\b/;
        const vw = window.innerWidth, vh = window.innerHeight;
        const fixed = [...document.body.querySelectorAll('*')].filter(el => {
            const p = getComputedStyle(el).position;
            return (p === 'fixed' || p === 'sticky') && isVisible(el);
        });
        const outer = fixed.filter(el => !fixed.some(o => o !== el && o.contains(el)));
        let hidden = 0;
        for (const el of outer) {
            const text = (el.innerText || "").replace(/\s+/g, " ").trim();
            const r = el.getBoundingClientRect();
            const appSheet = text.length > 0 && text.length < 300 && APP.test(text);
            const backdrop = !text && r.width >= vw * 0.9 && r.height >= vh * 0.6;
            if (appSheet || backdrop) {
                el.style.setProperty('display', 'none', 'important');
                hidden++;
            }
        }
        if (hidden) {
            [document.documentElement, document.body].forEach(n => {
                if (getComputedStyle(n).overflow === 'hidden') n.style.setProperty('overflow', 'visible', 'important');
            });
        }
        return hidden;
    }

    /**
     * Local test 2026-11-30 (Google "events in hamburg"): Google's floating "Frage stellen" box (a follow-up question
     * for the AI overview) stood in the middle of the full-page screenshot and covered lines of the AI overview. The
     * engine files list known headers by selector, but such boxes get their position from changing class names.
     * Before the screenshot the page goes to the top, and every floating element the browser reports is released:
     * a sticky one stays where it is in the page, a fixed bar at the top (header, side bar) goes to the top of the page once, other fixed
     * elements (floating boxes and buttons, bars at the bottom) are hidden. A layer that covers most of the window
     * holds the page itself and is left alone. restoreFloating() undoes it all. Returns the number of changed elements.
     */
    function releaseFloating(headerSelectors = []) {
        window.scrollTo(0, 0);
        const vw = window.innerWidth, vh = window.innerHeight;
        // a layer that covers most of the window is left alone, but what floats inside it is handled
        // (Google: the sticky logo of the left bar sits in a fixed layer as large as the window)
        const floating = [...document.body.querySelectorAll('*')].filter(el => {
            const p = getComputedStyle(el).position;
            if ((p !== 'fixed' && p !== 'sticky') || !isVisible(el)) return false;
            const r = el.getBoundingClientRect();
            return r.width * r.height < 0.5 * vw * vh;
        });
        const outer = floating.filter(el => !floating.some(o => o !== el && o.contains(el)));
        let changed = 0;
        for (const el of outer) {
            const r = el.getBoundingClientRect();
            const position = getComputedStyle(el).position;
            // the element's own style attribute, to be put back ("none": it had none)
            el.setAttribute('data-rat-float', el.hasAttribute('style') ? 'style:' + el.getAttribute('style') : 'none');
            if (position === 'sticky') el.style.setProperty('position', 'static', 'important');
            else if (r.top <= 2) el.style.setProperty('position', 'absolute', 'important');   // header, side bar
            else el.style.setProperty('display', 'none', 'important');
            changed++;
        }
        // The engine's known headers: only those that are really fixed go to the top of the page. Before, a style
        // set them all to "absolute"; a header in the flow of the page (Bing on phones, local test 2026-11-30) then
        // took no room any more and covered the first lines of the results in the screenshot.
        for (const sel of headerSelectors) {
            let list = [];
            try { list = document.querySelectorAll(sel); } catch (e) { }
            for (const el of list) {
                if (el.hasAttribute('data-rat-float') || el.closest('[data-rat-float]')) continue;
                if (getComputedStyle(el).position !== 'fixed') continue;
                el.setAttribute('data-rat-float', el.hasAttribute('style') ? 'style:' + el.getAttribute('style') : 'none');
                el.style.setProperty('position', 'absolute', 'important');
                changed++;
            }
        }
        void document.documentElement.offsetHeight;
        return changed;
    }

    /** Undoes releaseFloating() and the engine's header style. Returns the number of restored elements. */
    function restoreFloating() {
        let restored = 0;
        document.querySelectorAll('[data-rat-float]').forEach(el => {
            const before = el.getAttribute('data-rat-float');
            if (before === 'none') el.removeAttribute('style');
            else el.setAttribute('style', before.slice('style:'.length));
            el.removeAttribute('data-rat-float');
            restored++;
        });
        document.querySelectorAll('#rat-capture-style').forEach(s => s.remove());
        return restored;
    }

    // --- ENHANCED HUMAN ACTIONS ---
    // --- TARGET FINDING (used by the background script for trusted clicks) ---
    function isVisible(el) {
        if (!el || !el.getClientRects || el.getClientRects().length === 0) return false;
        const r = el.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) return false;
        const st = getComputedStyle(el);
        return st.visibility !== "hidden" && st.display !== "none" && st.opacity !== "0";
    }

    function rectAfterScroll(el) {
        try { el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" }); } catch (e) { }
        const r = el.getBoundingClientRect();
        return { x: r.left, y: r.top, w: r.width, h: r.height };
    }

    function isRealHref(a) {
        const h = (a.getAttribute('href') || '').trim().toLowerCase();
        return !!h && h !== '#' && !h.startsWith('javascript:');
    }

    /** True for elements that are, sit inside or wrap a real navigation link (tab bars, result cards, product boxes). */
    function isNavigationElement(el) {
        const own = el.closest('a[href]');
        if (own && isRealHref(own)) return true;
        return Array.from(el.querySelectorAll('a[href]')).some(isRealHref);
    }

    /** Single-word keywords must match the whole text ("Walmart & more" is no "more"); multi-word keywords may be part of it. */
    function matchesExpandKeyword(text, keywords) {
        const t = String(text).toLowerCase().replace(/\s+/g, ' ').trim();
        return keywords.some(k => {
            const kw = String(k).toLowerCase().trim();
            if (!kw) return false;
            if (t === kw) return true;
            return kw.includes(' ') && t.includes(kw);
        });
    }

    /** Product tiles, tab bars, menus and headers are never an expand button. */
    function isUnsuitableExpandTarget(el) {
        if (el.querySelector('img, picture, video, canvas')) return true;
        if (el.closest('nav, [role="navigation"], [role="tablist"], [role="menu"], [role="menubar"], [role="listbox"], [role="dialog"], [aria-modal="true"], dialog, header')) return true;
        if (el.closest('[aria-haspopup]:not([aria-haspopup="false"])')) return true;
        const lines = (el.innerText || '').split('\n').map(x => x.trim()).filter(Boolean);
        if (lines.length > 3) return true;
        return el.getBoundingClientRect().top + window.scrollY < 130;
    }

    let lastTarget = null;

    /** Re-checks the last returned click target right before the trusted click: still there, not covered, not a link. */
    function verifyTarget() {
        const el = lastTarget;
        if (!el || !el.isConnected) return { ok: false, reason: "gone" };
        let r = el.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) return { ok: false, reason: "hidden" };
        if (r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) {
            const n = rectAfterScroll(el);
            r = { left: n.x, top: n.y, width: n.w, height: n.h };
        }
        const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
        const dx = r.width * 0.1, dy = r.height * 0.1;
        for (const [px, py] of [[cx, cy], [cx - dx, cy - dy], [cx + dx, cy - dy], [cx - dx, cy + dy], [cx + dx, cy + dy]]) {
            const hit = document.elementFromPoint(px, py);
            if (!hit || !(hit === el || el.contains(hit))) return { ok: false, reason: "covered" };
            const a = hit.closest('a[href]');
            if (a && isRealHref(a)) return { ok: false, reason: "link" };
        }
        return { ok: true, rect: { x: cx - dx, y: cy - dy, w: dx * 2, h: dy * 2 } };
    }

    /** URL of the next page for engines with selectors.pagination.nextUrlParam, or null. */
    function nextPageUrl(config, href) {
        const pg = config.selectors && config.selectors.pagination;
        if (!pg || !pg.nextUrlParam) return null;
        try {
            const u = new URL(href);
            const step = pg.nextUrlStep || 10;
            const current = parseInt(u.searchParams.get(pg.nextUrlParam) || "0", 10) || 0;
            u.searchParams.set(pg.nextUrlParam, String(current + step));
            return u.toString();
        } catch (e) { return null; }
    }

    function findNextButton(config) {
        const pg = config.selectors && config.selectors.pagination;
        if (!pg || pg.type === "infinite_scroll") return null;
        let nextBtn = pg.nextButton ? document.querySelector(pg.nextButton) : null;
        if (!nextBtn && pg.fallbackActiveSibling) {
            const activePage = document.querySelector(pg.fallbackActiveSibling);
            if (activePage && activePage.nextElementSibling) nextBtn = activePage.nextElementSibling.querySelector('a');
        }
        if (!nextBtn && pg.fallbackUrlMath) {
            const match = window.location.href.match(new RegExp(pg.fallbackUrlMath));
            const nextStart = match ? parseInt(match[1]) + 10 : 10;
            nextBtn = document.querySelector(`a[href*="start=${nextStart}"]`);
        }
        return nextBtn;
    }

    /** Next not-yet-clicked consent / popup / expand element as a viewport rect, or {found:false}. */
    function findClickTarget(config, kind) {
        const b = config && config.behavior;
        if (!b) return { found: false };
        const mark = (el) => el.setAttribute('data-rat-clicked', 'true');

        if (kind === "consent") {
            for (const sel of (b.cookieConsentSelectors || [])) {
                let list = [];
                try { list = document.querySelectorAll(`${sel}:not([data-rat-clicked])`); } catch (e) { }
                for (const el of list) {
                    if (!isVisible(el)) continue;
                    mark(el);
                    lastTarget = el;
                    const r = el.getBoundingClientRect();
                    return { found: true, rect: { x: r.left, y: r.top, w: r.width, h: r.height } };
                }
            }
            if (window.location.href.includes("youtube.com") || window.location.href.includes("consent.")) {
                for (const el of document.querySelectorAll('button:not([data-rat-clicked]), yt-button-shape:not([data-rat-clicked])')) {
                    const txt = (el.innerText || "").toLowerCase();
                    if ((txt.includes("alle akzeptieren") || txt.includes("accept all")) && isVisible(el)) {
                        mark(el);
                        lastTarget = el;
                        const r = el.getBoundingClientRect();
                        return { found: true, rect: { x: r.left, y: r.top, w: r.width, h: r.height } };
                    }
                }
            }
            return { found: false };
        }

        if (kind === "popup") {
            for (const sel of (b.popupDismissSelectors || [])) {
                let dlgs = [];
                try { dlgs = document.querySelectorAll(sel); } catch (e) { }
                for (const dlg of dlgs) {
                    if (!isVisible(dlg)) continue;
                    for (const btn of dlg.querySelectorAll('button:not([data-rat-clicked]), [role="button"]:not([data-rat-clicked])')) {
                        const text = (btn.innerText || "").toLowerCase().trim();
                        if (b.popupDismissKeywords && b.popupDismissKeywords.some(k => k.length < 4 ? text === k : text.includes(k)) && isVisible(btn)) {
                            mark(btn);
                            lastTarget = btn;
                            const r = btn.getBoundingClientRect();
                            return { found: true, rect: { x: r.left, y: r.top, w: r.width, h: r.height } };
                        }
                    }
                }
            }
            return { found: false };
        }

        if (kind === "expand") {
            // structure selectors first: clicked without a text check, so they work in every language
            const structural = b.aiExpandStructureSelectors || [];
            for (const sel of [...structural, ...(b.aiExpandSelectors || [])]) {
                let list = [];
                try { list = document.querySelectorAll(`${sel}:not([data-rat-clicked])`); } catch (e) { }
                for (const btn of list) {
                    mark(btn);
                    if (!isVisible(btn)) continue;
                    if (btn.getAttribute('aria-expanded') === 'true') continue;          // already open
                    if (b.aiExpandKeywords && b.aiExpandKeywords.length > 0 && !structural.includes(sel)) {
                        const text = (btn.innerText || btn.getAttribute('aria-label') || btn.title || "").toLowerCase().trim();
                        if (text.length > 80) continue;
                        if (!matchesExpandKeyword(text, b.aiExpandKeywords)) continue;
                    }
                    if (isNavigationElement(btn) || isUnsuitableExpandTarget(btn)) continue;
                    const anchor = btn.tagName === 'A' ? btn : btn.closest('a');
                    if (anchor && (anchor.getAttribute('href') || '').toLowerCase().startsWith('javascript:')) anchor.removeAttribute('href');
                    lastTarget = btn;
                    return { found: true, rect: rectAfterScroll(btn), label: (btn.innerText || btn.getAttribute('aria-label') || btn.title || '').replace(/s+/g, ' ').trim().slice(0, 40) };
                }
            }
            return { found: false };
        }
        return { found: false };
    }

    // --- SCRIPTED FALLBACK (untrusted events) ---
    async function performHumanActions(config, opts = {}) {
        console.log(`🤖 RAT: Starting Enhanced Human Sequence for ${config.engine.name}...`);

        // 1. Aggressive Cookie Banner Dismissal
        if (!opts.skipInteractions && config.behavior.cookieConsentSelectors) {
            for (let sel of config.behavior.cookieConsentSelectors) {
                let btns = document.querySelectorAll(sel);
                for (let btn of btns) {
                    if (btn && btn.offsetParent !== null) { 
                        try { btn.click(); await wait(800); } catch(e) {} 
                    }
                }
            }
            if (window.location.href.includes("youtube.com")) {
                let allBtns = document.querySelectorAll('button, yt-button-shape');
                for (let b of allBtns) {
                    let txt = (b.innerText || "").toLowerCase();
                    if ((txt.includes("alle akzeptieren") || txt.includes("accept all")) && b.offsetParent !== null) {
                        try { b.click(); await wait(800); } catch(e) {}
                    }
                }
            }
        }
        
        if (!opts.skipInteractions && config.behavior.popupDismissSelectors && config.behavior.popupDismissSelectors.length > 0) {
            for (let i = 0; i < 2; i++) {
                let clicked = false;
                for (let sel of config.behavior.popupDismissSelectors) {
                    let dlgs = document.querySelectorAll(sel);
                    for (let dlg of dlgs) {
                        if (dlg.offsetParent === null) continue;
                        let btns = dlg.querySelectorAll('button, [role="button"]');
                        for (let btn of btns) {
                            let text = (btn.innerText || "").toLowerCase().trim();
                            if (config.behavior.popupDismissKeywords && config.behavior.popupDismissKeywords.some(k => k.length < 4 ? text === k : text.includes(k))) {
                                try { btn.click(); clicked = true; break; } catch(e) {}
                            }
                        }
                        if (clicked) break;
                    }
                }
                if (clicked) { await wait(1500); break; }
                await wait(300);
            }
        }

        // 2. Multi-Container Scroll Simulation (Fixed state for Infinite Scroll)
        const getDocHeight = () => Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
        
        // start scrolling where we stopped last time (important for results loaded later)
        let currentY = window.scrollY || 0;
        let maxScrollSteps = opts.skipScroll ? 0 : 10;

        while (currentY < getDocHeight() && maxScrollSteps > 0) {
            currentY += Math.floor(Math.random() * 500) + 300;
            window.scrollTo({ top: currentY, behavior: 'smooth' }); 
            
            document.querySelectorAll('#page-manager, ytd-app, #content, ytd-search').forEach(el => {
                if (el.scrollHeight > el.clientHeight) {
                    try { el.scrollBy({top: 400, behavior: 'smooth'}); } catch(e) {}
                }
            });

            await wait(Math.floor(Math.random() * 300) + 200);
            maxScrollSteps--; 
        }

        await wait(1200);

        // scroll back to the top only if it is NOT infinite scroll
        if (!opts.skipScroll && (!config.selectors.pagination || config.selectors.pagination.type !== "infinite_scroll")) {
            window.scrollTo({ top: 0, behavior: 'smooth' });
            await wait(1500);
        }

if (!opts.skipInteractions && (config.behavior.aiExpandSelectors || config.behavior.aiExpandStructureSelectors)) {
            const structural = config.behavior.aiExpandStructureSelectors || [];
            for (let sel of [...structural, ...(config.behavior.aiExpandSelectors || [])]) {
                // find ALL possible buttons, not only the first (important with generic selectors)
                let buttons = document.querySelectorAll(`${sel}:not([data-rat-clicked])`);
                
                for (let btn of buttons) {
                    btn.setAttribute('data-rat-clicked', 'true'); 
                    if (btn.offsetParent === null) continue; // skip if invisible
                    if (btn.getAttribute('aria-expanded') === 'true') continue; // already open

                    if (config.behavior.aiExpandKeywords && config.behavior.aiExpandKeywords.length > 0 && !structural.includes(sel)) {
                        let text = (btn.innerText || btn.getAttribute('aria-label') || btn.title || "").toLowerCase().trim();
                        
                        // --- NEUER SCHUTZ: Keine riesigen Container anklicken ---
                        // a button text should not be longer than 80 characters. 
                        // Prevents clicking e.g. a whole search result only because it contains "show more".
                        if (text.length > 80) continue; 

                        if (!matchesExpandKeyword(text, config.behavior.aiExpandKeywords)) continue;
                    }
                    if (isNavigationElement(btn) || isUnsuitableExpandTarget(btn)) continue;

                    try {
                        btn.scrollIntoView({ block: "center", behavior: "smooth" });
                        await wait(600);
                        
                        const anchor = btn.tagName === 'A' ? btn : btn.closest('a');
                        if (anchor && (anchor.getAttribute('href') || '').toLowerCase().startsWith('javascript:')) {
                            anchor.removeAttribute('href');
                        }
                        
                        // --- robust click for current Google page structures ---
                        // 1. Nativer Klick
                        btn.click();
                        // 2. simulated mouse events (for jsaction listeners)
                        btn.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
                        btn.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, view: window }));
                        btn.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
                        
                        // 3. fallback: sometimes the event listener is on an inner <span>
                        if (btn.firstElementChild) {
                            btn.firstElementChild.click();
                        }
                        
                        await wait(1500);
                    } catch (err) {}
                }
            }
        }
    }

    // --- UTILS ---
    function wait(ms) { return new Promise(r => setTimeout(r, ms)); }

    /** The elements of an AI box matching selector, in page order, without those inside another match. */
    function aiPartsInOrder(box, selector) {
        let all = [];
        try { all = Array.from(box.querySelectorAll(selector)); } catch (e) { }
        return all.filter(el => !all.some(other => other !== el && other.contains(el)));
    }

    /**
     * Target of a Bing ad click link (/aclk or /aclick ...&u=<Base64 of the URL-encoded target>),
     * decoded locally. The link is never requested: that would count as an ad click.
     */
    function bingAdTarget(urlObj) {
        const uParam = urlObj.searchParams.get('u');
        if (!uParam || !/^\/(aclk|aclick)$/.test(urlObj.pathname)) return null;
        let base64str = uParam.replace(/-/g, '+').replace(/_/g, '/');
        while (base64str.length % 4 !== 0) base64str += '=';
        const target = decodeURIComponent(atob(base64str));
        return /^https?:\/\//i.test(target) ? target : null;
    }

    function decodeUrl(url, method) {
        if (!url || url === "N/A") return "N/A";
        if (method === "duckduckgo") {
            try {
                const urlObj = new URL(url, window.location.origin);
                if (/(^|\.)duckduckgo\.com$/.test(urlObj.hostname)) {
                    // links leaving DuckDuckGo: /l/?uddg=<target>
                    const uddg = urlObj.searchParams.get('uddg');
                    if (urlObj.pathname.startsWith('/l/') && uddg && /^https?:\/\//i.test(uddg)) return uddg;
                    // ads: /y.js?...&u3=<Bing ad click link>&ad_domain=<advertiser>
                    if (urlObj.pathname.startsWith('/y.js')) {
                        const u3 = urlObj.searchParams.get('u3');
                        if (u3) {
                            try {
                                const inner = new URL(u3);
                                const target = /bing\.com$/.test(inner.hostname) ? bingAdTarget(inner) : null;
                                if (target) return target;
                            } catch (e) {}
                        }
                        const domain = urlObj.searchParams.get('ad_domain');
                        if (domain && /^[a-z0-9.-]+\.[a-z]{2,}$/i.test(domain)) return 'https://' + domain + '/';
                    }
                }
            } catch (e) {}
            return url;
        }
        if (method === "bing_base64") {
            try {
                let urlObj = new URL(url);
                let uParam = urlObj.searchParams.get('u');
                if (uParam && uParam.startsWith('a1')) {
                    let base64str = uParam.substring(2);
                    while (base64str.length % 4 !== 0) base64str += '=';
                    return decodeURIComponent(escape(atob(base64str.replace(/-/g, '+').replace(/_/g, '/'))));
                }
                // Bing ads (/aclk?...&u=...): the target is Base64 of the URL-encoded address, without "a1"
                const adTarget = bingAdTarget(urlObj);
                if (adTarget) return adTarget;
            } catch(e) {}
        }
        return url;
    }

    /**
     * Only real external links are captured. A relative link in a result page
     * (e.g. "/s?tbm=map&...", "/maps/place/...") always points to the search
     * engine itself and is not a SERP element, so it is dropped (null).
     * Protocol-relative links ("//example.org/x") are external and kept as https.
     * A web address needs a host with a dot: a missing link that the page wrote as text ("//null",
     * "https://undefined/") is none (local test 2026-11-30: an AI source "https://null/" was saved).
     */
    function externalUrlOrNull(url) {
        if (!url || typeof url !== "string") return null;
        url = url.trim();
        if (url.startsWith("//")) url = "https:" + url;
        if (!/^https?:\/\//i.test(url)) return null;
        try { if (!new URL(url).hostname.includes(".")) return null; } catch (e) { return null; }
        return url;
    }

    /** Split a selector list at top-level commas (keeps ":has(a, b)" and "[x='a,b']" intact). */
    function splitSelectorList(list) {
        const parts = [];
        let depth = 0, quote = null, cur = "";
        for (const ch of String(list || "")) {
            if (quote) { if (ch === quote) quote = null; }
            else if (ch === '"' || ch === "'") quote = ch;
            else if (ch === "(" || ch === "[") depth++;
            else if (ch === ")" || ch === "]") depth--;
            else if (ch === "," && depth === 0) { if (cur.trim()) parts.push(cur.trim()); cur = ""; continue; }
            cur += ch;
        }
        if (cur.trim()) parts.push(cur.trim());
        return parts;
    }

    /**
     * Like root.querySelector(list), but the selectors are tried in the order they are
     * written, not in document order: the first selector that matches wins. Lets an
     * engine config list the precise selector first and broader ones as fallbacks.
     */
    function querySelectorByPriority(root, list) {
        for (const sel of splitSelectorList(list)) {
            try {
                const el = root.querySelector(sel);
                if (el) return el;
            } catch (e) { /* invalid selector in config: try the next one */ }
        }
        return null;
    }

    /**
     * Read a value from an attribute of the item (or of a descendant), optionally a key
     * of a JSON attribute. A rule or a list of rules (first non-empty value wins):
     *   { "selector": ".vrhdata", "attribute": "vrhm", "jsonKey": "murl" }
     */
    function valueFromAttributeRules(item, rules) {
        for (const r of (Array.isArray(rules) ? rules : [rules])) {
            if (!r || !r.attribute) continue;
            const src = r.selector ? (item.matches(r.selector) ? item : item.querySelector(r.selector)) : item;
            let value = src ? src.getAttribute(r.attribute) : null;
            if (value && r.jsonKey) {
                try { value = JSON.parse(value)[r.jsonKey]; } catch (e) { value = null; }
            }
            if (typeof value === "string" && value.trim()) return value.trim();
        }
        return null;
    }

    /** Text of an element without the given sub-elements (e.g. a "Gesponsert" badge), whitespace collapsed. */
    function textWithout(el, removeSelectors) {
        if (!el) return "";
        if (!removeSelectors || !removeSelectors.length || !removeSelectors.some(s => el.querySelector(s))) {
            return ((el.innerText || "").trim() ? el.innerText : (el.textContent || "")).replace(/\s+/g, " ").trim();
        }
        const clone = el.cloneNode(true);
        removeSelectors.forEach(s => clone.querySelectorAll(s).forEach(n => n.remove()));
        // a detached clone has no layout, so innerText is not usable here
        return (clone.textContent || "").replace(/\s+/g, " ").trim();
    }

    function initRankOffset(queryParamName) {
        const urlParams = new URLSearchParams(window.location.search);
        const currentQuery = urlParams.get(queryParamName) || "";
        const isFirstPage = (!urlParams.get('start') || urlParams.get('start') === '0') && (!urlParams.get('first') || urlParams.get('first') === '1');
        
        const STORAGE_KEY_QUERY = "rat_last_query";
        const STORAGE_KEY_COUNT = "rat_organic_count";
        const lastQuery = sessionStorage.getItem(STORAGE_KEY_QUERY);

        let rankOffset = 0;
        if (currentQuery !== lastQuery || isFirstPage) {
            sessionStorage.setItem(STORAGE_KEY_QUERY, currentQuery);
            sessionStorage.setItem(STORAGE_KEY_COUNT, "0");
        } else {
            const storedCount = sessionStorage.getItem(STORAGE_KEY_COUNT);
            if (storedCount) rankOffset = parseInt(storedCount, 10);
        }
        return rankOffset;
    }

	function isValidSourceUrl(url, config) {
        if (!url || typeof url !== 'string') return false;
        url = url.trim();
        if (!externalUrlOrNull(url)) return false;   // relative links are search-engine internal
        if (url.includes('favicon')) return false;
        if (url.includes('gstatic.com')) return false;
        if (url.includes('google.com/search')) return false;
        
        if (config && config.selectors && config.selectors.excludeUrlPatterns) {
            const lowerUrl = url.toLowerCase();
            if (config.selectors.excludeUrlPatterns.some(pattern => lowerUrl.includes(pattern.toLowerCase()))) {
                return false;
            }
        }
        
        try {
            let u = new URL(url, window.location.origin);
            let hostname = u.hostname.replace(/^www\./, '');
            
            let engineHostname = "google.com";
            if (config && config.request && config.request.baseUrl) {
                engineHostname = new URL(config.request.baseUrl.replace("{domain}", "google.com")).hostname.replace(/^www\./, '');
            }

            if ((hostname === engineHostname || hostname.includes('google.') || hostname.includes('bing.')) && (u.pathname === '/' || u.pathname === '')) {
                return false;
            }
        } catch(e) { return false; }

        return true;
    }

    function getCleanDomainAndPath(urlString) {
        try {
            let u = new URL(urlString, window.location.origin);
            let clean = u.hostname.replace(/^www\./, '') + u.pathname;
            
            if (clean.includes('youtube.com/watch') && u.searchParams.has('v')) {
                clean += '?v=' + u.searchParams.get('v');
            }
            return clean.replace(/\/$/, '');
        } catch(e) {
            return urlString.replace(/^https?:\/\/(www\.)?/, '').split('?')[0].split('#')[0].replace(/\/$/, '');
        }
    }

    function extractFormattedPlainText(rawHtml) {
        if (!rawHtml) return "";
        const parser = new DOMParser();
        const doc = parser.parseFromString(rawHtml, 'text/html');
        let text = "";

        function walkDOM(node) {
            if (node.nodeType === Node.TEXT_NODE) {
                text += node.textContent.replace(/\s+/g, ' ');
            } else if (node.nodeType === Node.ELEMENT_NODE) {
                const tag = node.tagName.toUpperCase();
                if (['SCRIPT', 'STYLE', 'NOSCRIPT', 'SVG'].includes(tag)) return; 
                if (tag === 'LI') text += '\n• ';

                node.childNodes.forEach(child => walkDOM(child));

                if (['P', 'H1', 'H2', 'H3', 'H4', 'BR', 'UL', 'OL', 'DIV'].includes(tag)) {
                    text += '\n\n';
                }
            }
        }

        doc.body.childNodes.forEach(child => walkDOM(child));
        text = text.replace(/•[ \t]*(?=\n|$)/g, '');
        text = text.replace(/\n{3,}/g, '\n\n');
        return text.trim();
    }

    /**
     * Title of an AI-overview source chip, or null when the chip text does not name this source.
     * Google labels a chip that groups several sources with the first one only ("Lavazza DE +3"),
     * so that label is not the title of the other sources (they get their host name instead).
     * The chip text is often doubled (visible + screen-reader copy) and has invisible characters.
     */
    function aiChipTitle(text) {
        let t = (text || "").replace(/[​-‍⁠﻿]/g, "").replace(/\s+/g, " ").trim();
        const half = t.length >> 1;
        if (t.length % 2 === 1 && t[half] === " " && t.slice(0, half) === t.slice(half + 1)) t = t.slice(0, half);
        if (/\s\+\d+$/.test(t)) return null;
        return t.length > 2 ? t : null;
    }

    /**
     * Punctuation at the start of a text that follows a citation marker ("Kräfte [1]. Allgemeine ..."):
     * it ends the cited sentence, so it belongs to the segment before the marker.
     */
    function leadingPunctuation(text) {
        const m = (text || "").match(/^\s*[.,;:!?…)\]»”]+/);
        return m ? m[0] : "";
    }

    /** "daran ." -> "daran." (a removed citation marker leaves a space before the full stop or comma). */
    function tidyPunctuationSpaces(text) {
        return (text || "").replace(/[ \t\u00a0]+([.,])(?=\s|$)/g, "$1");
    }

    /**
     * The answer without a closing offer of more help ("Möchtest du mehr über ... erfahren?"): such phrases are
     * typical of one provider and could reveal it to participants. Only the LAST paragraph is checked, and only
     * against the engine's pattern (text.followUpQuestion, case-insensitive).
     */
    // "About this result" / "Informationen zu diesem Ergebnis" ... in the 14 languages the engines offer
    const ABOUT_RESULT = /informa|about this|à propos|sobre est|over dit|om det|om dette|tietoja|о результате|об этом|について/i;

    function dropFollowUpQuestion(text, pattern) {
        if (!text || !pattern) return text || "";
        let re;
        try { re = new RegExp(pattern, "i"); } catch (e) { return text; }
        const cut = text.lastIndexOf("\n");
        const last = text.slice(cut + 1);
        return re.test(last) ? text.slice(0, cut + 1).trimEnd() : text;
    }

    function extractSegmentedText(rawHtml, inlineConfig, config) {
        if (!rawHtml) return [];
        const parser = new DOMParser();
        const doc = parser.parseFromString(rawHtml, 'text/html');
        
        let segments = [];
        let currentText = "";
        let currentCitations = [];

        function walkDOM(node) {
            if (node.nodeType === Node.TEXT_NODE) {
                let textFragment = node.textContent.replace(/\s+/g, ' ');
                if (textFragment.trim().length > 0 && currentCitations.length > 0) {
                    const lead = leadingPunctuation(textFragment);
                    currentText += lead.trim();
                    textFragment = textFragment.slice(lead.length);
                    segments.push({ text: currentText, citations: [...currentCitations] });
                    currentText = ""; currentCitations = [];
                }
                currentText += textFragment;
            } else if (node.nodeType === Node.ELEMENT_NODE) {
                const tag = node.tagName.toUpperCase();
                if (['SCRIPT', 'STYLE', 'NOSCRIPT', 'SVG'].includes(tag)) return; 

                if (inlineConfig && inlineConfig.selector && node.matches(inlineConfig.selector)) {
                    let citeText = node.textContent.replace(/\s+/g, ' ').trim();
                    
                    let uuid = null;
                    if (inlineConfig.dataAttribute && node.hasAttribute(inlineConfig.dataAttribute)) {
                        uuid = node.getAttribute(inlineConfig.dataAttribute);
                    }
                    if (!uuid) {
                        uuid = node.getAttribute('data-icl-uuid');
                        if (!uuid) {
                            let innerUuidNode = node.querySelector('[data-icl-uuid]');
                            if (innerUuidNode) uuid = innerUuidNode.getAttribute('data-icl-uuid');
                        }
                    }

                    let url = null;
                    if (inlineConfig.urlAttribute && node.hasAttribute(inlineConfig.urlAttribute)) {
                        url = node.getAttribute(inlineConfig.urlAttribute);
                    }
                    if (!url) {
                        url = node.getAttribute('href') || node.getAttribute('data-url');
                        if (!url) {
                            let innerLink = node.querySelector('a[href], a[data-url]');
                            if (innerLink) url = innerLink.getAttribute('href') || innerLink.getAttribute('data-url');
                        }
                    }
                    
                    // a marker that wraps the cited sentence itself (Bing on phones: span.gs_cit_txt
                    // data-sups="1,2"): the sentence belongs to the segment, the citation follows it.
                    // wrapsText is true (every marker) or a selector (only those markers: Bing on phones
                    // also shows the desktop answer, whose markers .md_citlink follow the sentence).
                    const wraps = inlineConfig.wrapsText === true
                        || (typeof inlineConfig.wrapsText === 'string' && node.matches(inlineConfig.wrapsText));
                    if (wraps) node.childNodes.forEach(child => walkDOM(child));
                    currentCitations.push({ text: wraps ? '' : citeText, url: externalUrlOrNull(url), uuid: uuid || null, isMedia: false });
                    return;
                }

                if (tag === 'A' && node.hasAttribute('href')) {
                    let url = node.getAttribute('href');
                    if (isValidSourceUrl(url, config) && node.closest('.xrOenc, .ktTVvf, .ZldSN')) {
                        // the title may sit next to the thumbnail link, not inside it
                        const mediaTitleSel = '.Pcfhk, .VfPpkd-mRLv6, h3, .vv-title, [role="heading"]';
                        const mediaBox = node.closest('.xrOenc, .ktTVvf, .ZldSN');
                        let titleNode = node.querySelector(mediaTitleSel) || (mediaBox && mediaBox.querySelector(mediaTitleSel));
                        let mediaTitle = titleNode ? titleNode.textContent.trim() : node.textContent.replace(/\s+/g, ' ').trim();
                        if (!mediaTitle) mediaTitle = "Media Element";
                        
                        node.childNodes.forEach(child => walkDOM(child));
                        currentCitations.push({ text: mediaTitle, url: externalUrlOrNull(url), uuid: null, isMedia: true });
                        return;
                    }
                }

                if (tag === 'LI') {
                    if (currentCitations.length > 0) {
                        segments.push({ text: currentText, citations: [...currentCitations] });
                        currentText = ""; currentCitations = [];
                    }
                    currentText += '\n• ';
                }

                node.childNodes.forEach(child => walkDOM(child));

                if (['P', 'H1', 'H2', 'H3', 'H4', 'BR', 'UL', 'OL', 'DIV'].includes(tag)) {
                    if (currentCitations.length > 0) {
                        segments.push({ text: currentText, citations: [...currentCitations] });
                        currentText = ""; currentCitations = [];
                    }
                    currentText += '\n\n';
                }
            }
        }

        doc.body.childNodes.forEach(child => walkDOM(child));
        
        if (currentText.trim().length > 0 || currentCitations.length > 0) {
            segments.push({ text: currentText, citations: [...currentCitations] });
        }
        
        segments.forEach(seg => {
            seg.text = tidyPunctuationSpaces(seg.text.replace(/•[ \t]*(?=\n|$)/g, '').replace(/\n{3,}/g, '\n\n')).trim();
            // A video embedded in the overview leaves only its duration ("13:54") as text:
            // name the video instead.
            const media = seg.citations.find(c => c.isMedia);
            if (media && (!seg.text || /^(\d{1,2}:)?\d{1,2}:\d{2}$/.test(seg.text))) {
                seg.text = `[Video: ${media.text && media.text !== "Media Element" ? media.text : "embedded video"}]`;
                seg.videoOnly = true;
            }
        });
        // ... unless the video's title follows as the next segment: then that one cites the video.
        for (let i = 0; i < segments.length - 1; i++) {
            const seg = segments[i], next = segments[i + 1];
            if (!seg.videoOnly) continue;
            const media = seg.citations.find(c => c.isMedia);
            if (next.citations.length === 0 && media.text && next.text.startsWith(media.text)) {
                next.citations = seg.citations;
                seg.text = ""; seg.citations = [];
            }
        }
        segments.forEach(seg => delete seg.videoOnly);

        return segments.filter(seg => seg.text !== "" || seg.citations.length > 0);
    }

    // --- GENERIC SCRAPER ---
    function scrapeGenericData(config, passedStartRank) {
        const result = { organic: [], ads: [], images: [], videos: [], ai_overview: { found: false, text_full: "", sources: [], segments: [] } };
        let rankOffset = passedStartRank !== undefined ? passedStartRank : initRankOffset(config.request.params.query);
        const decodeMethod = config.request.features.urlDecodingMethod;
        const selConfig = config.selectors;

        let uuidToUrls = new Map();
        
        function decodeHTMLEntities(text) {
            let t = document.createElement('textarea');
            t.innerHTML = text;
            return t.value;
        }

        function processParsed(item) {
            if (Array.isArray(item)) {
                if (item.length >= 2 && typeof item[0] === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(item[0])) {
                    let uuid = item[0];
                    let urls = findUrlsInArray(item);
                    urls.forEach(url => {
                        if (!uuidToUrls.has(uuid)) uuidToUrls.set(uuid, new Set());
                        uuidToUrls.get(uuid).add(url);
                    });
                }
                item.forEach(subItem => { if (Array.isArray(subItem)) processParsed(subItem); });
            }
        }
        
        function findUrlsInArray(arr) {
            let urls = [];
            for (let i = 0; i < arr.length; i++) {
                let val = arr[i];
                if (typeof val === 'string') {
                    if (isValidSourceUrl(val, config)) urls.push(val);
                } else if (Array.isArray(val)) {
                    urls.push(...findUrlsInArray(val));
                }
            }
            return urls;
        }

        const treeWalker = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_COMMENT, null, false);
        let currentNode = treeWalker.nextNode();
        const commentRegex = /TgQPHd[\s\S]*?\|(\[.*\])/; 
        
        while(currentNode) {
            let commentText = currentNode.nodeValue || "";
            let match = commentText.match(commentRegex);
            if (match) {
                try {
                    let jsonString = decodeHTMLEntities(match[1]);
                    let parsed = JSON.parse(jsonString);
                    processParsed(parsed);
                } catch(e) { } 
            }
            currentNode = treeWalker.nextNode();
        }

		// 1. Process AI Overview
        if (selConfig.ai_overview && selConfig.ai_overview.container) {
            let aiContainer = null;
            const candidates = document.querySelectorAll(selConfig.ai_overview.container);
            
            for (let c of candidates) {
                let isExcluded = false;
                if (selConfig.ai_overview.excludeContainers) {
                    isExcluded = selConfig.ai_overview.excludeContainers.some(ex => c.closest(ex) !== null);
                }
                
                if (!isExcluded) {
                    aiContainer = c;
                    break;
                }
            }

            if (aiContainer) {
                result.ai_overview.found = true;
                const tempSources = new Map();

                if (selConfig.ai_overview.sources) {
                    selConfig.ai_overview.sources.forEach(srcRule => {
                        const sourceElements = document.querySelectorAll(srcRule.container);
                        
                        sourceElements.forEach(el => {
                            let organicContainerSelector = selConfig.organic?.container || null;
                            if (organicContainerSelector && el.closest(organicContainerSelector)) return;
                            // Blocks with their own answer and sources (Google: "Weitere Fragen" follow-ups,
                            // "Ähnliche Fragen" answers) are not part of this overview. The same marker can
                            // also wrap the main overview itself, so only blocks WITHOUT it are excluded.
                            const excludeWithin = selConfig.ai_overview.excludeSourcesWithin || [];
                            if (excludeWithin.some(ex => { const blk = el.closest(ex); return blk && !blk.contains(aiContainer); })) return;
                            
                            let linkEl = null, url = "";
                            
                            if (srcRule.type === "attribute_based") {
                                url = decodeUrl(el.getAttribute(srcRule.urlAttribute) || '', decodeMethod);
                                let title = el.getAttribute(srcRule.titleAttribute) || "Source";
                                if (isValidSourceUrl(url, config)) {
                                    tempSources.set(getCleanDomainAndPath(url), { title: title, url: url, type: "carousel" });
                                }
                                return;
                            }

                            if (srcRule.url) {
                                const urlSelectors = srcRule.url.split(',').map(s => s.trim());
                                for (let selector of urlSelectors) {
                                    let found = el.matches(selector) ? el : el.querySelector(selector);
                                    if (found && (found.href || found.getAttribute('data-url'))) {
                                        linkEl = found;
                                        url = found.href || found.getAttribute('data-url');
                                        break; 
                                    }
                                }
                            }
                            
                            if (!linkEl) {
                                linkEl = el.tagName === 'A' ? el : el.querySelector('a');
                                if (linkEl) url = linkEl.href || linkEl.getAttribute('data-url');
                            }

                            url = decodeUrl(url, decodeMethod);
                            if (!isValidSourceUrl(url, config)) return;

                            let title = ""; let bestLabel = "";
                            const labelCandidates = [el, ...el.querySelectorAll('[aria-label]')];
                            
                            for (let candidate of labelCandidates) {
                                let tempLabel = candidate.getAttribute('aria-label');
                                if (tempLabel) {
                                    let isUiButton = ABOUT_RESULT.test(tempLabel);       // "About this result" in the engines' languages
                                    if (!isUiButton && tempLabel.length > bestLabel.length) bestLabel = tempLabel;
                                }
                            }

                            if (bestLabel) {
                                title = bestLabel.replace(/\.?\s*(Wird in einem neuen Tab geöffnet|Opens in a new tab)\.?/gi, "");
                                title = title.trim().replace(/[\s\-\|·•]+$/, "");
                            }

                            if (!title || title.length < 3) {
                                let titleEl = srcRule.title ? el.querySelector(srcRule.title) : null;
                                title = titleEl ? titleEl.textContent.trim() : linkEl.textContent.trim();
                            }

                            let domainFallback = "";
                            try { domainFallback = new URL(url, window.location.origin).hostname.replace(/^www\./, ''); } catch(e) { domainFallback = "Source"; }
                            if (!title || title.length < 3) title = domainFallback;

                            let cleanKey = getCleanDomainAndPath(url);
                            let existing = tempSources.get(cleanKey);
                            
                            let currentIsDomain = (title.toLowerCase() === domainFallback.toLowerCase()) || title === "Source";
                            let existingIsDomain = existing ? ((existing.title.toLowerCase() === domainFallback.toLowerCase()) || existing.title === "Source") : false;

                            let shouldUpdate = false;
                            if (!existing) shouldUpdate = true;
                            else if (existingIsDomain && !currentIsDomain) shouldUpdate = true; 
                            else if (currentIsDomain === existingIsDomain && title.length > existing.title.length) shouldUpdate = true; 

                            if (shouldUpdate) {
                                tempSources.set(cleanKey, { title: title, url: url, type: "carousel" });
                            }
                        });
                    });

                    let idCounter = 1;
                    for (let [key, data] of tempSources.entries()) {
                        result.ai_overview.sources.push({
                            id: idCounter++, title: data.title, url: data.url, type: data.type || "carousel"
                        });
                    }
                }

                let textConfig = selConfig.ai_overview.text;
                if (textConfig) {
                    // The text element of the detected overview first (Bing has several kinds of
                    // AI answers on one page), then anywhere on the page, else the whole container.
                    let textNode = (aiContainer.matches(textConfig.selector) ? aiContainer : aiContainer.querySelector(textConfig.selector))
                        || document.querySelector(textConfig.selector) || aiContainer;
                    let clone = textNode.cloneNode(true);
                    // combineMatches: the answer comes in parts that follow each other (DuckDuckGo: the short answer,
                    // then the long one after "Mehr anzeigen"): all parts in the box, in page order, none twice
                    const parts = textConfig.combineMatches ? aiPartsInOrder(aiContainer, textConfig.selector) : [];
                    if (parts.length > 1) {
                        clone = document.createElement('div');
                        parts.forEach(el => clone.appendChild(el.cloneNode(true)));
                    }
                    // Interface of the answer (disclaimer, copy / share / feedback buttons and form): removed
                    // before segmenting, so it is neither in a segment nor in the full text.
                    if (textConfig.uiElements && textConfig.uiElements.length > 0) {
                        clone.querySelectorAll(textConfig.uiElements.join(', ')).forEach(e => e.remove());
                    }
                                        
                    let inlineConfig = selConfig.ai_overview.inline_citations || { selector: selConfig.ai_overview.inlineCitationSelector };
                    result.ai_overview.segments = extractSegmentedText(clone.innerHTML, inlineConfig, config);

                    if (textConfig.elementsToRemove && textConfig.elementsToRemove.length > 0) {
                        clone.querySelectorAll(textConfig.elementsToRemove.join(', ')).forEach(e => e.remove());
                    }
                    
                    let textFull = tidyPunctuationSpaces(extractFormattedPlainText(clone.innerHTML));
                    if (textConfig.followUpQuestion) {
                        textFull = dropFollowUpQuestion(textFull, textConfig.followUpQuestion);
                        const segs = result.ai_overview.segments;
                        const lastSeg = segs[segs.length - 1];
                        if (lastSeg) {
                            lastSeg.text = dropFollowUpQuestion(lastSeg.text, textConfig.followUpQuestion);
                            if (!lastSeg.text && lastSeg.citations.length === 0) segs.pop();
                        }
                    }
                    if (textConfig.regexClean) {
                        textFull = textFull.replace(new RegExp(textConfig.regexClean, 'g'), '').trim();
                    }
                    result.ai_overview.text_full = textFull;
                }

                if (result.ai_overview.segments.length > 0) {
                    result.ai_overview.segments.forEach(seg => {
                        let matchedCitationIds = new Set(); 

                        seg.citations.forEach(cit => {
                            if (cit.uuid && /^[0-9,\s]+$/.test(cit.uuid)) {
                                cit.uuid.split(',').forEach(numStr => {
                                    let idNum = parseInt(numStr.trim(), 10);
                                    if (!isNaN(idNum)) {
                                        let matchedSource = result.ai_overview.sources.find(s => s.id === idNum);
                                        if (matchedSource) matchedCitationIds.add(matchedSource.id);
                                    }
                                });
                            }

                            let urlsToMatch = new Set();
                            let decodedCitUrl = decodeUrl(cit.url, decodeMethod);
                            if (isValidSourceUrl(decodedCitUrl, config)) {
                                urlsToMatch.add(decodedCitUrl.trim());
                            }
                            
                            if (cit.uuid && uuidToUrls.has(cit.uuid)) {
                                uuidToUrls.get(cit.uuid).forEach(u => {
                                    // same checks as for the citation's own link (scheme, exclude list)
                                    const decoded = decodeUrl(u, decodeMethod);
                                    if (isValidSourceUrl(decoded, config)) urlsToMatch.add(decoded.trim());
                                });
                            }
                            
                            let sortedUrls = Array.from(urlsToMatch).sort((a, b) => b.length - a.length);
                            let validTargetUrls = [];
                            let domainToPathCount = new Map();

                            sortedUrls.forEach(u => {
                                try {
                                    let urlObj = new URL(u, window.location.origin);
                                    let domain = urlObj.hostname.replace(/^www\./, '');
                                    let path = urlObj.pathname;
                                    if (path && path !== '/') {
                                        validTargetUrls.push(u);
                                        domainToPathCount.set(domain, (domainToPathCount.get(domain) || 0) + 1);
                                    } else {
                                        if (!domainToPathCount.has(domain)) {
                                            validTargetUrls.push(u);
                                            domainToPathCount.set(domain, 1);
                                        }
                                    }
                                } catch(e) { validTargetUrls.push(u); }
                            });

                            validTargetUrls.forEach(targetUrl => {
                                let cleanCit = getCleanDomainAndPath(targetUrl);
                                let matchedSource = result.ai_overview.sources.find(s => getCleanDomainAndPath(s.url) === cleanCit);
                                if (!matchedSource) {
                                    matchedSource = result.ai_overview.sources.find(s => {
                                        let cleanSrc = getCleanDomainAndPath(s.url);
                                        return cleanSrc.includes(cleanCit) || cleanCit.includes(cleanSrc);
                                    });
                                }
                                
                                if (matchedSource) {
                                    matchedCitationIds.add(matchedSource.id);
                                } else {
                                    let newId = result.ai_overview.sources.length + 1;
                                    let newTitle = "Inline Source";
                                    let sourceType = "inline";

                                    if (cit.isMedia) {
                                        newTitle = cit.text && cit.text !== "Media Element" ? cit.text : "Embedded Video";
                                        sourceType = "media";
                                    } else {
                                        const chip = aiChipTitle(cit.text);
                                        if (chip) newTitle = chip;
                                    }

                                    if (newTitle === "Inline Source" || newTitle === "Embedded Video") {
                                        try { newTitle = new URL(targetUrl, window.location.origin).hostname.replace(/^www\./, ''); } catch(e){}
                                    }

                                    result.ai_overview.sources.push({ 
                                        id: newId, title: newTitle, url: externalUrlOrNull(targetUrl), type: sourceType 
                                    });
                                    matchedCitationIds.add(newId);
                                }
                            });
                        });
                        seg.citations = Array.from(matchedCitationIds).sort((a, b) => a - b);
                    });
                }
            }
        }

        // A video shown inside the AI overview is saved there as a source; it is not
        // a video result of its own (Google repeats it as a video tile in the overview).
        const aiSourceUrls = new Set(result.ai_overview.sources.map(src => src.url).filter(Boolean));
        const aiOverviewSelector = selConfig.ai_overview?.container || null;
        const videoInAiOverview = (item, url) =>
            !!aiOverviewSelector && aiSourceUrls.has(url) && !!item.closest(aiOverviewSelector);

        // 2. Process Organic, Images, Videos, and Ads
        // All page areas listed in mainCol are searched (e.g. Bing: top area, results and
        // right column all carry ads). Each element is taken once, in page order.
        const areaSelector = selConfig.organic?.mainCol || selConfig.images?.mainCol || null;
        const mainAreas = areaSelector ? [...document.querySelectorAll(areaSelector)] : [document.documentElement];
        const mainArea = mainAreas.length > 0 ? mainAreas[0] : null;

        if (mainArea) {
            const querySelectors = [];
            if (selConfig.organic?.container) querySelectors.push(selConfig.organic.container);
            if (selConfig.images?.container) querySelectors.push(selConfig.images.container);
            if (selConfig.videos?.container) querySelectors.push(selConfig.videos.container);
            if (selConfig.ads?.container) querySelectors.push(selConfig.ads.container);

            if (querySelectors.length > 0) {
                const allItems = [...document.querySelectorAll(querySelectors.join(', '))]
                    .filter(item => mainAreas.some(area => area.contains(item)));
                
                for (let item of allItems) {
                    
                    const rect = item.getBoundingClientRect();
                    if (rect.height === 0 && rect.width === 0 && (!item.innerText || item.innerText.trim() === "")) continue;

                    let rule = null;
                    let type = "";
                    
                    if (selConfig.ads?.container && item.matches(selConfig.ads.container)) {
                        rule = selConfig.ads;
                        type = "ad";
                    } else if (selConfig.videos?.container && item.matches(selConfig.videos.container)) {
                        rule = selConfig.videos;
                        type = "video";
                    } else if (selConfig.images?.container && item.matches(selConfig.images.container)) {
                        rule = selConfig.images;
                        type = "image";
                        if (selConfig.images.excludeContainers && selConfig.images.excludeContainers.some(ex => item.matches(ex) || item.querySelector(ex))) continue;
                    } else if (selConfig.organic?.container && item.matches(selConfig.organic.container)) {
                        rule = selConfig.organic;
                        type = "organic";
                        if (selConfig.organic.excludeContainers && selConfig.organic.excludeContainers.some(ex => item.matches(ex) || item.querySelector(ex))) continue;
                    }
                    
                    if (!rule) continue;
                    
					const titleEl = rule.title ? querySelectorByPriority(item, rule.title) : null;
					let linkEl = null;

					// 1. link from the title (falls back to the enclosing <a> element)
					if (titleEl) {
						if (titleEl.tagName === 'A') linkEl = titleEl;
						else linkEl = titleEl.querySelector('a') || titleEl.closest('a');
					}

					// 2. link from the URL selector (if the title was no link)
					if (!linkEl && rule.url) {
						let temp = item.querySelector(rule.url);
						if (temp) {
							if (temp.tagName === 'A') linkEl = temp;
							else linkEl = temp.querySelector('a') || temp.closest('a');
						}
					}

					// 3. Letzter Fallback: Das erste <a> Element im Container nehmen
					if (!linkEl) linkEl = item.querySelector('a');
					if (!linkEl) continue;

					// 4. safety check: does the element REALLY have an href attribute?
					if (!linkEl.href && !linkEl.getAttribute('href')) {
						let fallback = item.querySelector('a[href]');
						if (fallback) linkEl = fallback;
						else continue; // no link at all: skip
}
                    
                    const url = decodeUrl(linkEl.href || linkEl.getAttribute('href'), decodeMethod);
                    // innerText is empty for text that is not visibly rendered at this moment
                    // (collapsed or not yet laid out); fall back to the text in the HTML.
                    const textOf = el => el ? ((el.innerText || "").trim() || (el.textContent || "").replace(/\s+/g, " ").trim()) : "";
                    // Optional per engine: title from an attribute when the item has no title element
                    // (e.g. Bing short-video tiles: title only in the tile's JSON or the image alt).
                    const attrTitle = rule.titleFromAttribute ? valueFromAttributeRules(item, rule.titleFromAttribute) : null;
                    let title = (textOf(titleEl) || attrTitle || textOf(linkEl)
                        || (linkEl.getAttribute('aria-label') || linkEl.getAttribute('title') || "").trim()
                        || (type === "video" ? "Video Result" : (type === "image" ? "Image Result" : "Result")))
                        .replace(/\s+/g, " ").trim();

                    let snippet = "";
                    if (rule.snippet && rule.snippet.selector) {
                        if (rule.snippet.selector === "inner_text") {
                            snippet = textOf(item).substring(0, rule.snippet.maxLength || 200).replace(/\n/g, " ");
                        } else {
                            const blocks = item.querySelectorAll(rule.snippet.selector);
                            for (let b of blocks) {
                                // badges such as "Gesponsert" are labels, not part of the snippet
                                const text = textWithout(b, rule.snippet.removeSelectors);
                                // skip only the heading itself, not descriptions that mention the title
                                // (e.g. title "Kaffee", description "Kaffee ist ein ...")
                                const isTitleBlock = (titleEl && (b.contains(titleEl) || titleEl.contains(b))) || text === title;
                                if (text && (!rule.snippet.minLength || text.length > rule.snippet.minLength) && !isTitleBlock) {
                                    snippet = text; break;
                                }
                            }
                        }
                    }

					let imageUrl = "";
                    let finalUrl = url; 

                    try { finalUrl = new URL(finalUrl, window.location.origin).toString(); } catch(e) {}
                    
                    // --- NEUER AD-FILTER (Doppelter Boden) ---
                    // if the original link is a Google ad link, the type is forced to "ad".
                    // So it never ends up in "organic", even if YouTube invents new container names.
                    if (finalUrl.includes('googleadservices.com') || finalUrl.includes('doubleclick.net')) {
                        type = "ad";
                    }
                    // -----------------------------------------

					if (finalUrl.includes('googleadservices.com') || finalUrl.includes('doubleclick.net')) {
						try {
							const u = new URL(finalUrl);
							// a YouTube video:
							if (u.searchParams.has('video_id')) {
								finalUrl = 'https://www.youtube.com/watch?v=' + u.searchParams.get('video_id');
							} 
							// general Google ads (also applies to google.json):
							else if (u.searchParams.has('adurl')) {
								finalUrl = u.searchParams.get('adurl');
							}
						} catch(e) {}
					}

                    const bingLink = item.querySelector('a[m]') || (item.hasAttribute('m') ? item : null);
                    if (bingLink) {
                        const bingDataStr = bingLink.getAttribute('m');
                        if (bingDataStr) {
                            try {
                                const bingData = JSON.parse(bingDataStr);
                                if (bingData.murl) imageUrl = bingData.murl; 
                                if (bingData.purl) finalUrl = bingData.purl; 
                            } catch(e) {}
                        }
                    }

                    if (!imageUrl || finalUrl === url) {
                        const paramLink = item.querySelector('a[href*="imgres?"], a[href*="mediaurl="]');
                        if (paramLink) {
                            try {
                                const urlObj = new URL(paramLink.href, window.location.origin);
                                const highResUrl = urlObj.searchParams.get('imgurl') || urlObj.searchParams.get('mediaurl');
                                if (highResUrl) imageUrl = highResUrl;
                                
                                const hostPageUrl = urlObj.searchParams.get('imgrefurl');
                                if (hostPageUrl) finalUrl = hostPageUrl;
                            } catch(e) {}
                        }
                    }

                    if (!imageUrl && rule.image) {
                        const imgEl = item.querySelector(rule.image);
                        if (imgEl) imageUrl = imgEl.src || imgEl.getAttribute('data-src') || imgEl.getAttribute('src') || "";
                    }

					// Optional per engine: the real target sits in an attribute (e.g. Bing video tiles
					// link to Bing's own video page, the YouTube URL is in "ourl").
					//   "urlFromAttribute": { "selector": ".mc_vtvc_con_rc", "attribute": "ourl" }
					// A list of rules is tried in order; "jsonKey" reads a key of a JSON attribute.
					if (rule.urlFromAttribute) {
						const attrUrl = externalUrlOrNull(valueFromAttributeRules(item, rule.urlFromAttribute));
						if (attrUrl) finalUrl = attrUrl;
					}

					if (!finalUrl || finalUrl === "N/A") continue;

					// YouTube on phones links to m.youtube.com: the same video as on www.youtube.com, so
					// phone and desktop collections can be compared (and RAT saves the same page)
					finalUrl = finalUrl.replace(/^https?:\/\/m\.youtube\.com\//i, 'https://www.youtube.com/');

					// Inline thumbnails (data: URIs, often several KB of base64) are no image URL.
					imageUrl = externalUrlOrNull(imageUrl) || "";
					snippet = snippet.replace(/\s+/g, " ").trim();
                    
                    // --- VERBESSERTER FILTER ---
                    // excludes Shorts only if the URL really belongs to YouTube
                    // (prevents false positives on search engines, e.g. when searching for clothes)
                    if (finalUrl.includes('/shorts/') && finalUrl.includes('youtube.')) {
                        continue;
                    }
                    // ---------------------------

                    const engineHost = config.request.baseUrl.split('/')[2];
                    
                    // Exclude internal routing links except image results
                    if (finalUrl.includes(engineHost) && !finalUrl.includes('/ck/a') && !finalUrl.includes('imgres') && !finalUrl.includes('watch?v=')) {
                        // We allow watch?v= because YouTube scraper needs it
                        if(engineHost !== "www.youtube.com") continue;
                    }

                    if (type === "ad") {
                        result.ads.push({ rank: result.ads.length + 1, title: title, url: finalUrl, snippet: snippet, imageUrl: imageUrl });
                    } else if (type === "video" && isValidSourceUrl(finalUrl, config) && !videoInAiOverview(item, finalUrl)) {
                        const channelEl = rule.channel ? item.querySelector(rule.channel) : null;
                        const durationEl = rule.duration ? item.querySelector(rule.duration) : null;
                        const dateEl = rule.date ? item.querySelector(rule.date) : null;

                        let channelText = channelEl ? channelEl.innerText.trim() : "";
                        let durationText = durationEl ? durationEl.innerText.trim() : "";
                        let dateText = dateEl ? dateEl.innerText.trim() : "";

                        let extraInfo = [channelText, durationText, dateText].filter(Boolean).join(" | ");
                        // Optional per engine: description from an attribute when the tile shows none
                        // (Bing short videos: only the link's aria-label "<title> von YouTube · Dauer: ...").
                        if (!extraInfo && !snippet && rule.snippetFromAttribute) {
                            let attrText = (valueFromAttributeRules(item, rule.snippetFromAttribute) || "").replace(/\s+/g, " ").trim();
                            if (title && attrText.startsWith(title)) attrText = attrText.slice(title.length).replace(/^\s*(von|by|from|de|par)\s+/i, "");
                            // drop the trailing "· Zur Wiedergabe klicken." / "· Click to play."
                            snippet = attrText.replace(/\s*·[^·]*\b(klicken|click|cliquer|clic)\b[^·]*$/i, "").trim();
                        }

                        result.videos.push({ 
                            rank: rankOffset + result.videos.length + 1, 
                            title: title, 
                            url: finalUrl, 
                            snippet: extraInfo || snippet, 
                            imageUrl: imageUrl 
                        });
                    } else if (type === "image" && isValidSourceUrl(finalUrl, config)) {
                        result.images.push({ rank: rankOffset + result.images.length + 1, title: title, url: finalUrl, snippet: snippet, imageUrl: imageUrl });
                    } else if (type === "organic" && isValidSourceUrl(finalUrl, config)) {
                        result.organic.push({ rank: rankOffset + result.organic.length + 1, title: title, url: finalUrl, snippet: snippet, imageUrl: imageUrl });
                    }
                }
            }
        }
        
        sessionStorage.setItem("rat_organic_count", (rankOffset + result.organic.length + result.images.length + result.videos.length).toString());
        return result;
    }

    // --- NAVIGATION ---
    async function navigateToNext(config) {
        if (config.selectors.pagination && config.selectors.pagination.type === "infinite_scroll") {
            const getDocHeight = () => Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
            window.scrollTo(0, getDocHeight());
            
            document.querySelectorAll('#page-manager, ytd-app, #content, ytd-search').forEach(el => {
                if (el.scrollHeight > el.clientHeight) {
                    try { el.scrollTo(0, el.scrollHeight); } catch(e) {}
                }
            });

            await wait(2500); 
            
            if (config.selectors.pagination.nextButton) {
                let btn = document.querySelector(config.selectors.pagination.nextButton);
                // no offsetParent check: web components such as ytd-continuation-item often return null
                if (btn) {
                    try {
                        btn.scrollIntoView({ block: "end", behavior: "smooth" });
                        await wait(800);
                        btn.click();
                    } catch(e){}
                }
            }
            
            await wait(2000); 
            return { success: true };
        }

        const nextBtn = findNextButton(config);

        // pages that ignore a scripted click on their "next" link (Bing on phones): open the link's address
        const pg = config.selectors.pagination || {};
        if (nextBtn && pg.followHref && nextBtn.href && /^https?:/.test(nextBtn.href)) {
            window.location.href = nextBtn.href;
            return { success: true };
        }

        if (nextBtn) {
            nextBtn.scrollIntoView({ block: "center", behavior: "smooth" });
            await wait(1000);
            nextBtn.click();
            return { success: true };
        }
        // pages without a "next" link (e.g. Google on phones loads more results while scrolling):
        // the next page by its URL parameter, e.g. start=10, 20, ...
        const next = nextPageUrl(config, window.location.href);
        if (next) {
            window.location.href = next;
            return { success: true };
        }
        return { success: false };
    }
}