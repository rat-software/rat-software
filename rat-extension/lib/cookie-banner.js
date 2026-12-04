/**
 * Cookie and consent banners: clicks "accept" inside a banner, then hides the banners that are left and lifts their
 * scroll lock. Used by RAT's scraper (rat-backend/sources/libs/cookie_banner.js, run by Sources.bypass_cookie_banners)
 * and by the extension's recapture (rat-extension/lib/cookie-banner.js): both files must stay identical
 * (tests/test_lib_capture_checks.py checks it), so that saved and recaptured pages look the same.
 *
 * - Banners of consent tools by their exact name (EXACT) are always hidden.
 * - Plain words and parts of names (PARTS: "cookie", "privacy", [class*="consent"] ...) also name content (a recipe
 *   card "cookie-card"), so such an element is only treated as a banner when it is an overlay (fixed, sticky or a
 *   dialog, itself, within it or the small box around it) and holds no page content (<main>, <article>, <h1>).
 * - <html> and <body> are never hidden: pages put classes like "cookies" (Modernizr) or "ccm-blocked" on them, and
 *   the whole page was hidden (local test 2026-12-04).
 * - Order: first "accept" (a hidden banner cannot be clicked), then hiding. The page shows the state after consent.
 * Sets window.__ratCookieDone when finished and window.__ratCookieClicked to the text of the button it clicked.
 */
(function () {
  const EXACT = ".cmpboxcontainer, .cmpboxinner, .cmpboxbtns, [class*=\"ccm-modal\"], [class*=\"ccm-widget\"], #gdpr-modal, .gdpr-modal, .elementor-popup-modal, #cookie-consent, .cookie-consent, #cookie-modal, .cookie-modal, #cnil, .cnil, #CNIL, #cookies-modal, .cookies-modal, #modal-cookie, .modal-cookie, #modal-cookies, .cc_container, .cookie-container, .cookies-wrapper, .cookie-box, .cookie__wrap, .consent-container, [id^=\"sp_message_container\"], iframe[id^=\"sp_message_iframe\"], [id^=\"sp_message_\"], #usercentrics-root, #cookiebanner, #cookie-notice, #BorlabsCookieBox, #onetrust-consent-sdk, #onetrust-banner-sdk, .onetrust-pc-dark-filter, #didomi-host, #didomi-popup, .didomi-popup-backdrop, .didomi-notice-popup, #tarteaucitronRoot, #tarteaucitronAlertBig, #CybotCookiebotDialog, .modal-backdrop, .ui-widget-overlay, .reveal-modal-bg, .cdk-overlay-container, .optin__backdrop";
  const PARTS = "#cookie, .cookie, #cookies, .cookies, #gdpr, .gdpr, #GDPR, .GDPR, #consent, .consent, #privacy, .privacy, #privacy-policy, .privacy-policy, [class^=\"cmpwelcome\"], [class^=\"cmp-\"], [id^=\"cmp-\"], [id^=\"cmpbox\"], [class^=\"cmpbox\"], [id*=\"cookie\" i], [class*=\"cookie\" i], [id*=\"consent\" i], [class*=\"consent\" i], [id*=\"gdpr\" i], [class*=\"gdpr\" i], [id*=\"cmp\" i], [class*=\"cmp\" i], [class*=\"ccm-\"], [id*=\"ccm-\"]";
  const NOT_CONTENT = 'main, article, [role="main"], h1';
  const de = document.documentElement;

  // consent already given, for consent tools that read it from the storage
  const fakeConsent = {
    'cookieconsent_status': 'dismiss', 'sp_message_open': 'false', 'sp_consent': 'true',
    'OptanonAlertBoxClosed': new Date().toISOString(),
    'CookieConsent': '{stamp:%27' + new Date().toISOString() + '%27%2Cnecessary%3Atrue%2Cpreferences%3Atrue%2Cstatistics%3Atrue%2Cmarketing%3Atrue%2Cmethod%3A%27implied%27%2Cver%3A1%2Cutc%3A1600000000000%2Cregion%3A%27de%27}',
    'usercentrics': '{"consents":[]}'
  };
  try { for (const k in fakeConsent) { localStorage.setItem(k, fakeConsent[k]); sessionStorage.setItem(k, fakeConsent[k]); } } catch (e) {}

  function isOverlay(el) {
    const st = getComputedStyle(el);
    return st.position === 'fixed' || st.position === 'sticky' || el.tagName === 'DIALOG'
      || el.getAttribute('role') === 'dialog' || el.getAttribute('aria-modal') === 'true';
  }
  function isPage(el) { return el === de || el === document.body || !!el.querySelector(NOT_CONTENT); }
  // an element named like a banner that is an overlay: itself, something in it, or the small box around it
  function bannerOf(el) {
    if (isPage(el)) return null;
    if (isOverlay(el)) return el;
    const inner = el.getElementsByTagName('*');
    if (inner.length <= 300) { for (const d of inner) { if (isOverlay(d)) return el; } }
    for (let a = el.parentElement; a && a !== document.body && a !== de; a = a.parentElement) {
      if (isOverlay(a)) return (a.getElementsByTagName('*').length <= 300 && !isPage(a)) ? a : null;
    }
    return null;
  }
  function banners() {
    const out = new Set();
    try { document.querySelectorAll(EXACT).forEach(el => { if (!isPage(el)) out.add(el); }); } catch (e) {}
    try { document.querySelectorAll(PARTS).forEach(el => { const b = bannerOf(el); if (b) out.add(b); }); } catch (e) {}
    return out;
  }

  // 1. click "accept" inside a banner (whole words only; never "settings", "reject", "only necessary", ...)
  const ACCEPT = /(^|[^\p{L}])(alle akzeptieren|alles akzeptieren|akzeptieren|zustimmen|alle zulassen|alles zulassen|zulassen|einverstanden|verstanden|alles klar|ok|okay|accept all|accept|allow all|allow|got it|i agree|agree|tout accepter|accepter|j'accepte|compris|aceptar todo|aceptar|estoy de acuerdo|entendido|accetta tutto|accetta|acconsento|capito|alles accepteren|accepteren|akkoord|begrepen|zaakceptuj wszystko|akceptuj|zgadzam się|rozumiem)(?=$|[^\p{L}])/iu;
  const NEGATIVE = /(ablehnen|manage|settings|einstellung|anpassen|configure|customi[sz]e|reject|deny|decline|refuse|option|mehr|more|read|lesen|speichern|save|nur |only|necessary|notwendig|essenziell|essential|details)/i;
  const CLICKABLE = 'button, a, input[type="button"], input[type="submit"], [role="button"]';
  function clickIn(root) {
    for (const el of root.querySelectorAll(CLICKABLE)) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      const text = (el.innerText || el.value || el.getAttribute('aria-label') || el.title || '').trim().replace(/\s+/g, ' ');
      if (!text || text.length > 40 || NEGATIVE.test(text)) continue;
      if (el.tagName === 'A' && el.href && !el.href.startsWith('javascript:') && !el.href.includes('#')) continue;
      const lower = text.toLowerCase();
      if (ACCEPT.test(text) || lower === 'alle' || lower === 'all' || el.getAttribute('data-full-consent') === 'true') {
        el.click();
        window.__ratCookieClicked = text;
        return true;
      }
    }
    return false;
  }
  function clickAccept() {
    for (const b of banners()) { if (clickIn(b)) return true; }
    for (const el of document.querySelectorAll('*')) {          // consent tools in a shadow root (Usercentrics)
      if (el.shadowRoot && clickIn(el.shadowRoot)) return true;
    }
    return false;
  }

  // 2. hide the banners left; lift the scroll lock only if the page locks scrolling
  function hide() {
    if (!document.getElementById('rat-cookie-style')) {
      const style = document.createElement('style');
      style.id = 'rat-cookie-style';
      const off = '{display:none!important;visibility:hidden!important;opacity:0!important;pointer-events:none!important}';
      style.textContent = ':is(' + EXACT + '):not(html):not(body) ' + off + '\n[data-rat-banner] ' + off + '\n'
        + 'html.rat-scroll-unlocked, html.rat-scroll-unlocked body {overflow:auto!important;overflow-y:auto!important;'
        + 'position:static!important;height:auto!important}';
      (document.head || de).appendChild(style);
    }
    for (const b of banners()) b.setAttribute('data-rat-banner', '');
    const locked = [de, document.body].some(el => el && /hidden|clip/.test(getComputedStyle(el).overflowY))
      || (document.body && getComputedStyle(document.body).position === 'fixed');
    if (locked) de.classList.add('rat-scroll-unlocked');
  }

  let attempts = 0;
  const timer = setInterval(() => {
    attempts++;
    let clicked = false;
    try { clicked = clickAccept(); } catch (e) {}
    if (clicked || attempts >= 4) {
      clearInterval(timer);
      setTimeout(() => {
        try { hide(); } catch (e) {}
        window.__ratCookieDone = true;
        // banners that appear later are hidden too
        let more = 0;
        const later = setInterval(() => { try { hide(); } catch (e) {} if (++more >= 8) clearInterval(later); }, 1000);
      }, clicked ? 800 : 0);
    }
  }, 700);
})();
