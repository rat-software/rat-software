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
