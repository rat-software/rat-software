"""
Checks of a page capture that need no browser (rat-backend/sources/libs/lib_sources.py uses them):
a blank screenshot, Chrome's own error page, the cookie banner rules, and the script that opens inner scroll areas
before a full-page screenshot.
"""
import io
import json
import re

# Opens elements that scroll on their own and hold most of the page (height: 100vh; overflow: auto), so that a
# full-page screenshot gets the whole content. The <body> itself counts too: after the scroll lock is lifted
# (overflow: auto on <html> and <body>) a body of 100 % height became its own scroll area and the page measured one
# window high (reolink.com: 805 px instead of 9,569 px). Returns the number of opened elements.
INNER_SCROLL_SCRIPT = """
    const vh = window.innerHeight;
    let opened = 0;
    for (const el of [document.body, ...document.querySelectorAll('body *')]) {
        const st = getComputedStyle(el);
        if (!/(auto|scroll)/.test(st.overflowY)) continue;
        if (el.scrollHeight <= el.clientHeight + 100 || el.clientHeight < vh * 0.5) continue;
        for (let e = el; e && e !== document.documentElement; e = e.parentElement) {
            e.style.setProperty('height', 'auto', 'important');
            e.style.setProperty('max-height', 'none', 'important');
            e.style.setProperty('overflow', 'visible', 'important');
        }
        document.documentElement.style.setProperty('overflow', 'visible', 'important');
        opened++;
    }
    return opened;
"""


def _selector_list(text):
    return ', '.join(s.strip() for s in text.split(',') if s.strip())


# Cookie and consent banners (Sources.bypass_cookie_banners, local test 2026-12-04). Pages also put such names on
# <html> or <body> ("cookies" from Modernizr, "cookie-banner-visible", "ccm-blocked", "show--consent"): those two are
# never hidden (the whole page was hidden and the screenshot came out white).
# Banners of consent tools, by their exact name: always hidden.
COOKIE_BANNER_SELECTORS = _selector_list("""
    .cmpboxcontainer, .cmpboxinner, .cmpboxbtns, [class*="ccm-modal"], [class*="ccm-widget"],
    #gdpr-modal, .gdpr-modal, .elementor-popup-modal, #cookie-consent, .cookie-consent,
    #cookie-modal, .cookie-modal, #cnil, .cnil, #CNIL, #cookies-modal, .cookies-modal, #modal-cookie, .modal-cookie,
    #modal-cookies, .cc_container, .cookie-container, .cookies-wrapper, .cookie-box, .cookie__wrap, .consent-container,
    [id^="sp_message_container"], iframe[id^="sp_message_iframe"], [id^="sp_message_"],
    #usercentrics-root, #cookiebanner, #cookie-notice, #BorlabsCookieBox,
    #onetrust-consent-sdk, #onetrust-banner-sdk, .onetrust-pc-dark-filter,
    #didomi-host, #didomi-popup, .didomi-popup-backdrop, .didomi-notice-popup,
    #tarteaucitronRoot, #tarteaucitronAlertBig, #CybotCookiebotDialog,
    .modal-backdrop, .ui-widget-overlay, .reveal-modal-bg, .cdk-overlay-container, .optin__backdrop
""")
# Plain words and parts of names: they also name content (a recipe card "cookie-card", a section "privacy", an
# article on consent), so such an element is only hidden when it is an overlay (fixed, sticky or a dialog, itself or
# within it) and holds no page content (<main>, <article>, <h1>).
COOKIE_BANNER_PATTERNS = _selector_list("""
    #cookie, .cookie, #cookies, .cookies, #gdpr, .gdpr, #GDPR, .GDPR, #consent, .consent,
    #privacy, .privacy, #privacy-policy, .privacy-policy,
    [class^="cmpwelcome"], [class^="cmp-"], [id^="cmp-"], [id^="cmpbox"], [class^="cmpbox"],
    [id*="cookie" i], [class*="cookie" i], [id*="consent" i], [class*="consent" i],
    [id*="gdpr" i], [class*="gdpr" i], [id*="cmp" i], [class*="cmp" i], [class*="ccm-"], [id*="ccm-"]
""")

# Runs in the page after it loaded (Sources.bypass_cookie_banners). Order matters: first "accept" is clicked in a
# banner (a hidden banner cannot be clicked), then the banners left are hidden. The capture shows the page as after
# consent ("Accept all"); the methods record says so. Sets window.__ratCookieDone when finished.
COOKIE_BANNER_SCRIPT = r"""
(function () {
  const EXACT = __EXACT__;
  const PARTS = __PARTS__;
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
"""
COOKIE_BANNER_SCRIPT = (COOKIE_BANNER_SCRIPT.replace('__EXACT__', json.dumps(COOKIE_BANNER_SELECTORS))
                        .replace('__PARTS__', json.dumps(COOKIE_BANNER_PATTERNS)))


BROWSER_ERROR_MARKERS = ('id="main-frame-error"', "id='main-frame-error'", '<body class="neterror"', 'chrome-error://')
_ERROR_CODE = re.compile(r'\b((?:NET::)?ERR_[A-Z_]+|DNS_PROBE_[A-Z_]+)\b')


def browser_error_page(html, current_url=None):
    """
    The error code (e.g. 'DNS_PROBE_FINISHED_NXDOMAIN') if ``html`` is Chrome's own error page ("This site can't be
    reached", "No internet", the dinosaur game) instead of the website, else None. Chrome shows that page with
    status 200: in a local test (2026-12-04) it was saved as a complete capture of heise.de and idealo.de.
    """
    url = str(current_url or '')
    text = html if isinstance(html, str) else ''
    if not (url.startswith('chrome-error://') or any(m in text for m in BROWSER_ERROR_MARKERS)):
        return None
    found = _ERROR_CODE.search(text)
    return found.group(1) if found else 'browser error page'


def is_blank_screenshot(image_bytes, threshold=3.0):
    """
    True if a screenshot is one plain colour (the page was not drawn yet, or only a white layer was shown): in a
    local test (2026-11-27) 3 of 43 pages were saved as white images and counted as complete. Downscaled grey values
    with a standard deviation below ``threshold`` count as blank; any text or picture is far above it.
    """
    if not image_bytes or not isinstance(image_bytes, (bytes, bytearray)):
        return False
    try:
        from PIL import Image, ImageStat          # here, so the module loads without Pillow (tests)
        with Image.open(io.BytesIO(image_bytes)) as img:
            small = img.convert('L')
            small.thumbnail((160, 1600))
            return ImageStat.Stat(small).stddev[0] < threshold
    except Exception:
        return False
