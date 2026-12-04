"""
Checks of a page capture that need no browser (rat-backend/sources/libs/lib_sources.py uses them):
a blank screenshot, Chrome's own error page, the cookie banner rules, and the script that opens inner scroll areas
before a full-page screenshot.
"""
import io
import json
import os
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


# Cookie and consent banners (Sources.bypass_cookie_banners): the script is a file of its own, shared with the
# extension's recapture (rat-extension/lib/cookie-banner.js, an identical copy). See the comment at its top.
COOKIE_BANNER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cookie_banner.js')
with open(COOKIE_BANNER_FILE, encoding='utf-8') as _f:
    COOKIE_BANNER_SCRIPT = _f.read()
# the two lists of the script: banners of consent tools by name, and plain words that count only for overlays
COOKIE_BANNER_SELECTORS = json.loads(re.search(r'const EXACT = (".*?");\n', COOKIE_BANNER_SCRIPT).group(1))
COOKIE_BANNER_PATTERNS = json.loads(re.search(r'const PARTS = (".*?");\n', COOKIE_BANNER_SCRIPT).group(1))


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
