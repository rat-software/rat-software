"""
Checks of a page capture that need no browser (rat-backend/sources/libs/lib_sources.py uses them):
a blank screenshot, and the script that opens inner scroll areas before a full-page screenshot.
"""
import io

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


# Cookie and consent banners that Sources.bypass_cookie_banners hides with CSS on every page. Pages also put such
# names on <html> or <body> ("cookies" from Modernizr, "cookie-banner-visible", "ccm-blocked", "show--consent"):
# those two are never hidden (local test 2026-12-04: the whole page was hidden and the screenshot came out white).
# Known banners by their exact name: always hidden.
COOKIE_BANNER_SELECTORS = _selector_list("""
    .cmpboxcontainer, .cmpboxinner, .cmpboxbtns,
    #cookie, .cookie, #cookies, .cookies, #gdpr, .gdpr, #gdpr-modal, .gdpr-modal, #GDPR, .GDPR,
    #consent, .consent, .elementor-popup-modal, #cookie-consent, .cookie-consent,
    #privacy, .privacy, #cookie-modal, .cookie-modal, #cnil, .cnil, #CNIL,
    #privacy-policy, .privacy-policy, [class*="ccm-modal"], [class*="ccm-widget"],
    #cookies-modal, .cookies-modal, #modal-cookie, .modal-cookie, #modal-cookies,
    .cc_container, .cookie-container, .cookies-wrapper, .cookie-box, .cookie__wrap, .consent-container,
    [id^="sp_message_container"], iframe[id^="sp_message_iframe"], [id^="sp_message_"],
    #usercentrics-root, #cookiebanner, #cookie-notice, #BorlabsCookieBox,
    #onetrust-consent-sdk, #onetrust-banner-sdk, .onetrust-pc-dark-filter,
    #didomi-host, #didomi-popup, .didomi-popup-backdrop, .didomi-notice-popup,
    #tarteaucitronRoot, #tarteaucitronAlertBig, #CybotCookiebotDialog,
    .modal-backdrop, .ui-widget-overlay, .reveal-modal-bg, .cdk-overlay-container, .optin__backdrop
""")
# Names that only contain such a word: they also match wrappers of the whole page, so an element that holds the
# page's content (a <main> or <article>, or more than half of all elements) is kept.
COOKIE_BANNER_PATTERNS = _selector_list("""
    [class^="cmpwelcome"], [class^="cmp-"], [id^="cmp-"], [id^="cmpbox"], [class^="cmpbox"],
    [id*="cookie" i], [class*="cookie" i], [id*="consent" i], [class*="consent" i],
    [id*="gdpr" i], [class*="gdpr" i], [id*="cmp" i], [class*="cmp" i], [class*="ccm-"], [id*="ccm-"]
""")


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
