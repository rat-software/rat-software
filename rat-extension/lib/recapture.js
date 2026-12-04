/**
 * @file lib/recapture.js
 * Recapture of pages RAT's scraper could not capture: the side panel opens each page of a
 * task file from RAT in the researcher's browser; this part checks whether a page is an
 * anti-bot check and takes the screenshot + HTML. Nothing here ever tries to solve or get
 * around a check: when one is shown, the side panel waits for the person.
 * Loaded into the service worker via importScripts(); uses cdpSend/withCdp from lib/human.js.
 */

const RECAPTURE_STRONG_MARKERS = {
    cloudflare: ['cf_chl_opt', '/cdn-cgi/challenge-platform/', 'cf-browser-verification', 'attention required! | cloudflare'],
    datadome: ['captcha-delivery.com'],
    perimeterx: ['px-captcha'],
    imperva: ['_incapsula_resource', 'incapsula incident id'],
    sucuri: ['sucuri website firewall'],
    'ddos-guard': ['ddos-guard'],
};
const RECAPTURE_WEAK_MARKERS = ['just a moment...', 'verify you are human', 'checking your browser', 'are you a robot',
    'unusual traffic', 'access denied', 'please complete the security check', 'bot verification', 'captcha'];

/** Same rules as the scraper (rat-backend lib_sources.detect_block_page): name of the check, or null. */
function recaptureDetectBlock(page) {
    const html = (page.html || '').toLowerCase();
    const textLength = page.textLength || 0;
    for (const [name, markers] of Object.entries(RECAPTURE_STRONG_MARKERS)) {
        if (textLength < 3000 && markers.some(m => html.includes(m))) return name;
    }
    if (textLength < 800 && RECAPTURE_WEAK_MARKERS.some(m => html.includes(m))) return 'check page';
    return null;
}

/** The page as the browser shows it now: URL, title, length of the visible text, HTML. */
async function recapturePage(tabId) {
    const [res] = await chrome.scripting.executeScript({
        target: { tabId },
        func: () => ({
            url: location.href,
            title: document.title,
            textLength: ((document.body && document.body.innerText) || '').trim().length,
            html: '<!DOCTYPE html>\n' + document.documentElement.outerHTML,
        }),
    });
    if (!res || !res.result) throw new Error('The page could not be read (it may still be loading).');
    return res.result;
}

/** Is the open page an anti-bot check? */
async function recaptureInspect(tabId) {
    const page = await recapturePage(tabId);
    return { url: page.url, title: page.title, blocked: recaptureDetectBlock(page) };
}

/**
 * Cookie and consent banners, as RAT's scraper handles them (lib/cookie-banner.js is an identical copy of
 * rat-backend/sources/libs/cookie_banner.js): "accept" is clicked inside a banner, the banners left are hidden.
 * Recaptured pages then look like the pages RAT saved itself. Returns the text of the button clicked ('' if none).
 */
async function recaptureCookieBanners(tabId) {
    await chrome.scripting.executeScript({ target: { tabId }, files: ['lib/cookie-banner.js'] });
    for (let waited = 0; waited < 6000; waited += 500) {
        await new Promise(resolve => setTimeout(resolve, 500));
        let state;
        try {
            [state] = await chrome.scripting.executeScript({
                target: { tabId },
                func: () => ({ done: window.__ratCookieDone === true, clicked: window.__ratCookieClicked || '' }),
            });
        } catch (e) {
            return '';      // the page reloads after the click (consent stored): nothing left to wait for
        }
        if (state && state.result && state.result.done) return state.result.clicked;
    }
    return '';
}

const RECAPTURE_MAX_WIDTH = 1920;     // wider pages are scaled down (not cut)
const RECAPTURE_MAX_HEIGHT = 20000;   // CSS px; longer pages are cut

/**
 * Screenshot of the whole page (JPEG, base64) and its HTML. Pages wider than 1,920 px are scaled
 * down, pages longer than 20,000 px are cut, to keep the files and the memory manageable.
 */
async function recaptureCapture(tabId) {
    const page = await recapturePage(tabId);
    setCdpBudget(0);   // no time budget: the researcher is at the screen
    const screenshot = await withCdp(tabId, async () => {
        const metrics = await cdpSend(tabId, 'Page.getLayoutMetrics');
        const size = metrics.cssContentSize || metrics.contentSize;
        const width = Math.max(1, Math.ceil(Math.min(size.width, 4000)));
        const clip = {
            x: 0, y: 0,
            scale: Math.min(1, RECAPTURE_MAX_WIDTH / width),
            width,
            height: Math.max(1, Math.ceil(Math.min(size.height, RECAPTURE_MAX_HEIGHT))),
        };
        const res = await cdpSend(tabId, 'Page.captureScreenshot',
            { format: 'jpeg', quality: 75, captureBeyondViewport: true, fromSurface: true, clip });
        if (!res || !res.data) throw new Error('No image data received');
        return res.data;
    });
    return {
        url: page.url,
        title: page.title,
        html: page.html,
        screenshot,
        blocked: recaptureDetectBlock(page),
    };
}
