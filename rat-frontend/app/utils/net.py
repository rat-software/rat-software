"""Helpers for server-side HTTP requests (frontend -> storage service)."""
from urllib.parse import urlsplit, urlunsplit


def server_side_url(url):
    """
    Use 127.0.0.1 instead of 'localhost' for requests made by the server itself.

    On Windows, 'localhost' is tried via IPv6 (::1) first. The storage service
    only listens on IPv4, so every request waited ~2 seconds for the fallback
    (measured: 2.0 s vs. 0.01 s per request). URLs handed to the browser are
    not affected and keep the configured host name.
    """
    if not url:
        return url
    parts = urlsplit(url)
    if parts.hostname != "localhost":
        return url
    netloc = parts.netloc.replace("localhost", "127.0.0.1", 1)
    return urlunsplit(parts._replace(netloc=netloc))
