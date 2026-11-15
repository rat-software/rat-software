"""Helpers for HTTP requests from the backend to the storage service."""
from urllib.parse import urlsplit, urlunsplit


def server_side_url(url):
    """
    Use 127.0.0.1 instead of 'localhost' in storage URLs.

    On Windows, 'localhost' is tried via IPv6 (::1) first. The storage service
    only listens on IPv4, so every upload/download waited ~2 seconds for the
    fallback (measured: 2.0 s vs. 0.01 s per request).
    """
    if not url:
        return url
    parts = urlsplit(url)
    if parts.hostname != "localhost":
        return url
    netloc = parts.netloc.replace("localhost", "127.0.0.1", 1)
    return urlunsplit(parts._replace(netloc=netloc))


_CREDENTIALS = None


def mask_credentials(text):
    """
    Hide user name and password in proxy/URL strings before they are stored or logged:
    'http://user:secret@1.2.3.4:8000' -> 'http://***:***@1.2.3.4:8000' (also without scheme).
    Error messages of requests contain the proxy URL; they used to end up in source.error_code,
    i.e. in the research data and its exports.
    """
    global _CREDENTIALS
    if text is None:
        return text
    if _CREDENTIALS is None:
        import re
        _CREDENTIALS = re.compile(r'(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)?[^\s:/@\'"]+:[^\s@/\'"]+@')
    return _CREDENTIALS.sub(lambda m: (m.group('scheme') or '') + '***:***@', str(text))
