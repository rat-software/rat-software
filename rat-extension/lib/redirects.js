/**
 * @file lib/redirects.js
 * Resolve search-engine redirect links to the real target URL.
 *
 * Google links every result through its own redirect ("/goto?url=CAES..."); the
 * target address is not in the page. Google answers such a link with a plain
 * HTTP 302 whose Location header is the target. We request the link with
 * redirect: "manual" (the target site itself is never contacted) and read the
 * Location header through chrome.webRequest, because fetch() hides it.
 *
 * Which links are resolved is configured per engine:
 *   engine.request.features.resolveRedirects = ["/goto?url=", "/url?"]
 * Links that carry the target as a query parameter (".../url?q=https://...")
 * are decoded locally without any request.
 */

const RAT_REDIRECT_TIMEOUT_MS = 8000;
const RAT_REDIRECT_MAX_HOPS = 3;
const RAT_REDIRECT_CONCURRENCY = 4;
const RAT_REDIRECT_PARAMS = ["url", "q", "u", "adurl", "dest"];

const _ratRedirectWaiters = new Map();   // requested url -> callback(location | null)

// Observe responses of our own redirect requests (service worker: tabId -1).
chrome.webRequest.onHeadersReceived.addListener((details) => {
    if (details.tabId !== -1) return;
    const waiter = _ratRedirectWaiters.get(details.url);
    if (!waiter) return;
    const location = (details.responseHeaders || []).find(h => h.name.toLowerCase() === "location");
    const isRedirect = details.statusCode >= 300 && details.statusCode < 400;
    waiter(isRedirect && location && location.value ? new URL(location.value, details.url).href : null);
}, { urls: ["<all_urls>"] }, ["responseHeaders"]);

/** True if the URL matches one of the engine's redirect patterns. */
function ratIsRedirectUrl(url, patterns) {
    return typeof url === "string" && /^https?:\/\//i.test(url) && (patterns || []).some(p => url.includes(p));
}

/** Target taken from a query parameter (e.g. /url?q=https://...), or null. */
function ratTargetFromParams(url) {
    try {
        const params = new URL(url).searchParams;
        for (const name of RAT_REDIRECT_PARAMS) {
            const value = params.get(name);
            if (value && /^https?:\/\//i.test(value)) return value;
        }
    } catch (e) { /* not a URL */ }
    return null;
}

/** Request the redirect link without following it and return its Location, or null. */
function ratFetchRedirectLocation(url) {
    return new Promise((resolve) => {
        let done = false;
        const finish = (value) => {
            if (done) return;
            done = true;
            clearTimeout(timer);
            _ratRedirectWaiters.delete(url);
            resolve(value);
        };
        const timer = setTimeout(() => finish(null), RAT_REDIRECT_TIMEOUT_MS);
        _ratRedirectWaiters.set(url, finish);
        fetch(url, { redirect: "manual", credentials: "omit", cache: "no-store" })
            .then(() => setTimeout(() => finish(null), 300))   // give the webRequest event time to arrive
            .catch(() => finish(null));
    });
}

/** Resolve one redirect link (up to RAT_REDIRECT_MAX_HOPS hops). Returns the original URL if it cannot be resolved. */
async function ratResolveRedirect(url, patterns) {
    let current = url;
    for (let hop = 0; hop < RAT_REDIRECT_MAX_HOPS && ratIsRedirectUrl(current, patterns); hop++) {
        const next = ratTargetFromParams(current) || await ratFetchRedirectLocation(current);
        if (!next || next === current) break;
        current = next;
    }
    return ratIsRedirectUrl(current, patterns) ? url : current;
}

/**
 * Replace redirect links in a SERP result (organic, ads, videos, images, AI sources)
 * by their targets. The original link is kept in item.redirect_url.
 * Returns { total, resolved }.
 */
async function ratResolveRedirectsInResults(data, patterns) {
    if (!data || !patterns || patterns.length === 0) return { total: 0, resolved: 0 };
    const items = [
        ...(data.organic || []), ...(data.ads || []), ...(data.videos || []), ...(data.images || []),
        ...((data.ai_overview && data.ai_overview.sources) || []),
    ].filter(item => item && ratIsRedirectUrl(item.url, patterns));
    const unique = [...new Set(items.map(item => item.url))];
    const targets = new Map();
    for (let i = 0; i < unique.length; i += RAT_REDIRECT_CONCURRENCY) {
        const batch = unique.slice(i, i + RAT_REDIRECT_CONCURRENCY);
        const resolved = await Promise.all(batch.map(u => ratResolveRedirect(u, patterns)));
        batch.forEach((u, k) => targets.set(u, resolved[k]));
    }
    let resolvedCount = 0;
    for (const item of items) {
        const target = targets.get(item.url);
        if (target && target !== item.url) {
            item.redirect_url = item.url;
            item.url = target;
            resolvedCount++;
        }
    }
    return { total: items.length, resolved: resolvedCount };
}

if (typeof module !== "undefined") {
    module.exports = { ratIsRedirectUrl, ratTargetFromParams, ratResolveRedirect, ratResolveRedirectsInResults,
                       ratFetchRedirectLocation, _ratRedirectWaiters };
}
