"""Helpers for server-side HTTP requests (frontend -> storage service)."""
import os
from urllib.parse import urlsplit, urlunsplit


def server_side_url(url):
    """
    The address the server itself uses for a URL of the storage service.

    - STORAGE_INTERNAL_URL (optional, e.g. http://storage:5001 in Docker): STORAGE_BASE_URL is the public address
      the browser loads screenshots from (e.g. https://rat-software.org/storage); the server's own requests take
      the internal way instead (not out through the internet and back, and it works on a computer where the
      public address only exists in the browser).
    - Use 127.0.0.1 instead of 'localhost': on Windows, 'localhost' is tried via IPv6 (::1) first. The storage
      service only listens on IPv4, so every request waited ~2 seconds for the fallback (measured: 2.0 s vs.
      0.01 s per request).
    URLs handed to the browser are not affected and keep the configured address.
    """
    if not url:
        return url
    public = (os.environ.get('STORAGE_BASE_URL') or '').rstrip('/')
    internal = (os.environ.get('STORAGE_INTERNAL_URL') or '').rstrip('/')
    if public and internal and (url.rstrip('/') == public or url.startswith(public + '/')):
        url = internal + url[len(public):]
    parts = urlsplit(url)
    if parts.hostname != "localhost":
        return url
    netloc = parts.netloc.replace("localhost", "127.0.0.1", 1)
    return urlunsplit(parts._replace(netloc=netloc))
