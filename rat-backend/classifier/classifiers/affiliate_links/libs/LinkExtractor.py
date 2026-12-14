import base64
import binascii
from bs4 import BeautifulSoup
from functools import lru_cache
import json
import os
import re
import requests
from urllib.parse import urljoin, urlparse

# Redirects are followed step by step with GET requests:
# - GET instead of HEAD: some redirect plugins (e.g. the WordPress plugin Pretty Links) answer
#   HEAD with 404 or let WordPress redirect to a similar article, and some servers do not support
#   HEAD at all. With stream=True only the status and headers are read, not the page content.
# - Step by step instead of allow_redirects=True: if a later step times out, the steps reached so
#   far are kept (the affiliate network is often an intermediate step).
REDIRECT_STATUS = {301, 302, 303, 307, 308}
MAX_REDIRECTS = 10
REQUEST_TIMEOUT = 1  # seconds per step (connect and read)

@lru_cache(maxsize=8589934592)
def resolve_redirects(link):
    """
    Follow a link through its redirects.

    Args:
        link (str): The absolute URL of the link.

    Returns:
        tuple[str]: The URLs of the redirect chain, starting with the link and ending with the
            last URL reached, e.g. (blog.example/camperdays, awin1.com/cread.php?..., camperdays.de/?...).
            Only (link,) if the link does not redirect or the first request fails.
    """
    chain = [link]
    for _ in range(MAX_REDIRECTS):
        location = _get_redirect_location(chain[-1])
        if location is None:
            break
        # The Location header may be relative to the current URL
        next_url = urljoin(chain[-1], location)
        # Stop at app links (e.g. "itms-apps://") and redirect loops
        if urlparse(next_url).scheme not in ('http', 'https') or next_url in chain:
            break
        chain.append(next_url)
    return tuple(chain)

def _get_redirect_location(url):
    """Location header of a redirect response for url, or None (no redirect or request failed)."""
    try:
        with requests.get(url, allow_redirects=False, timeout=REQUEST_TIMEOUT, stream=True) as response:
            if response.status_code not in REDIRECT_STATUS:
                return None
            location = response.headers.get('location')
    except requests.RequestException as e:
        #print(f"Fehler beim Auflösen des Links {url}: {e}")
        return None
    if not location:
        return None
    # HTTP headers are decoded as Latin-1; non-ASCII Location headers are usually UTF-8
    # (requests does the same when it follows redirects itself)
    try:
        return location.encode('latin1').decode('utf8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return location

def match_redirect_chain(chain):
    """
    Find the affiliate network in a redirect chain.

    The network often only appears in an intermediate step: e.g. a cloaked link redirects to
    awin1.com/cread.php, which redirects to the shop without any affiliate parameter.

    Args:
        chain (tuple[str]): URLs of the redirect chain (see resolve_redirects).

    Returns:
        tuple: (url, network) of the first step that matches a network,
            or (final target, None) if no step matches.
    """
    for url in chain:
        network = get_affiliate_network(url)
        if network is not None:
            return url, network
    return chain[-1], None

# Network key for links marked rel="sponsored" that match no known affiliate network
SPONSORED_UNKNOWN = "sponsored_unknown"

# Network key for masked redirect links of GL Operations comparison portals (see get_masked_links);
# must match the key in config/affiliate_networks.json
GL_OPERATIONS = "gl_operations"

# Site-wide page areas; rel="sponsored" links of unknown networks in these areas are
# partner placements of the site (e.g. in the navigation), not affiliate links of the content
SITE_WIDE_TAGS = {'header', 'nav', 'footer'}

def extract_affiliate_links(html_content, page_url=None):
    """
    Extract affiliate links from an HTML page.

    Args:
        html_content (str): The HTML source of the page.
        page_url (str): URL of the page; used to make relative links absolute
            (e.g. "/go/amazon/..."), so they can be followed to their target.

    Returns:
        list[dict]: Affiliate links with link, network, tag and location.
    """
    soup = BeautifulSoup(html_content, 'html.parser')

    # A <base href> in the page overrides the page URL for relative links
    base_url = page_url
    base_tag = soup.find('base', href=True)
    if base_tag:
        base_url = urljoin(page_url or "", base_tag['href'])

    # Finde alle <a>-Tags
    a_tags = soup.find_all('a', href=True)
    #print("A_Tags:" + str(len(a_tags)))
    # Links of all <a> tags, plus masked links: elements without a link whose target is
    # only set by JavaScript on click (see get_masked_links)
    candidates = [(tag, tag['href'], False) for tag in a_tags]
    candidates += [(tag, href, True) for tag, href in get_masked_links(soup)]
    
    # Liste für Affiliate-Links mit Tags
    affiliate_links_with_tags = []
    # Affiliate links already found on this page (after resolution)
    seen_links = set()
    
    # Überprüfe jeden <a>-Tag
    for tag, link, masked in candidates:
        link = link.strip()
        # In-page anchors (e.g. "#top") point to the page itself
        if not link or link.startswith('#'):
            continue
        if base_url:
            link = urljoin(base_url, link)
        # Skip mailto:, javascript:, tel: and relative links without a page URL
        if urlparse(link).scheme not in ('http', 'https'):
            continue

        # Every link is matched against the known network patterns (cheap). Only links with a
        # rel attribute containing "sponsored" or "nofollow", the site's own redirect links
        # (e.g. "/out/product") and masked links to the site itself are followed to their
        # target, because the (expensive) URL resolution is not worth it for plain links
        network = get_affiliate_network(link)
        # Masked "/go/" links to the site itself are the affiliate redirects of the link masking,
        # whatever section they are in (e.g. "/erfahrungen/go/...", "/igaming/go/...")
        if network is None and masked and is_masked_redirect_link(link, page_url or base_url):
            network = GL_OPERATIONS
        if network is None and (check_rel(tag)
                                or is_redirect_path_link(link, page_url or base_url)
                                or (masked and is_same_site(link, page_url or base_url))):
            #print("resolving: "+ str(link))
            # Follow the link and check every redirect step; the matching step is stored
            link, network = match_redirect_chain(resolve_redirects(link))

        location = get_parent_tags(tag)

        # Links explicitly marked as paid, but of no known network,
        # unless they sit in a site-wide area (header, navigation, footer)
        if network is None and 'sponsored' in get_rel_values(tag) and not SITE_WIDE_TAGS.intersection(location):
            network = SPONSORED_UNKNOWN

        # Count each affiliate link only once per page (e.g. logo and text linking to the same URL)
        if network is not None and link not in seen_links:
            seen_links.add(link)
            # Speichere den Link, sein Netzwerk und den gesamten <a>-Tag als String
            affiliate_links_with_tags.append({'link': link, 'network': network, 'tag': str(tag), 'location': location})

    # Gib die gefundenen Affiliate-Links zurück
    return affiliate_links_with_tags

# Link masking: the comparison portals of GL Operations Ltd (e.g. the "Erfahrungen" sections of
# German newspaper sites like freiepresse.de and blick.de, or thegamehaus.com/igaming) render
# affiliate buttons as <span data-id="7"> without a link. A script in the page fills a lookup
# table from base64-encoded JSON:
#   document.lm = Object.assign({}, document.lm, JSON.parse(window.atob("eyI3Ijp7ImhyZWYiOi...")));
# which maps the data-id to the target ({"7": {"href": "/erfahrungen/go/easybank/creditcard"}}).
# The target is only put on a hidden link when the button is clicked, so it appears in no href.
MASKED_LINK_TABLE_REGEX = re.compile(r'document\.lm\b[^;]*?atob\(\s*["\']([A-Za-z0-9+/=_-]+)["\']\s*\)')

def get_masked_link_table(soup):
    """
    Read the link masking tables (document.lm) from the scripts of a page.

    Args:
        soup (BeautifulSoup): The parsed page.

    Returns:
        dict: Maps data-id values to link targets, e.g. {"7": "/erfahrungen/go/easybank/creditcard"}.
    """
    table = {}
    for script in soup.find_all('script'):
        text = script.string or ''
        if 'document.lm' not in text:
            continue
        for encoded in MASKED_LINK_TABLE_REGEX.findall(text):
            try:
                decoded = base64.b64decode(encoded + '=' * (-len(encoded) % 4), altchars=b'-_')
                entries = json.loads(decoded.decode('utf-8'))
            except (binascii.Error, ValueError):
                continue
            if not isinstance(entries, dict):
                continue
            for key, entry in entries.items():
                if isinstance(entry, dict) and isinstance(entry.get('href'), str) and entry['href'].strip():
                    table[str(key)] = entry['href']
    return table

def get_masked_links(soup):
    """
    Find masked links: <span data-id> elements whose target is in a link masking table.

    Args:
        soup (BeautifulSoup): The parsed page.

    Returns:
        list[tuple]: (element, link target) for every masked link, in page order.
    """
    table = get_masked_link_table(soup)
    if not table:
        return []
    return [(span, table[span['data-id']]) for span in soup.find_all('span', attrs={'data-id': True})
            if span['data-id'] in table]

def is_masked_redirect_link(link, page_url):
    """
    Check whether the target of a masked link is a redirect link of the link masking, i.e. it
    points to the same host as the page and has a "go" path segment followed by the provider
    (e.g. "/erfahrungen/go/easybank/creditcard" or "/igaming/go/bet365/sport").

    Args:
        link (str): The absolute URL of the masked link.
        page_url (str): The URL of the page.

    Returns:
        bool: True if the masked link is an affiliate redirect.
    """
    if not is_same_site(link, page_url):
        return False
    segments = [s.lower() for s in urlparse(link).path.split('/') if s]
    return 'go' in segments[:-1]

def getTextLength(html_content):
    soup = BeautifulSoup(html_content, 'html.parser')
    
    # Nur den Textinhalt extrahieren
    text_content = soup.get_text()
    # Länge des Textinhalts
    text_content_length = len(text_content)

    return text_content_length

def get_rel_values(tag):
    """
    Get the values of the rel attribute of a tag.

    rel values are separated by whitespace, but some sites separate them by commas
    (e.g. rel="nofollow, noindex"), which BeautifulSoup splits into "nofollow," and "noindex".
    Commas are therefore treated as separators as well.

    Args:
        tag (bs4.element.Tag): The tag.

    Returns:
        set[str]: The rel values in lower case, e.g. {"nofollow", "noindex"}.
    """
    rel = tag.get('rel') or []
    if isinstance(rel, str):
        rel = [rel]
    return {value.lower() for part in rel for value in part.replace(',', ' ').split()}

def check_rel(tag):
    # "noopener" is not a signal: it is a security attribute that many sites put on all
    # links opening in a new tab, including their own pages
    return bool(get_rel_values(tag) & {"sponsored", "nofollow"})

# Paths sites use for their own (cloaked) affiliate redirects, e.g. "/out/product" or
# "/recommends/product", loaded from config/redirect_paths.json.
REDIRECT_PATHS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config', 'redirect_paths.json')

def load_redirect_paths(path=REDIRECT_PATHS_FILE):
    """
    Load the redirect paths from the JSON config file.

    Args:
        path (str): Path to the JSON file.

    Returns:
        set[str]: First path segments in lower case, e.g. {"out", "recommends"}.
    """
    with open(path, 'r', encoding='utf-8') as f:
        return {p.strip('/').lower() for p in json.load(f)}

REDIRECT_PATHS = load_redirect_paths()

def _site_host(url):
    """Host of a URL in lower case and without a leading "www."."""
    host = (urlparse(url).hostname or "").lower() if url else ""
    return host[4:] if host.startswith("www.") else host

def is_same_site(link, page_url):
    """
    Check whether a link points to the same host as the page (ignoring "www.").

    Args:
        link (str): The absolute URL of the link.
        page_url (str): The URL of the page.

    Returns:
        bool: True if both URLs have the same host.
    """
    page_host = _site_host(page_url)
    return bool(page_host) and _site_host(link) == page_host

def is_redirect_path_link(link, page_url):
    """
    Check whether a link is a redirect link of the page's own site, i.e. it points to the
    same host as the page (ignoring "www.") and its first path segment is one of
    REDIRECT_PATHS (e.g. "https://example.com/out/product", but not
    "https://example.com/blog/out/..." or a redirect path on another site).

    Args:
        link (str): The absolute URL of the link.
        page_url (str): The URL of the page.

    Returns:
        bool: True if the link should be followed to find its target.
    """
    if not is_same_site(link, page_url):
        return False
    parsed = urlparse(link)
    segments = [s for s in parsed.path.split('/') if s]
    if not segments or segments[0].lower() not in REDIRECT_PATHS:
        return False
    # A redirect link names its target after the redirect path ("/out/product" or
    # "/out?url=..."); the bare path ("/out/") is not a redirect link
    return len(segments) >= 2 or bool(parsed.query)

def get_parent_tags(tag):
    parents = []
    parent = tag.find_parent()
    while parent is not None:
        parents.append(parent.name)
        parent = parent.find_parent()
    return parents

# Affiliate networks with their detection pattern and example links, loaded from
# config/affiliate_networks.json. Patterns are matched with re.search() against the
# (resolved) link, in list order.
AFFILIATE_NETWORKS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config', 'affiliate_networks.json')

def load_affiliate_networks(path=AFFILIATE_NETWORKS_FILE):
    """
    Load the affiliate networks from the JSON config file and compile their patterns.

    Args:
        path (str): Path to the JSON file.

    Returns:
        list[dict]: Networks with key, name, pattern, examples and compiled regex.
    """
    with open(path, 'r', encoding='utf-8') as f:
        networks = json.load(f)
    for network in networks:
        network["regex"] = re.compile(network["pattern"])
    return networks

AFFILIATE_NETWORKS = load_affiliate_networks()

def get_affiliate_network(link):
    """
    Determine the affiliate network of a link.

    Args:
        link (str): The URL to check.

    Returns:
        str | None: The key of the first matching network (e.g. "amazon"), or None.
    """
    if not link:
        return None
    for network in AFFILIATE_NETWORKS:
        if network["regex"].search(link):
            return network["key"]
    return None

def is_affiliate_link_regexp(link):
    """
    Check whether a link is an affiliate link using the AFFILIATE_NETWORKS patterns.

    Args:
        link (str): The URL to check.

    Returns:
        bool: True if the link matches a known affiliate network pattern.
    """
    return get_affiliate_network(link) is not None

# Price comparison sites (e.g. idealo, billiger.de), loaded from config/price_comparison_sites.json.
# A page is a price comparison site if its host is one of the listed domains or a subdomain of one.
PRICE_COMPARISON_SITES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config', 'price_comparison_sites.json')

def load_price_comparison_sites(path=PRICE_COMPARISON_SITES_FILE):
    """
    Load the price comparison sites from the JSON config file.

    Args:
        path (str): Path to the JSON file.

    Returns:
        list[dict]: Sites with key, name and domains (lower case).
    """
    with open(path, 'r', encoding='utf-8') as f:
        sites = json.load(f)
    for site in sites:
        site["domains"] = [d.lower().strip('.') for d in site["domains"]]
    return sites

PRICE_COMPARISON_SITES = load_price_comparison_sites()

def get_price_comparison_site(url):
    """
    Determine whether a URL belongs to a known price comparison site.

    Args:
        url (str): The page URL.

    Returns:
        str | None: The key of the matching site (e.g. "idealo"), or None.
    """
    if not url:
        return None
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return None
    for site in PRICE_COMPARISON_SITES:
        for domain in site["domains"]:
            if host == domain or host.endswith("." + domain):
                return site["key"]
    return None
