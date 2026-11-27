"""
Search-engine redirect links -> the real target address, before a page is saved.

Results uploaded from older extension versions can still hold Google's redirect links
("https://www.google.de/goto?url=CAES..."): the target is not in the link. Loaded in the browser they often
end on a Google page (consent, "Redirect notice") instead of the result. Google answers such a link with a
plain HTTP 302 whose Location header is the target, so one request without following the redirect gives the
address (the target site itself is not contacted). The extension does the same since 2.4
(rat-extension/lib/redirects.js). Links that carry the target as a parameter ("/url?q=https://...") are
decoded without any request.
"""
import re
from urllib.parse import parse_qs, urljoin, urlparse

import requests

# Google hosts (google.com, google.de, google.co.uk, ...) and the paths of their redirect links
_GOOGLE_HOST = re.compile(r'(^|\.)google\.[a-z]{2,3}(\.[a-z]{2})?$', re.I)
_REDIRECT_PATHS = ('/goto', '/url')
_TARGET_PARAMS = ('url', 'q', 'u', 'adurl', 'dest')
_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                  'Chrome/131.0.0.0 Safari/537.36',
    'Accept-Language': 'en;q=0.8',
}
MAX_HOPS = 3


def is_redirect_link(url):
    """True for a Google redirect link (/goto?url=..., /url?q=...)."""
    try:
        parts = urlparse(str(url))
    except ValueError:
        return False
    return (parts.scheme in ('http', 'https') and bool(_GOOGLE_HOST.search(parts.hostname or ''))
            and parts.path in _REDIRECT_PATHS and bool(parts.query))


def target_from_params(url):
    """The target if the link carries it as a parameter (/url?q=https://...), else None."""
    params = parse_qs(urlparse(url).query)
    for name in _TARGET_PARAMS:
        for value in params.get(name, []):
            if re.match(r'https?://', value, re.I):
                return value
    return None


def resolve(url, proxies=None, timeout=8, session=None):
    """
    The target of a redirect link, or the URL itself if it is none or cannot be resolved (then the
    browser tries the link as before).
    """
    if not is_redirect_link(url):
        return url
    http = session or requests
    current = url
    for _ in range(MAX_HOPS):
        if not is_redirect_link(current):
            break
        nxt = target_from_params(current)
        if not nxt:
            try:
                response = http.get(current, allow_redirects=False, timeout=timeout, headers=_HEADERS,
                                    proxies=proxies)
            except requests.RequestException:
                return url
            location = response.headers.get('Location') if 300 <= response.status_code < 400 else None
            if not location:
                return url
            nxt = urljoin(current, location)
        if nxt == current:
            break
        current = nxt
    return url if is_redirect_link(current) else current
