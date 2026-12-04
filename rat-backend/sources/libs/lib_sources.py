# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("sources")
from rat_net import server_side_url, mask_credentials  # 127.0.0.1 instead of localhost (Windows IPv6 delay)

from datetime import datetime
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import TimeoutException, WebDriverException, SessionNotCreatedException
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from seleniumbase import Driver
import re
import uuid
import time
import os
import signal
from functools import wraps
import threading
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from urllib.parse import urlsplit, urlparse
import socket
import requests
import base64
from bs4 import BeautifulSoup
import inspect
import http.client
from urllib.parse import urlparse
import urllib.request
import urllib.error
import platform
import psutil
import zipfile


class NonBlockingExecutor(ThreadPoolExecutor):
    """
    ThreadPoolExecutor whose ``with`` block does not wait for a worker that is still running.
    With the standard executor, ``future.result(timeout=...)`` raised in time, but leaving the
    ``with`` block then joined the hanging thread, so the timeout had no effect.
    """

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.shutdown(wait=False, cancel_futures=True)
        return False


BROWSER_PROCESS_NAMES = ('chrome', 'chromium', 'chromedriver', 'uc_driver', 'driver')


def kill_own_browser_processes():
    """
    Kill the browser and driver processes started by THIS process (its descendants) and nothing
    else. The previous cleanup ran "pkill -9 -f chrome" and killed every Chrome on the server,
    including the browsers of parallel scrapers and of the classifier.
    Returns the number of processes killed.
    """
    try:
        children = psutil.Process().children(recursive=True)
    except psutil.Error:
        return 0
    victims = []
    for child in children:
        try:
            if any(n in child.name().lower() for n in BROWSER_PROCESS_NAMES):
                victims.append(child)
        except psutil.Error:
            continue
    for proc in victims:
        try:
            rat_log.warning(f"Killing own browser process {proc.pid} ({proc.name()})")
            proc.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(victims, timeout=5)
    return len(victims)
import io
import requests
from PIL import Image
import json

# Define the path for configurations and extensions
currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
parentdir = os.path.dirname(currentdir)
parentdir = os.path.dirname(parentdir)

rules_path = os.path.abspath(os.path.join(parentdir, "config", "rules.json"))

try:
    with open(rules_path, 'r', encoding='utf-8') as f:
        cookie_rules = json.load(f)
        rat_log.debug(f"{len(cookie_rules)} cookie rules loaded from '{rules_path}'")
except Exception as e:
    rat_log.warning(f"rules.json could not be loaded from '{rules_path}' Use the global heuristics. Error: {e}")
    cookie_rules = []

from libs.lib_helper import Helper
from libs.lib_capture_checks import (COOKIE_BANNER_PATTERNS, COOKIE_BANNER_SELECTORS, INNER_SCROLL_SCRIPT,
                                     is_blank_screenshot)


# --- Lost browser window: detection and diagnostics ---------------------------
# Occasionally Chrome (SeleniumBase UC mode) loses its window during a scrape
# ("no such window: target window already closed / web view not found").
# save_code() then retries once with a fresh browser, and the diagnostics below
# are logged to narrow down the cause.
LOST_WINDOW_MARKERS = ("no such window", "web view not found", "target window already closed",
                       "invalid session id", "chrome not reachable", "not connected to devtools")


# --- Pages that are not the website but an anti-bot challenge or block page ---------------
# Such a page must not be archived as if it were the website: it is recorded as "blocked".
# RAT never tries to solve challenges or CAPTCHAs.
STRONG_BLOCK_MARKERS = {
    'cloudflare': ('cf_chl_opt', '/cdn-cgi/challenge-platform/', 'cf-browser-verification',
                   'attention required! | cloudflare', 'cf-error-details'),
    'datadome': ('captcha-delivery.com', 'geo.captcha-delivery'),
    'perimeterx': ('px-captcha', '_pxhd', 'perimeterx'),
    'imperva': ('_incapsula_resource', 'incapsula incident id'),
    'sucuri': ('sucuri website firewall', 'access denied - sucuri'),
    'ddos-guard': ('ddos-guard',),
    'akamai': ('errors.edgesuite.net',),
}
WEAK_BLOCK_MARKERS = ('just a moment...', 'verify you are human', 'checking your browser',
                      'are you a robot', 'unusual traffic', 'access denied', 'enable javascript and cookies',
                      'please complete the security check', 'bot verification', 'captcha')


def detect_block_page(html, status_code=None):
    """
    Name of the protection (e.g. 'cloudflare') if ``html`` is an anti-bot challenge or block page
    instead of the website, else None. Strong markers count on pages with little text (a normal
    page may embed such a script); generic phrases only on nearly empty pages.
    """
    if not html or not isinstance(html, str):
        return None
    lower = html.lower()
    try:
        text = BeautifulSoup(html, 'html.parser').get_text(' ', strip=True)
    except Exception:
        text = re.sub(r'<[^>]+>', ' ', html)
    text_len = len(text)
    for name, markers in STRONG_BLOCK_MARKERS.items():
        if text_len < 3000 and any(m in lower for m in markers):
            return name
    if text_len < 800 and any(m in lower for m in WEAK_BLOCK_MARKERS):
        return 'challenge page'
    if status_code in (403, 429, 503) and text_len < 300:
        return f'http {status_code}'
    return None


HTTP_FALLBACK_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                  'Chrome/124.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'de-DE,de;q=0.9,en;q=0.8',
    'Sec-CH-Prefers-Color-Scheme': 'light',        # the light design, as in the browser captures
}


# Phone the backend emulates for the results of phone searches (result.device 'mobile'):
# CSS size and pixel ratio of a common Android phone (Pixel 7 class). Pages see a phone: narrow
# viewport, touch, a mobile user agent and the client hints (Sec-CH-UA-Mobile: ?1) Google and Bing look at.
MOBILE_DEVICE = {'width': 412, 'height': 915, 'scale': 2, 'model': 'Pixel 7', 'android': '14'}


def mobile_user_agent(chrome_version='131.0.0.0'):
    major = str(chrome_version or '131').split('.')[0]
    return (f"Mozilla/5.0 (Linux; Android {MOBILE_DEVICE['android']}; {MOBILE_DEVICE['model']}) "
            f"AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Mobile Safari/537.36")


def capture_device(device):
    """The device to emulate for one capture: 'mobile' or 'desktop' (anything else)."""
    return 'mobile' if device == 'mobile' else 'desktop'


def emulate_device(driver, device):
    """
    Make the browser look like a phone (device 'mobile') before the page is loaded: screen size, touch,
    user agent and client hints, all with the version of the real browser. The settings stay for all pages
    this driver loads. The device is noted on the driver (rat_device) for the screenshot.
    """
    driver.rat_device = capture_device(device)
    # Always the light design: a server or browser in dark mode made websites send their dark version
    # (prefers-color-scheme, also sent as the client hint Sec-CH-Prefers-Color-Scheme). Saved pages
    # must not depend on the system the backend runs on.
    try:
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [{'name': 'prefers-color-scheme', 'value': 'light'}]})
    except Exception:
        pass                                    # an older driver: the page keeps the browser's setting
    if driver.rat_device != 'mobile':
        return
    version = (getattr(driver, 'capabilities', None) or {}).get('browserVersion') or '131.0.0.0'
    major = version.split('.')[0]
    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        'width': MOBILE_DEVICE['width'], 'height': MOBILE_DEVICE['height'],
        'deviceScaleFactor': MOBILE_DEVICE['scale'], 'mobile': True})
    driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 5})
    driver.execute_cdp_cmd('Network.setUserAgentOverride', {
        'userAgent': mobile_user_agent(version), 'platform': 'Android',
        'userAgentMetadata': {
            'brands': [{'brand': 'Chromium', 'version': major}, {'brand': 'Google Chrome', 'version': major},
                       {'brand': 'Not=A?Brand', 'version': '24'}],
            'fullVersion': version, 'platform': 'Android', 'platformVersion': MOBILE_DEVICE['android'] + '.0.0',
            'architecture': '', 'model': MOBILE_DEVICE['model'], 'mobile': True}})


def http_headers(device='desktop'):
    """Headers of the simple HTTP request, as a phone for mobile captures."""
    if capture_device(device) != 'mobile':
        return HTTP_FALLBACK_HEADERS
    return dict(HTTP_FALLBACK_HEADERS, **{'User-Agent': mobile_user_agent(), 'Sec-CH-UA-Mobile': '?1',
                                          'Sec-CH-UA-Platform': '"Android"'})


def is_lost_window_error(text):
    text = str(text or "").lower()
    return any(marker in text for marker in LOST_WINDOW_MARKERS)


def screenshot_error_text(error, limit=160):
    """Short text of a screenshot error for error_codes: its first line, without the words that make the scraper
    treat the page as timed out and try it again ("timeout", "timed out"); markers of a lost window stay."""
    text = f"{type(error).__name__}: {str(error).strip().splitlines()[0] if str(error).strip() else ''}"
    text = re.sub(r'(?i)timed\s*out', 'too slow', text)
    text = re.sub(r'(?i)time\s*out', 'slow', text)
    return text[:limit]


def _scrape_failed(result):
    """
    True if a save_code result holds no usable content. The worker returns the
    *lengths* of code/bin_data (or the string "error"), so a tiny or missing
    length means nothing was captured.
    """
    size = result.get("bin_data")
    return not isinstance(size, int) or size < 1000


def driver_diagnostics(driver):
    """Short state of the browser for the log: open windows, own processes, Chrome processes on the host."""
    parts = []
    try:
        parts.append(f"windows={len(driver.window_handles)}")
    except Exception as e:
        parts.append(f"windows=unavailable ({type(e).__name__})")
    try:
        service_pid = driver.service.process.pid
        children = psutil.Process(service_pid).children(recursive=True)
        parts.append(f"chromedriver_pid={service_pid}, browser_processes={len(children)}")
    except Exception:
        parts.append("chromedriver_pid=unknown")
    try:
        chrome = [p for p in psutil.process_iter(["name"]) if "chrome" in (p.info["name"] or "").lower()]
        parts.append(f"chrome_processes_on_host={len(chrome)}")
    except Exception:
        pass
    try:
        parts.append(f"scrapers_running={sum(1 for p in psutil.process_iter(['cmdline']) if 'sources_scraper.py' in ' '.join(p.info['cmdline'] or []))}")
    except Exception:
        pass
    return ", ".join(parts)


def cdp_log_failure(what, error, driver):
    """
    A failed CDP call. A lost browser window is only a warning: save_code loads the page once more with a fresh
    browser and logs whether that worked. Anything else is an error.
    """
    if is_lost_window_error(error):
        rat_log.warning(f"{what}: {error} [{driver_diagnostics(driver)}]; the page is loaded once more")
    else:
        rat_log.error(f"{what}: {error}")


# Initialize the Helper instance
helper = Helper()

try:
    # Load configuration from file
    sources_cnf = helper.file_to_dict(os.path.join(parentdir, 'config/config_sources.ini'))

    # Determine whether to run in headless mode
    headless = sources_cnf.get('headless', True)

    # Add a timeout configuration with default of 300 seconds
    GLOBAL_TIMEOUT = sources_cnf.get('global_timeout', 300)

    API_KEY = sources_cnf.get('api-key', '')
    # Safely construct STORAGE_URL
    base_storage_url = server_side_url(sources_cnf.get('storage-url'))
    if base_storage_url:
        STORAGE_URL = base_storage_url.rstrip('/') + "/upload"
    else:
        STORAGE_URL = None

    LOCAL_STORAGE_PATH = sources_cnf.get('local-storage-path', None)

except Exception as e:
    rat_log.warning(f"Notice: config_sources.ini missing or incomplete (if you want to use RAT in production you need to setup a rat-storage-server). Running in standalone mode. ({e})")
    # Set safe defaults for testing
    headless = True
    GLOBAL_TIMEOUT = 300
    API_KEY = ""
    STORAGE_URL = None
    LOCAL_STORAGE_PATH = None
    sources_cnf = {}
del helper

class Sources:
    """
    A class to handle web scraping tasks, including saving webpage content,
    taking screenshots, and handling PDF files.
    """

    def __init__(self):
        """
        Initializes the Sources instance.
        """
        # Ensure the screenshot folder exists
        try:
            self.screenshot_folder = os.path.join(parentdir, "tmp")
            os.makedirs(self.screenshot_folder, exist_ok=True)
            rat_log.debug(f"Screenshot folder created/verified: {self.screenshot_folder}")
        except Exception as e:
            # Fallback to current directory if parentdir/tmp fails
            self.screenshot_folder = os.path.join(os.getcwd(), "tmp")
            os.makedirs(self.screenshot_folder, exist_ok=True)
            rat_log.warning(f"Using alternative screenshot folder: {self.screenshot_folder}")

    def delete_from_storage(self, filename):
        """
        Deletes a file this scraper uploaded but does not use (e.g. the capture of an attempt that is repeated).
        Only for files in the storage service; best effort, clean_orphans.py of the storage removes leftovers.
        """
        name = str(filename or "")
        if not (STORAGE_URL and "http" in STORAGE_URL and name.endswith(".zip")) or "/" in name or "\\" in name:
            return False
        delete_url = STORAGE_URL[:-len("/upload")] + "/delete" if STORAGE_URL.endswith("/upload") else None
        if not delete_url:
            return False
        try:
            r = requests.post(delete_url, headers={"X-API-Key": API_KEY}, json={"filenames": [name]}, timeout=15)
            if r.status_code == 200:
                rat_log.info(f"Deleted unused file {name} from the storage")
                return True
            rat_log.warning(f"Could not delete unused file {name} from the storage: {r.status_code}")
        except Exception as e:
            rat_log.warning(f"Could not delete unused file {name} from the storage: {e}")
        return False

    def upload_to_storage(self, html_content, bin_data, content_type):
        zip_filename = f"{uuid.uuid4()}.zip"
        
        # 1. Create a ZIP file on the device
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
            if html_content and isinstance(html_content, str) and html_content != "error":
                zf.writestr('source.html', html_content.encode('utf-8', 'ignore'))
            
            if bin_data and bin_data != "error":
                # CORRECTION FOR PDF DETECTION
                c_type = str(content_type).lower() if content_type else ""
                filename = 'source.pdf' if "pdf" in c_type else 'screenshot.jpg'
                zf.writestr(filename, bin_data)
        
        zip_buffer.seek(0)
        
        # 2. API or LOCAL
        
        # CASE A: We have configured an API URL -> Attempt upload
        if STORAGE_URL and "http" in STORAGE_URL:
            try:
                headers = {"X-API-Key": API_KEY}
                files = {"file": (zip_filename, zip_buffer, "application/zip")}
                
                rat_log.info(f"Trying to upload to API: {STORAGE_URL}")
                response = requests.post(STORAGE_URL, headers=headers, files=files, timeout=30)
                
                if response.status_code == 200:
                    remote_filename = response.json().get("filename")
                    rat_log.info(f"API upload successful: {remote_filename}")
                    return remote_filename
                else:
                    rat_log.error(f"API upload failed: {response.status_code} - {response.text}")
            except Exception as e:
                rat_log.error(f"API Error: {e}")
        
        # CASE B: No API or upload failed -> Save locally
        try:
            local_storage_path = LOCAL_STORAGE_PATH
            
            # Try main path, fallback to project tmp folder if permission denied
            try:
                os.makedirs(local_storage_path, exist_ok=True)
            except PermissionError:
                local_storage_path = os.path.join(parentdir, "tmp", "local_storage")
                os.makedirs(local_storage_path, exist_ok=True)
                rat_log.warning(f"Notice: No access to /var/www/. Saving fallback to {local_storage_path}")
            
            local_filepath = os.path.join(local_storage_path, zip_filename)
            
            zip_buffer.seek(0)
            
            with open(local_filepath, "wb") as f:
                f.write(zip_buffer.read())
            
            rat_log.info(f"Saved locally: {local_filepath}")
            return zip_filename
            
        except Exception as e:
            rat_log.error(f"Critical error during local saving: {e}")
            return None

        

    def _cleanup_driver(self, driver):
        if driver:
            try:
                # Force disconnect from DevTools before closing
                try:
                    if hasattr(driver, 'execute_cdp_cmd'):
                        driver.execute_cdp_cmd('Network.disable', {})
                        driver.execute_cdp_cmd('Page.disable', {})
                except:
                    pass
                
                # Try to terminate all sessions
                try:
                    driver.execute_script('window.onbeforeunload = null;')
                except:
                    pass
                    
                driver.close()
            except:
                pass
            try:
                driver.quit()
            except:
                pass

    def get_result_meta(self, url):
        """
        Retrieves metadata for a URL with maximum data recovery.
        Always attempts to parse the main URL, even if the IP lookup fails.
        """
        # 1. Define default fallback values
        ip = "-1"
        main = url  # If everything goes wrong, the original URL remains
        hostname = None

        # 2. Attempt to extract the main URL
        try:
            parsed_url = urlparse(url)
            
            if parsed_url.scheme and parsed_url.netloc:
                hostname = parsed_url.netloc
                main = f"{parsed_url.scheme}://{hostname}/"
            else:
                rat_log.warning(f"Parsing Warning: Invalid URL structure for '{url}'. 'main' remains original URL.")
        except Exception as e:
            rat_log.error(f"Parsing Error for '{url}': {e}. 'main' remains original URL.")
            # Here not to abort, we still have the fallback value for 'main'

        # 3. Attempt to get the IP address, if a hostname was found
        if hostname:
            try:
                ip = socket.gethostbyname(hostname)
            except Exception as e:
                # The IP lookup failed, but 'main' could still be correct
                rat_log.error(f"DNS Error for host '{hostname}': {e}. IP will be set to '-1'.")
                ip = "-1"

        return {"ip": ip, "main": main}
    
    def get_url_header_with_cdp(self, url, driver):
        """
        Uses the Chrome DevTools Protocol (CDP) to retrieve the status code and content type
        using the existing undetected-chromedriver.

        Args:
            url (str): The URL for which the headers should be retrieved.
            driver: The existing Selenium WebDriver.

        Returns:
            dict: A dictionary containing ‘content_type’ and ‘status_code’.
        """

        rat_log.info("Try to use CDP")
        # Standard defaults
        content_type = "error"
        status_code = -1

        try:
            try:
                meta = self.get_result_meta(url)
                main = meta["main"]
            except Exception:
                main = url

            try:
                driver.execute_cdp_cmd("Network.enable", {})
                
                driver.execute_cdp_cmd('Network.setBlockedURLs', {
                    "urls": [
                        "*cdn.cookielaw.org*",      # OneTrust
                        "*consent.cookiebot.com*",  # Cookiebot
                        "*trustarc.com*",           # TrustArc
                        "*quantcast.com*",          # Quantcast
                        "*usercentrics.eu*",        # Usercentrics
                        "*app.usercentrics.eu*",    # Usercentrics App
                        "*cmp.inmobi.com*",         # InMobi CMP
                        "*sourcepoint.com*",        # Sourcepoint
                        "*cdn.privacy-mgmt.com*",   # Privacy Manager
                        "*cookie-script.com*"       # Cookie-Script
                    ]
                })
                rat_log.info("CDP: Cookie consent provider successfully blocked.")
            except Exception as e:
                cdp_log_failure("CDP Network enable/block failed", e, driver)

            driver.execute_script("""
                window._networkResponses = [];
                
                // Monitoring network responses via CDP
                window._responseListener = function(params) {
                    window._networkResponses.push({
                        url: params.response.url,
                        status: params.response.status,
                        contentType: params.response.headers['content-type']
                    });
                };
            """)

            # Add an event handler via CDP
            try:
                # Event listener for Network.responseReceived
                driver.execute_cdp_cmd("Network.responseReceived", {
                    "add": True,
                    "callback": "window._responseListener"
                })
            except Exception as e:
                pass

            time.sleep(1)

            # View replies
            responses = driver.execute_script("""
                return window._networkResponses || [];
            """)

            # Find the relevant answer
            if responses:
                for response in responses:
                    if url == response.get('url') or main in response.get('url'):
                        status_code = response.get('status', -1)
                        content_type = response.get('contentType', '')
                        if status_code == 200:
                            break

            # If we still don't have a status, try checking the performance logs
            if status_code == -1:
                perf_entries = driver.execute_script("""
                    return window.performance.getEntries().map(e => {
                        return {
                            url: e.name,
                            responseStatus: e.responseStatus,
                            initiatorType: e.initiatorType
                        };
                    });
                """)
                
                for entry in perf_entries:
                    if url == entry.get('url') or main in entry.get('url'):
                        status_code = entry.get('responseStatus', -1)
                        if status_code > 0:
                            break
                    
            # If no status was found but the page loaded, return a 200
            if status_code == -1 and driver.page_source and len(driver.page_source) > 100:
                status_code = 200

            # Guess the content type if not found
            if not content_type or content_type == '':
                # Based on document type
                is_html = driver.execute_script(
                    "return document && document.doctype && document.doctype.name === 'html';"
                )
                if is_html:
                    content_type = "text/html"
                # Based on URL extension
                elif url.lower().endswith('.pdf'):
                    content_type = "application/pdf"
                elif url.lower().endswith(('.jpg', '.jpeg', '.png', '.gif')):
                    content_type = f"image/{url.split('.')[-1].lower()}"
                elif url.lower().endswith(('.mp4', '.avi', '.mov')):
                    content_type = "video/mp4"
                else:
                    # Accept HTML by default
                    content_type = "text/html"

        except Exception as e:
            cdp_log_failure("CDP header detection failed", e, driver)
            # Fallback to the original get_url_header method
            pass

        rat_log.info("%s", status_code)
        
        if status_code == -1 or status_code == 0:
            rat_log.info("Trying normal get_url_header")
            return self.get_url_header(url, driver)

        # Normalize the Content-Type
        if content_type and ("binary" in content_type or "json" in content_type or "plain" in content_type):
            content_type = "html"
        elif not content_type:
            content_type = "error"

        # Identify a PDF by its URL
        if '.pdf' in url.lower() or '?pdf' in url.lower():
            content_type = "pdf"

        # Normalize status code
        if status_code == 302:
            status_code = 200
        if 200 < status_code < 300:
            status_code = 200

        return {"content_type": content_type, "status_code": status_code}
    

    def get_url_header(self, url, driver):
        """
        Retrieves the HTTP headers and status code for a given URL with proper timeouts.
        Tries multiple methods in sequence until successful.

        Args:
            url (str): The URL to retrieve headers for.
            driver (webdriver): The Selenium WebDriver instance.

        Returns:
            dict: A dictionary containing 'content_type' and 'status_code'.
        """
        # Default values
        content_type = "error"
        status_code = -1
        
        # Global timeout for the entire function
        start_time = time.time()
        max_total_time = 30  # Max 30 seconds for the whole function
        
        # Method 1: Try with http.client (with strict timeout)
        rat_log.info("Trying http.client")
        try:
            # Set socket timeout
            import socket
            original_timeout = socket.getdefaulttimeout()
            socket.setdefaulttimeout(30)  # 30 seconds timeout
            
            try:
                parsed_url = urlparse(url)
                connection_type = http.client.HTTPSConnection if parsed_url.scheme == 'https' else http.client.HTTPConnection
                hostname = parsed_url.netloc
                
                path = parsed_url.path if parsed_url.path else '/'
                if parsed_url.query:
                    path += '?' + parsed_url.query
                
                # Use timeout for connection
                conn = connection_type(hostname, timeout=30)
                
                # Run request in a thread with timeout
                def make_request():
                    nonlocal status_code, content_type
                    conn.request("GET", path)
                    response = conn.getresponse()
                    status_code = response.status
                    content_type = response.getheader('Content-Type', '')
                    conn.close()
                
                # Thread with timeout for the request
                request_thread = threading.Thread(target=make_request)
                request_thread.daemon = True
                request_thread.start()
                request_thread.join(30)  # Wait max 10 seconds
                
                # If thread is still alive after timeout, it's hanging
                if request_thread.is_alive():
                    rat_log.warning("http.client request timed out")
                    try:
                        conn.close()
                    except:
                        pass
                    raise TimeoutError("Connection request timed out")
            finally:
                # Restore original socket timeout
                socket.setdefaulttimeout(original_timeout)
        except Exception as e:
            rat_log.error(f"Connection error: {e}")
            rat_log.warning("Trying urllib")
        
        # Check if we're running out of time
        if time.time() - start_time > max_total_time:
            rat_log.warning(f"Header retrieval timeout reached after {time.time() - start_time:.2f}s")
            return {"content_type": content_type, "status_code": status_code}

        # Method 2: Try with urllib if Method 1 didn't return a valid status
        if status_code not in [200, 302]:
            try:
                # Use timeout for urllib
                connection = urllib.request.urlopen(url, timeout=10)
                status_code = connection.getcode()
                content_type = connection.info().get('Content-Type', '')
            except urllib.error.HTTPError as e:
                status_code = e.code
                content_type = e.headers.get('Content-Type', '')
            except Exception as e:
                rat_log.error(f"Connection error: {e}")
                rat_log.warning("Trying requests")

        # Check if we're running out of time
        if time.time() - start_time > max_total_time:
            rat_log.warning(f"Header retrieval timeout reached after {time.time() - start_time:.2f}s")
            return {"content_type": content_type, "status_code": status_code}

        # Method 3: Try with requests if previous methods failed
        if status_code not in [200, 302]:
            try:
                # Extract main domain for filtering
                try:
                    meta = self.get_result_meta(url)
                    main = meta["main"]
                except Exception:
                    main = ""

                # Use requests (GET) with strict timeout
                try:
                    response = requests.get(url, verify=False, timeout=10, headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/111.0.0.0 Safari/537.36"
                    })
                    status_code = response.status_code
                
                    # Try to get Content-Type with HEAD request
                    try:
                        headers = requests.head(url, timeout=3).headers
                        content_type = headers.get('Content-Type', "")
                    except Exception:
                        # If HEAD request fails, guess Content-Type from HTML tags
                        if any(tag in response.text.lower() for tag in ["!doctype html", "/html>"]):
                            content_type = "html"
                            
                except Exception:
                    # Guess mime-type from file extension
                    import mimetypes
                    mt = mimetypes.guess_type(url)
                    if mt and mt[0]:
                        content_type = mt[0]
                    rat_log.warning("Try method existing driver")

                # Check if we're running out of time before trying driver method
                if time.time() - start_time > max_total_time:
                    rat_log.warning(f"Header retrieval timeout reached after {time.time() - start_time:.2f}s")
                    return {"content_type": content_type, "status_code": status_code}

                # Method 4: Try to use the existing driver if it's available and previous methods failed
                if status_code not in [200, 302] and driver:
                    try:
                        # Enable CDP network listening on the existing driver
                        try:
                            driver.execute_cdp_cmd("Network.enable", {})
                        except Exception:
                            # CDP might already be enabled, continue
                            pass
                        
                        # Try to directly extract content-type from page with timeout
                        try:
                            # Use js_executor with timeout
                            def get_js_results():
                                nonlocal status_code, content_type
                                
                                # Check if we can get the status directly
                                js_status = driver.execute_script(
                                    "return window.performance.getEntries().filter(e => e.name === arguments[0])[0].responseStatus || 200;", 
                                    url
                                )
                                if js_status:
                                    status_code = js_status
                                    
                                # Determine content type by checking document structure
                                is_html = driver.execute_script(
                                    "return document && document.doctype && document.doctype.name === 'html';"
                                )
                                if is_html:
                                    content_type = "text/html"
                                    status_code = 200  # If we have HTML content, we can assume 200
                                    
                            # Run in a thread with timeout
                            js_thread = threading.Thread(target=get_js_results)
                            js_thread.daemon = True
                            js_thread.start()
                            js_thread.join(5)  # Wait max 5 seconds
                            
                            if js_thread.is_alive():
                                rat_log.warning("JavaScript execution timed out")
                                raise TimeoutError("JavaScript timeout")
                                
                        except Exception:
                            # Script execution failed, try other methods
                            pass
                            
                        # If content type still not determined, make educated guess based on URL
                        if content_type == "error":
                            if url.lower().endswith('.pdf') or '?pdf' in url.lower():
                                content_type = "application/pdf"
                            elif url.lower().endswith(('.jpg', '.jpeg', '.png', '.gif')):
                                content_type = f"image/{url.split('.')[-1].lower()}"
                            elif url.lower().endswith(('.mp4', '.avi', '.mov')):
                                content_type = "video/mp4"
                            else:
                                # Default to HTML if we can't determine
                                content_type = "text/html"
                                
                        # If we have page content but no status code, assume 200
                        if status_code == -1 and driver.page_source and len(driver.page_source) > 100:
                            status_code = 200
                        
                    except Exception as e:
                        rat_log.error(f"Driver-based content type detection failed: {e}")
            except Exception as e:
                rat_log.error(f"Request methods failed: {e}")

        # Normalize content type and adapt for specific cases
        if content_type and ("binary" in content_type or "json" in content_type or "plain" in content_type):
            content_type = "html"
        elif not content_type:
            content_type = "error"

        # Detect PDF based on URL
        if '.pdf' in url.lower() or '?pdf' in url.lower():
            content_type = "pdf"

        # Normalize status code
        if status_code == 302:
            status_code = 200
        if 200 < status_code < 300:
            status_code = 200

        rat_log.info(f"Header retrieval completed in {time.time() - start_time:.2f}s with status {status_code}")
        return {"content_type": content_type, "status_code": status_code}
        

    def get_pdf(self, url, timeout=30):
        """
        Downloads a PDF file from a URL and encodes it in Base64.
        Improved implementation with better error handling and streaming support.

        Args:
            url (str): The URL of the PDF file.
            timeout (int): Timeout in seconds for the request.

        Returns:
            bytes: The Base64 encoded PDF file content.
            None: If download fails.
        """
        pdf_file = os.path.join(self.screenshot_folder, f"{uuid.uuid1()}.pdf")
        
        try:
            # Set headers to mimic a browser
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                'Accept': 'application/pdf,application/x-pdf,application/octet-stream,text/html,*/*',
                'DNT': '1',
                'Connection': 'keep-alive',
                'Upgrade-Insecure-Requests': '1',
                'Cache-Control': 'max-age=0'
            }
            
            # Use streaming to handle large files better
            with requests.get(url, allow_redirects=True, stream=True, timeout=timeout, headers=headers, verify=False) as response:
                if response.status_code != 200:
                    rat_log.error(f"PDF download failed with status code: {response.status_code}")
                    return None
                    
                # Check content type headers for PDF or octet-stream
                content_type = response.headers.get('Content-Type', '').lower()
                is_likely_pdf = any(pdf_indicator in content_type for pdf_indicator in ['pdf', 'octet-stream', 'application/'])
                
                if not is_likely_pdf:
                    # If content-type doesn't indicate PDF, check first few bytes
                    # PDF files typically start with %PDF
                    first_bytes = next(response.iter_content(256), b'')
                    if not first_bytes.startswith(b'%PDF'):
                        rat_log.info(f"Downloaded content does not appear to be a PDF. Content-Type: {content_type}")
                        # Only return None if we're confident this isn't a PDF
                        if 'html' in content_type and b'<!DOCTYPE html>' in first_bytes:
                            return None
                
                # Use streaming write to handle large files
                with open(pdf_file, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        f.write(chunk)
                
                # Verify file content (at least basic header check)
                try:
                    with open(pdf_file, 'rb') as f:
                        header = f.read(10)
                        if not header.startswith(b'%PDF'):
                            rat_log.info("Downloaded file may not be a valid PDF, but proceeding anyway")
                except Exception as e:
                    rat_log.error(f"Error verifying PDF content: {e}")
                
                # Read binary file content
                with open(pdf_file, 'rb') as f:
                    pdf_data = f.read() 
                rat_log.info(f"PDF downloaded successfully ({os.path.getsize(pdf_file)} bytes)")
                return pdf_data
                
        except requests.exceptions.Timeout:
            rat_log.warning(f"PDF download timed out for URL: {url}")
            return None
        except requests.exceptions.TooManyRedirects:
            rat_log.warning(f"Too many redirects when downloading PDF from URL: {url}")
            return None
        except requests.exceptions.ConnectionError:
            rat_log.error(f"Connection error when downloading PDF from URL: {url}")
            return None
        except Exception as e:
            rat_log.error(f"PDF download failed: {str(e)}")
            return None
        finally:
            # Always try to clean up the temp file
            if os.path.exists(pdf_file):
                try:
                    os.remove(pdf_file)
                except Exception as e:
                    rat_log.error(f"Failed to remove temporary PDF file: {e}")
            
        return None

    # Fallback method for cases where direct download fails
    def get_pdf_with_fallback(self, url, timeout=30):
        """
        Attempts to download a PDF with multiple fallback strategies.
        
        Args:
            url (str): The URL of the PDF file.
            timeout (int): Timeout in seconds for the request.
            
        Returns:
            bytes: The Base64 encoded PDF content or None on failure.
        """
        # Try primary method first
        result = self.get_pdf(url, timeout)
        if result:
            return result
        
        # Fallback 1: Try with session and different user agent
        pdf_file = os.path.join(self.screenshot_folder, f"{uuid.uuid1()}.pdf")
        try:
            session = requests.Session()
            session.headers.update({
                'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/90.0.4430.212 Safari/537.36',
                'Accept': 'application/pdf,*/*',
            })
            
            response = session.get(url, stream=True, timeout=timeout, verify=False)
            if response.status_code == 200:
                with open(pdf_file, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        f.write(chunk)
                
                with open(pdf_file, 'rb') as f: # Read binary
                    bin_data = f.read()
                rat_log.info(f"PDF downloaded with fallback session ({os.path.getsize(pdf_file)} bytes)")
                return bin_data
        except Exception as e:
            rat_log.error(f"Fallback session download failed: {e}")
        finally:
            if os.path.exists(pdf_file):
                try:
                    os.remove(pdf_file)
                except:
                    pass
        
        # Fallback 2: Try with urllib
        pdf_file = os.path.join(self.screenshot_folder, f"{uuid.uuid1()}.pdf")
        try:
            import urllib.request
            opener = urllib.request.build_opener()
            opener.addheaders = [
                ('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'),
                ('Accept', 'application/pdf,*/*')
            ]
            urllib.request.install_opener(opener)
            
            with urllib.request.urlopen(url, timeout=timeout) as response:
                with open(pdf_file, 'wb') as f:
                    f.write(response.read())
            
            with open(pdf_file, 'rb') as f:
                bin_data = f.read()            
                rat_log.info(f"PDF downloaded with urllib fallback ({os.path.getsize(pdf_file)} bytes)")
            return bin_data
        except Exception as e:
            rat_log.error(f"Urllib fallback download failed: {e}")
        finally:
            if os.path.exists(pdf_file):
                try:
                    os.remove(pdf_file)
                except:
                    pass
        
        # All methods failed
        return None

    def save_image_robust(self, url, proxy=None, timeout=15):
        """Direct, robust download for images without Selenium."""
        error_codes = ""
        bin_data = None
        content_type = "image/jpeg"
        status_code = -1
        
        try:
            if url.startswith("data:image"):
                header, encoded = url.split(",", 1)
                bin_data = base64.b64decode(encoded)
                status_code = 200
                if "png" in header: content_type = "image/png"
                elif "gif" in header: content_type = "image/gif"
            else:
                # Add broader accept headers so CDNs don't block us as bots
                headers = {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                    'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
                    'Accept-Language': 'en-US,en;q=0.9',
                    'Referer': 'https://www.google.com/' # Against hotlink protection
                }
                proxies_dict = {"http": proxy, "https": proxy} if proxy else None
                
                # Use a Session for better redirect handling
                session = requests.Session()
                resp = session.get(url, headers=headers, proxies=proxies_dict, timeout=timeout, verify=False)
                status_code = resp.status_code
                
                if status_code == 200:
                    bin_data = resp.content
                    content_type = resp.headers.get('Content-Type', 'image/jpeg')
                    # Validation: check if the CDN returned an HTML block page instead of the image
                    if 'text/html' in content_type.lower():
                        error_codes = f"Expected image but received HTML page from server."
                        status_code = -1
                        bin_data = None
                else:
                    error_codes = f"HTTP Error {status_code}"
        except Exception as e:
            error_codes = f"Image Fetch Error: {str(e)}"
        
        file_path = None
        if bin_data and status_code == 200:
            # Uses existing method. Automatically packages image into ZIP file.
            file_path = self.upload_to_storage(html_content=None, bin_data=bin_data, content_type=content_type)
            if not file_path:
                error_codes += " | Failed to upload to storage"
                status_code = -1
        
        return {
            "file_path": file_path,
            "code": "image" if file_path else "error",
            "bin_data": len(bin_data) if bin_data else "error",
            "request": {"content_type": content_type, "status_code": status_code},
            "final_url": url,
            "meta": {"ip": "-1", "main": url},
            "error_codes": error_codes,
            "content_dict": {"":""}
        }

    def bypass_cookie_banners(self, driver):
        """
        Hybrid Cookie Bypass: Uses domain-specific rules from rules.json (if applicable)
        AND global IDCAC heuristics (Shadow-DOM piercing, Nuke CSS).
        """
        current_url = driver.current_url
        domain = urlparse(current_url).hostname
        if not domain:
            domain = ""
            
        domain = domain.replace("www.", "")

        # 1. Search for specific rules for this domain in the rules.json
        specific_css = ""
        specific_click_selectors = []
        
        if hasattr(self, 'cookie_rules'):
            for rule in self.cookie_rules:
                urls = rule.get('urls', [])
                # Check if the current domain is part of the rule's URLs
                if any(domain in u for u in urls):
                    if 'css' in rule:
                        specific_css = rule['css']
                    
                    if 'sel' in rule:
                        # The 'sel' list in IDCAC contains objects like {"c": ".button-class", "ac": "click"}
                        for action in rule['sel']:
                            if 'c' in action and action.get('ac') == 'click':
                                specific_click_selectors.append(action['c'])
                    break # Rule found, stop searching

        # Convert the Python list into a JS array string for the script
        js_specific_clicks = json.dumps(specific_click_selectors)

        # 2. Assemble the JS payload
        js_payload = f"""
            // ==========================================
            // 1. STORAGE FORGERY (Global)
            // ==========================================
            const fakeConsent = {{
                'cookieconsent_status': 'dismiss', 'sp_message_open': 'false', 'sp_consent': 'true',
                'OptanonAlertBoxClosed': new Date().toISOString(),
                'CookieConsent': '{{stamp:%27'+new Date().toISOString()+'%27%2Cnecessary%3Atrue%2Cpreferences%3Atrue%2Cstatistics%3Atrue%2Cmarketing%3Atrue%2Cmethod%3A%27implied%27%2Cver%3A1%2Cutc%3A1600000000000%2Cregion%3A%27de%27}}',
                'usercentrics': '{{"consents":[]}}'
            }};
            try {{
                for (let key in fakeConsent) {{
                    window.localStorage.setItem(key, fakeConsent[key]);
                    window.sessionStorage.setItem(key, fakeConsent[key]);
                }}
            }} catch(e) {{}}

            // ==========================================
            // 2. HYBRID CSS (Domain-specific + Global Nuke)
            // ==========================================
            const style = document.createElement('style');
            style.type = 'text/css';
            // Pages put classes like "cookies" (Modernizr), "cookie-banner-visible", "ccm-blocked" or
            // "show--consent" on <html> or <body>: these rules then hid the whole page and the screenshot came out
            // white (local test 2026-12-04: pokemon.com, fandom.com, roastmarket.de, wasgehtinhamburg.de,
            // planetarium-hamburg.de). <html> and <body> are never hidden; an element that only matches by a
            // part of its name is kept if it holds the page's content (checked by the browser at any time,
            // also for content that loads later).
            const notPage = ':not(html):not(body)';
            const notContent = ':not(:has(main, article, [role="main"], h1))';
            const hide = `{{
                    display: none !important; visibility: hidden !important; opacity: 0 !important;
                    pointer-events: none !important; z-index: -9999 !important; height: 0 !important; width: 0 !important;
                }}`;
            // :is() ignores a selector it cannot read, so one bad domain rule does not cancel the others
            const specificRules = {json.dumps(specific_css)};
            style.innerHTML = (specificRules ? `:is(${{specificRules}})${{notPage}} ${{hide}}` : '') + `
                :is({COOKIE_BANNER_SELECTORS})${{notPage}} ${{hide}}
                :is({COOKIE_BANNER_PATTERNS})${{notPage}}${{notContent}} ${{hide}}
                /* Scroll Restoration */
                html, body, html.noscroll, body.modal-open, body.sp-message-open, body[style*="overflow"] {{
                    overflow: auto !important; overflow-y: auto !important; overflow-x: hidden !important;
                    position: static !important; height: auto !important; padding: 0 !important; margin: 0 !important;
                }}
            `;
            document.head.appendChild(style);

            // ==========================================
            // 3. TARGETED CLICKS & HEURISTICS
            // ==========================================
            // A) First, execute exact clicks from rules.json (Highest Priority)
            const specificSelectors = {js_specific_clicks};
            specificSelectors.forEach(sel => {{
                try {{
                    const el = document.querySelector(sel);
                    if (el) {{
                        el.click();
                        el.dispatchEvent(new MouseEvent('click', {{ view: window, bubbles: true, cancelable: true }}));
                    }}
                }} catch(e) {{}}
            }});

            // B) Fallback: Our global Shadow-DOM & Heuristics clicker
            const acceptRegex = /(akzeptieren|alles akzeptieren|alle akzeptieren|verstanden|zustimmen|ok|okay|zulassen|alle zulassen|alles zulassen|einverstanden|accept|accept all|allow|allow all|got it|agree|i agree|consent|accepter|tout accepter|j'accepte|compris|aceptar|aceptar todo|estoy de acuerdo|entendido|accetta|accetta tutto|acconsento|capito|accepteren|alles accepteren|akkoord|begrepen|akceptuj|zaakceptuj wszystko|zgadzam się|rozumiem|alles klar)/i;
            const negativeRegex = /(ablehnen|manage|settings|einstellungen|anpassen|configure|customize|reject|deny|decline|refuse|options|optionen|mehr|more|read|lesen)/i;
            
            function findAndClick(rootElement) {{
                if (!rootElement) return false;
                
                // Shadow-DOM iteration
                const allNodes = rootElement.querySelectorAll('*');
                for (let i = 0; i < allNodes.length; i++) {{
                    if (allNodes[i].shadowRoot) {{
                        if (findAndClick(allNodes[i].shadowRoot)) return true;
                    }}
                }}
                
                const clickables = rootElement.querySelectorAll('button, a, input[type="button"], input[type="submit"], div[role="button"], span[role="button"], div[class*="accept"], span[class*="accept"]');
                for (let el of clickables) {{
                    const rect = el.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0) continue; 
                    
                    let text = (el.innerText || el.value || el.getAttribute('aria-label') || el.title || '').trim().replace(/\\n/g, ' ');
                    if (!text || text.length > 35) continue; 
                    
                    if (el.tagName.toLowerCase() === 'a' && el.href && !el.href.startsWith('javascript:') && !el.href.includes('#')) continue; 
                    if (negativeRegex.test(text)) continue;
                    
                    // Match text or data-full-consent attribute
                    if (acceptRegex.test(text) || text.toLowerCase() === 'alle' || text.toLowerCase() === 'all' || el.getAttribute('data-full-consent') === 'true') {{
                        el.click();
                        el.dispatchEvent(new MouseEvent('click', {{ view: window, bubbles: true, cancelable: true }}));
                        return true;
                    }}
                }}
                return false;
            }}
            
            // Loop up to 4 times to catch slow-loading or async banners
            let attempts = 0;
            const searchInterval = setInterval(() => {{
                attempts++;
                if (findAndClick(document) || attempts >= 4) {{
                    clearInterval(searchInterval);
                }}
            }}, 1000);
        """
        try:
            driver.execute_script(js_payload)
            driver.sleep(2) 
        except Exception as e:
            rat_log.warning(f"Cookie heuristics failed: {e}")
    
    def take_screenshot(self, driver):
        screenshot_folder = os.path.join(parentdir, "tmp")
        screenshot_file = os.path.join(screenshot_folder, f"{uuid.uuid1()}")
        temp_png = screenshot_file + ".png"
        temp_jpg = screenshot_file + ".jpg"

        # 1. Width of the page: desktop standard, or the width of the emulated phone
        mobile = getattr(driver, 'rat_device', 'desktop') == 'mobile'
        target_w = MOBILE_DEVICE['width'] if mobile else sources_cnf.get('max-width', 1280)

        driver.maximize_window()  # Maximize browser window for screenshot

        try:
            driver.execute_script("window.scrollTo(0,1)")
        except Exception:
            pass

        time.sleep(2)

        try:
           
            def simulate_scrolling(driver, required_height):
                """
                Scrolls the webpage to the specified height.

                Args:
                    driver (webdriver): The Selenium WebDriver instance.
                    required_height (int): The height to scroll to.

                Returns:
                    list: The driver and the required height after scrolling.
                """
                height = required_height
                current_height = 0
                block_size = sources_cnf.get('block-size', 100)
                scroll_time_in_seconds = min(sources_cnf.get('scroll-time', 1), 0.5)  # Limit scroll time for safety
                scrolling = []

                # Calculate maximum time we should spend scrolling (not more than 15% of global timeout)
                max_scroll_time = GLOBAL_TIMEOUT * 0.15
                start_scroll_time = time.time()

                while current_height < height and current_height < sources_cnf.get('max-height', 2000):
                    # Check if we're approaching the time limit
                    if (time.time() - start_scroll_time) > max_scroll_time:
                        break
                    
                    current_height += block_size
                    scroll_to = f"window.scrollTo(0,{current_height})"
                    driver.execute_script(scroll_to)
                    height = driver.execute_script('return document.body.parentNode.scrollHeight')
                    time.sleep(scroll_time_in_seconds)

                driver.execute_script("window.scrollTo(0,1)")
                required_height = driver.execute_script('return document.body.parentNode.scrollHeight')
                scrolling = [driver, required_height]
                return scrolling


            driver.maximize_window()  # Maximize browser window for screenshot
            required_height = driver.execute_script('return document.body.parentNode.scrollHeight')

            # Forcefully unlock the page scroll before simulation
            try:
                driver.execute_script("""
                    // List of common classes that lock the scroll
                    const lockClasses = ['modal-open', 'is-locked', 'no-scroll', 'fixed', 'sp-message-open'];
                    
                    // Targeted elements: html and body
                    [document.documentElement, document.body].forEach(el => {
                        // 1. Remove inline styles that prevent scrolling
                        el.style.setProperty('overflow', 'auto', 'important');
                        el.style.setProperty('overflow-y', 'auto', 'important');
                        el.style.setProperty('position', 'static', 'important');
                        el.style.setProperty('height', 'auto', 'important');
                        
                        // 2. Remove known lock-classes
                        lockClasses.forEach(cls => el.classList.remove(cls));
                        
                        // 3. Remove any blur or pointer-event blocks
                        el.style.setProperty('pointer-events', 'auto', 'important');
                        el.style.setProperty('filter', 'none', 'important');
                    });
                    
                    console.log('Scroll lock forcefully removed.');
                """)
                time.sleep(1) # Short pause for the browser to recalculate the layout
            except Exception as e:
                rat_log.error(f"Failed to unlock scroll: {e}")

            try:
                driver.execute_script("window.scrollTo(0,1)")
            except Exception:
                pass

            try:
                # Check if we have enough time for scrolling
                scrolling = simulate_scrolling(driver, required_height)
                driver = scrolling[0]
                required_height = scrolling[1]
            except Exception as e:
                rat_log.warning("%s", str(e))

            
            if mobile:
                time.sleep(3)           # the emulated screen keeps its size: no resize, less waiting
            else:
                rat_log.info(f"Change Viewport Size ({target_w}x900)")
                driver.set_window_size(target_w, 900)
                # wait until the page has its new layout (its height stays the same for a second), at most 10 s;
                # before, always 10 s, which made long pages run out of the screenshot time
                last, stable, waited = -1, 0, 0.0
                while waited < 10 and stable < 2:
                    time.sleep(0.5)
                    waited += 0.5
                    height = driver.execute_script('return document.body.parentNode.scrollHeight')
                    stable = stable + 1 if height == last else 0
                    last = height

            # Pages that scroll inside an element (e.g. a full-height <div> with overflow: auto) are only one
            # screen high for the window: open that element so the whole page is in the screenshot
            # (local test 2026-11-27: reolink.com was saved 805 px high, only its first screen)
            try:
                opened = driver.execute_script(INNER_SCROLL_SCRIPT)
                if opened:
                    rat_log.info(f"Opened {opened} inner scroll area(s) for the full-page screenshot")
                    time.sleep(1)
            except Exception as e:
                if is_lost_window_error(e) or 'invalid session id' in str(e).lower():
                    raise                       # handled below (the page is loaded once more)
                rat_log.warning(f"Could not open inner scroll areas: {e}")

            # Dynamic Altitude Measurement
            total_height = driver.execute_script('return document.body.parentNode.scrollHeight')
            
            # Max-Height from the config file as a safety net (set this to 10000 in the .ini file)
            max_allowed = sources_cnf.get('max-height', 5000)
            final_height = min(total_height, max_allowed)

            try:
                def capture_png():
                    shot = driver.execute_cdp_cmd('Page.captureScreenshot', {
                        'format': 'png',
                        'captureBeyondViewport': True,
                        'clip': {'width': target_w, 'height': final_height, 'x': 0, 'y': 0, 'scale': 1}
                    })
                    return base64.b64decode(shot['data'])

                png = capture_png()
                if is_blank_screenshot(png):
                    # not drawn yet: one more picture a few seconds later (no new page load)
                    rat_log.info("Screenshot came out blank: taking it once more")
                    driver.execute_script("window.scrollTo(0,1)")
                    time.sleep(4)
                    png = capture_png()
                with open(temp_png, "wb") as f:
                    f.write(png)
            except Exception as e:
                rat_log.error(f"CDP Screenshot failed, using Fallback: {e}")
                driver.set_window_size(target_w, final_height)
                driver.save_screenshot(temp_png)

            
        except Exception as e:
            if is_lost_window_error(e) or 'invalid session id' in str(e).lower():
                # Chrome lost its window: save_code() loads the page once more with a fresh browser (and logs
                # whether that worked), so this is no error of its own (3 of 67 pages in a local test, all saved)
                rat_log.warning("Browser window lost while taking the screenshot; the page is loaded once more")
                raise
            rat_log.error(f"Error in take_screenshot: {e}")
            driver.save_screenshot(temp_png)

        
        with Image.open(temp_png) as img:
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            
            output = io.BytesIO()
            img.save(output, format="JPEG", optimize=True, quality=100, subsampling=0)
            screenshot_bytes = output.getvalue()

        if sources_cnf.get("debug_screenshots", 0) != 0:
            with open(temp_jpg, "wb") as f:
                f.write(screenshot_bytes)
            rat_log.info(f"Debug-Screenshot saved: {temp_jpg}")

        if os.path.exists(temp_png):
                try:
                    os.remove(temp_png)
                except:
                    pass

        return screenshot_bytes
        

    def _evaluate_content_quality(self, code, page_source, url, dict_request):
        """
        Evaluates the quality and completeness of scraped content.
        
        Args:
            code (str): The current status code of the scraping operation
            page_source (str): The HTML source of the page
            url (str): The URL that was scraped
            dict_request (dict): The request information including content type
                
        Returns:
            tuple: (is_valid, error_message) - Whether the content is valid and any error message
                is_valid is 1 if content was found
                is_valid is -1 if content was not found
        """
        # If we already have a known good state, keep it
        if code != "error" and code != "pdf":
            return 1, ""  # Return 1 for success
                
        # Empty content is definitely an error
        if not page_source or len(page_source) < 100:
            return -1, "Empty or minimal page content"

        # Check for common HTML structures that indicate useful content
        contains_body = "<body" in page_source.lower()
        contains_content_markers = any(marker in page_source.lower() for marker in 
                                ["<div", "<table", "<article", "<section", "<main", "<p>"])
        
        # For PDF URLs, we should be more lenient - even partial PDF data might be useful
        is_pdf_url = '.pdf' in url.lower() or '?pdf' in url.lower() or dict_request.get("content_type") == "pdf"
        
        if is_pdf_url:
            # For PDFs, check if we have enough data to be useful
            # PDF headers often start with "%PDF-" 
            if "%PDF-" in page_source[:1000]:
                return 1, "Partial PDF content detected and may be usable"
        
        # If the page has a body and content markers, it's likely useful
        if contains_body and contains_content_markers:
            # Check if the content seems substantial
            content_length = len(page_source)
            
            # More than 5KB is usually a substantial page
            if content_length > 5000:
                return 1, "Substantial content detected"
            
            
            # Medium content with right structure might still be useful
            if content_length > 1000 and "<html" in page_source.lower() and "</html>" in page_source.lower():
                return 1, "Complete HTML structure detected with moderate content"
        
        # Default to reject the content
        return -1, "Content quality check failed"



    def fetch_http_fallback(self, url, proxy=None, timeout=25, device='desktop'):
        """
        Simple HTTP request (no browser) when the browser capture failed: gives the HTML of many
        pages, but no screenshot. Returns a result dict like save_code (capture status
        'partial'), or None if this did not give the website either (error, not HTML, block page).
        """
        proxies = None
        if proxy:
            proxy_url = proxy if '://' in str(proxy) else f'http://{proxy}'
            proxies = {'http': proxy_url, 'https': proxy_url}
        try:
            r = requests.get(url, headers=http_headers(device), proxies=proxies, timeout=timeout, allow_redirects=True)
        except Exception as e:
            rat_log.info(f"HTTP fallback failed for {url}: {mask_credentials(str(e))}")
            return None
        content_type = (r.headers.get('Content-Type') or '').lower()
        if r.status_code != 200 or 'html' not in content_type:
            rat_log.info(f"HTTP fallback for {url}: status {r.status_code}, {content_type or 'no content type'}")
            return None
        html = r.text
        blocked = detect_block_page(html, r.status_code)
        if blocked:
            rat_log.info(f"HTTP fallback for {url}: blocked by anti-bot page ({blocked})")
            return None
        valid, message = self._evaluate_content_quality("error", html, url, {"content_type": "text/html"})
        if valid != 1:
            rat_log.info(f"HTTP fallback for {url}: {message}")
            return None
        file_path = self.upload_to_storage(html, None, "text/html")
        if not file_path:
            return None
        meta = self.get_result_meta(r.url)
        return {
            "blocked": None,
            "capture": {"method": "http", "status": "partial"},
            "file_path": file_path,
            "code": len(html),
            "bin_data": 0,
            "request": {"status_code": 200, "content_type": "text/html"},
            "final_url": r.url,
            "meta": meta,
            "error_codes": "Partial capture by HTTP request (HTML only, no screenshot); ",
            "content_dict": {"": ""},
        }

    def save_code(self, url, proxy=None, country_code=None, timeout=None, device='desktop'):
        """
        Save the content of a URL. If the browser window is lost during the scrape
        (see LOST_WINDOW_MARKERS), the page is loaded once more with a fresh
        browser, as long as at least a third of the time budget is left.
        """
        actual_timeout = timeout if timeout is not None else GLOBAL_TIMEOUT
        started = time.time()
        result = self._save_code_once(url, proxy, country_code, actual_timeout, device)
        if _scrape_failed(result) and is_lost_window_error(result.get("error_codes")):
            remaining = actual_timeout - (time.time() - started)
            if remaining >= max(60, actual_timeout / 3):
                rat_log.warning("Browser window lost while scraping %s; retrying once with a fresh browser "
                                "(%.0f s left)", url, remaining)
                # the first attempt may have uploaded an incomplete capture; it is replaced by the retry
                self.delete_from_storage(result.get("file_path"))
                retry = self._save_code_once(url, proxy, country_code, remaining, device)
                retry["execution_time"] = time.time() - started
                rat_log.info("Retry after lost browser window %s for %s",
                             "failed" if _scrape_failed(retry) else "succeeded", url)
                return retry
            rat_log.warning("Browser window lost while scraping %s; no retry, only %.0f s left", url, remaining)
        return result

    def _save_code_once(self, url, proxy=None, country_code=None, timeout=None, device='desktop'):
        """
        Main method to save the content from a URL with a global timeout.
        Modified with improved process termination for Debian.

        Args:
            url (str): The URL to scrape.
            proxy (str, optional): Proxy to use for the request. Defaults to None.
            country_code (str, optional): Country code for locale settings. Defaults to None.
            timeout (int, optional): Custom timeout in seconds. If None, uses GLOBAL_TIMEOUT.

        Returns:
            dict: A dictionary containing the page content, screenshot, metadata, and any error codes.
        """
        # Required imports for process termination
        import subprocess
        import platform
        import signal
        import os
        import time
        import psutil
        import threading
        from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
        
        # Use custom timeout if provided, otherwise use GLOBAL_TIMEOUT
        actual_timeout = timeout if timeout is not None else GLOBAL_TIMEOUT
        
        # Track the start time immediately
        start_time = time.time()
        
        # Safety check for URL format
        if not url.startswith(('http://', 'https://')):
            return {
                "code": "error", 
                "bin_data": "error", 
                "request": {"content_type": "error", "status_code": -1}, 
                "final_url": url, 
                "meta": {"ip": "-1", "main": url}, 
                "error_codes": "Invalid URL format", 
                "content_dict": {"":""},
                "execution_time": 0
            }
        
        # Use ThreadPoolExecutor with timeout for the entire function
        with NonBlockingExecutor(max_workers=1) as executor:
            # Create a managed thread for execution
            future = executor.submit(self._save_code_worker, url, proxy, country_code, start_time, actual_timeout, device)
            
            # Get the thread's ID - useful in case we need to manage it
            worker_thread = None
            for thread in threading.enumerate():
                if thread.name.startswith('ThreadPoolExecutor'):
                    worker_thread = thread
                    break
                    
            try:
                # The key is to firmly enforce the timeout here with future.result()
                result = future.result(timeout=actual_timeout + 5)  # Add 5 seconds grace period for cleanup
                # Add execution time to the result
                result["execution_time"] = time.time() - start_time
                return result
            except FutureTimeoutError:
                # Handle timeout exception
                elapsed_time = time.time() - start_time
                rat_log.warning(f"Scraping timed out after {elapsed_time:.2f} seconds for URL: {url}")
                
                # Try to forcefully cancel the future
                cancelled = future.cancel()
                rat_log.warning(f"Future cancelled: {cancelled}")
                
                # End the browser of this scrape (only processes started by this process)
                try:
                    killed = kill_own_browser_processes()
                    rat_log.warning(f"Timeout cleanup: {killed} own browser process(es) killed")
                except Exception as e:
                    rat_log.error(f"Error during forced process termination: {str(e)}")

                # Return error information with the SAME STRUCTURE as the original
                return {
                    "code": "error", 
                    "bin_data": "error", 
                    "request": {"content_type": "error", "status_code": -1}, 
                    "final_url": url, 
                    "meta": {"ip": "-1", "main": url}, 
                    "error_codes": f"Execution timed out after {elapsed_time:.2f} seconds (limit: {actual_timeout}s). Forced termination applied.", 
                    "content_dict": {"":""},
                    "execution_time": elapsed_time
                }
            except Exception as e:
                # Handle any other exceptions that might occur
                elapsed_time = time.time() - start_time
                rat_log.error(f"Error during scraping: {str(e)}")
                return {
                    "code": "error", 
                    "bin_data": "error", 
                    "request": {"content_type": "error", "status_code": -1}, 
                    "final_url": url, 
                    "meta": {"ip": "-1", "main": url}, 
                    "error_codes": f"Error: {str(e)} after {elapsed_time:.2f}s", 
                    "content_dict": {"":""},
                    "execution_time": elapsed_time
                }
        
    def _save_code_worker(self, url, proxy=None, country_code=None, start_time=None, timeout=GLOBAL_TIMEOUT, device='desktop'):
        """
        Worker method that performs the actual scraping within the timeout boundary.
        
        Args:
            url (str): The URL to scrape.
            proxy (str, optional): Proxy to use for the request.
            country_code (str, optional): Country code for locale settings.
            start_time (float, optional): Time when the operation started. Used for timeout checks.
            timeout (int, optional): Timeout in seconds.
                    
        Returns:
            dict: A dictionary containing the page content, screenshot, metadata, and any error codes.
        """
        # Create a cancellation event
        cancel_event = threading.Event()
        driver_instance = {"driver": None}  # Using dict to allow modification in nested functions
        
        if "#:~:text=" in url:
            url = url.split("#:~:text=")[0]

        error_codes = ""
        code = "error"  # Default to error in case of timeout
        bin_data = ""
        dict_request = {"content_type": "error", "status_code": -1}
        final_url = url
        meta = {"ip": "-1", "main": url}
        content_dict = {"":""}
        driver = None
        
        # Use provided start_time or create a new one
        if start_time is None:
            start_time = time.time()

        # 1. DIRECT PDF PRE-CHECK (Bypasses the browser entirely!)
        is_likely_pdf = False
        parsed_path = urlparse(url).path.lower()
        if parsed_path.endswith('.pdf') or '?pdf' in url.lower() or '&pdf' in url.lower():
            is_likely_pdf = True
        else:
            try:
                proxies_dict = {"http": proxy, "https": proxy} if proxy else None
                import urllib3
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                head_resp = requests.head(url, timeout=5, verify=False, allow_redirects=True, proxies=proxies_dict, headers={
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
                })
                if 'pdf' in head_resp.headers.get('Content-Type', '').lower():
                    is_likely_pdf = True
            except:
                pass
                
        if is_likely_pdf:
            rat_log.info(f"PDF detected BEFORE starting browser: {url}")
            pdf_data = self.get_pdf_with_fallback(url, timeout=30)
            if pdf_data:
                rat_log.warning("PDF successfully downloaded directly, skipping browser!")
                try:
                    meta = self.get_result_meta(url)
                except: 
                    pass
                file_path = self.upload_to_storage("pdf", pdf_data, "application/pdf")
                return {
                    "file_path": file_path,
                    "code": None, 
                    "bin_data": None,
                    "request": {"content_type": "application/pdf", "status_code": 200},
                    "final_url": url,
                    "meta": meta,
                    "error_codes": "",
                    "content_dict": {"":""}
                }
            else:
                rat_log.error("Direct PDF download failed; starting normal browser process...")
        # =========================================================================

        # Watchdog timer that can forcefully terminate operations if needed
        def watchdog_timer():
            watchdog_sleep = min(timeout * 0.1, 30)  # Check every 10% of timeout or 30 seconds, whichever is less
            while not cancel_event.is_set():
                elapsed = time.time() - start_time
                if elapsed > timeout * 0.95:  # 95% of timeout used
                    rat_log.warning(f"Watchdog timeout triggered after {elapsed:.2f}s for {url}")
                    # Force cleanup if driver exists
                    try:
                        if driver_instance["driver"]:
                            rat_log.info("Watchdog forcing driver cleanup")
                            self._cleanup_driver(driver_instance["driver"])
                            driver_instance["driver"] = None
                    except Exception as e:
                        rat_log.error(f"Watchdog cleanup error: {e}")
                    
                    # Force termination of any stuck child processes
                    try:
                        current_process = psutil.Process()
                        children = current_process.children(recursive=True)
                        for child in children:
                            try:
                                rat_log.info(f"Terminating child process: {child.pid}")
                                child.terminate()
                                time.sleep(0.5)
                                if child.is_running():
                                    rat_log.info(f"Force killing child process: {child.pid}")
                                    child.kill()
                            except Exception as e:
                                rat_log.error(f"Error killing process {child.pid}: {e}")
                    except Exception as e:
                        rat_log.error(f"Error handling child processes: {e}")

                    try:
                        kill_own_browser_processes()
                    except Exception as e:
                        rat_log.error(f"Error killing own browser processes: {e}")
                        
                    # Set the cancellation event
                    cancel_event.set()
                    return
                
                if cancel_event.wait(watchdog_sleep):
                    return
        
        # Start watchdog in a separate thread
        watchdog_thread = threading.Thread(target=watchdog_timer, daemon=True)
        watchdog_thread.start()
        
        try:
            # Add inner timeout checker that can be used throughout the function
            def check_remaining_time():
                """Check if we're out of time and should abort processing"""
                elapsed = time.time() - start_time
                if elapsed > timeout * 0.95:  # 95% of timeout used
                    cancel_event.set()  # Signal the watchdog to stop
                    return True
                return False
            
            # Function to check if we're approaching timeout
            def check_timeout(percentage, operation_name=""):
                if cancel_event.is_set():
                    return True
                    
                elapsed = time.time() - start_time
                if elapsed > timeout * percentage:
                    nonlocal error_codes
                    message = f"Approaching timeout limit ({elapsed:.2f}s / {timeout}s) at {percentage*100}%"
                    if operation_name:
                        message += f", during {operation_name}"
                    error_codes += message + "; "
                    rat_log.info("%s", message)
                    return True
                return False
                
            # Set page load timeout to be much shorter than our total timeout
            # This ensures the driver doesn't hang too long on any single page load
            page_load_timeout = min(30, timeout * 0.3)

            # Regular periodic timeout check
            if check_timeout(0.05, "initial setup"):
                return {"code": "error", "bin_data": "error", "request": dict_request, "final_url": url, 
                    "meta": meta, "error_codes": error_codes, "content_dict": content_dict}
            
            # Configure Driver with appropriate settings
            driver_options = {
                "browser": "chrome",
                "wire": False,
                "uc": True,
                "headless2": headless,
                "incognito": False,
                "agent": (mobile_user_agent() if capture_device(device) == 'mobile' else
                          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"),
                "do_not_track": True,
                "undetectable": True,
                "no_sandbox": True,
                # no sound and no videos that start by themselves (headless Chrome plays sound too: a YouTube or
                # apple.com result was heard in the background); the screenshot shows the video's still picture
                "chromium_arg": "--mute-audio,--autoplay-policy=user-gesture-required",
            }
                       
            if proxy:
                driver_options["proxy"] = proxy

            if country_code:
                driver_options["locale_code"] = country_code
                
            # Check if we've already used too much time before even starting the driver
            if check_timeout(0.1, "pre-driver initialization") or cancel_event.is_set():
                return {"code": "error", "bin_data": "error", "request": dict_request, "final_url": url, 
                    "meta": meta, "error_codes": error_codes, "content_dict": content_dict}
                        
            # Driver initialization with timeout
            try:
                # Create the driver with a timeout for its creation
                MAX_DRIVER_INIT_TIME = min(60, timeout * 0.2)  # 20% of total timeout or 60s max
                driver_init_start = time.time()
                
                # Set a timeout for driver initialization
                def init_driver():
                    if cancel_event.is_set():
                        return None
                    return Driver(**driver_options)
                
                with NonBlockingExecutor(max_workers=1) as executor:
                    future_driver = executor.submit(init_driver)
                    try:
                        driver = future_driver.result(timeout=MAX_DRIVER_INIT_TIME)
                        driver_instance["driver"] = driver  # Store in the shared dict for watchdog access
                    except Exception as e:
                        error_name = type(e).__name__
                        error_msg = str(e) if str(e) else "Time limit exceeded."
                        error_codes += f"Driver initialization timeout after {time.time() - driver_init_start:.2f}s: [{error_name}] {error_msg}; "
                        return {"code": "error", "bin_data": "error", "request": dict_request, "final_url": url, 
                            "meta": meta, "error_codes": error_codes, "content_dict": content_dict}

                # Check if we're out of time after driver init or if cancellation was requested
                if check_remaining_time() or cancel_event.is_set():
                    error_codes += "Timeout after driver initialization; "
                    self._cleanup_driver(driver)
                    driver_instance["driver"] = None
                    return {"code": "error", "bin_data": "error", "request": dict_request, "final_url": url, 
                        "meta": meta, "error_codes": error_codes, "content_dict": content_dict}

                if proxy:
                    rat_log.info(f"Using proxy {mask_credentials(proxy)} for scraping {url}")
                else:
                    rat_log.info(f"Direct connection (no proxy) for scraping {url}")

                # Phone studies: look like a phone before the first page is loaded
                try:
                    emulate_device(driver, device)
                except Exception as e:
                    # never save a desktop page as a phone page
                    error_codes += f"Phone emulation failed: {e}; "
                    self._cleanup_driver(driver)
                    driver_instance["driver"] = None
                    return {"code": "error", "bin_data": "error", "request": dict_request, "final_url": url,
                            "meta": meta, "error_codes": error_codes, "content_dict": content_dict}

                # Set timeouts aggressively to prevent hanging
                driver.set_page_load_timeout(page_load_timeout)
                driver.set_script_timeout(min(10, page_load_timeout * 0.5))
                driver.implicitly_wait(min(5, timeout * 0.1))  # Very short implicit wait
                
                # Enable CDP network monitoring right after driver creation
                try:
                    driver.execute_cdp_cmd("Network.enable", {})
                    
                    # --- NEW: Google/YouTube Consent Bypass via CDP Cookie-Injection ---
                    # Prevents the detour via consent.youtube.com in 99% of cases
                    cookie_payloads = [
                        {'name': 'CONSENT', 'value': 'YES+cb.20230101-00-p0.de+FX+113', 'domain': '.youtube.com', 'path': '/', 'secure': True},
                        {'name': 'SOCS', 'value': 'CAI', 'domain': '.youtube.com', 'path': '/', 'secure': True},
                        {'name': 'CONSENT', 'value': 'YES+cb.20230101-00-p0.de+FX+113', 'domain': '.google.com', 'path': '/', 'secure': True},
                        {'name': 'SOCS', 'value': 'CAI', 'domain': '.google.com', 'path': '/', 'secure': True},
                        {'name': 'CONSENT', 'value': 'YES+cb.20230101-00-p0.de+FX+113', 'domain': '.google.de', 'path': '/', 'secure': True},
                        {'name': 'SOCS', 'value': 'CAI', 'domain': '.google.de', 'path': '/', 'secure': True}
                    ]
                    for cp in cookie_payloads:
                        try:
                            driver.execute_cdp_cmd('Network.setCookie', cp)
                        except: pass
                    # -------------------------------------------------------------------
                    
                except Exception as e:
                    cdp_log_failure("CDP Network enable failed", e, driver)
                    
            except Exception as e:
                error_codes += f"Driver initialization failed: {e}; "
                return {"code": "error", "bin_data": "error", "request": dict_request, "final_url": url, 
                    "meta": meta, "error_codes": error_codes, "content_dict": content_dict}
            
            # Check timeout after driver initialization
            if check_timeout(0.3, "driver initialization") or cancel_event.is_set():
                if driver:
                    self._cleanup_driver(driver)
                    driver_instance["driver"] = None
                return {"code": "error", "bin_data": "error", "request": dict_request, "final_url": url, 
                    "meta": meta, "error_codes": error_codes, "content_dict": content_dict}

            # Set up the page load with its own timeout
            page_load_success = False
            try:
                # Use a more defensive page loading approach with a separate thread
                def load_page():
                    if cancel_event.is_set():
                        return False
                        
                    nonlocal driver
                    try:
                        driver.get(url)
                        
                        # --- NEW: Consent redirect monitoring & fallback click ---
                        current_url = driver.current_url
                        if "consent.youtube.com" in current_url or "consent.google.com" in current_url:
                            rat_log.warning(f"⚠️ Consent redirect detected ({current_url}). Clicking and waiting for redirect...")
                            try:
                                # Hard JS click that guarantees firing Google's forms
                                driver.execute_script("""
                                    let btns = document.querySelectorAll('button');
                                    for(let b of btns) {
                                        let t = (b.innerText || b.getAttribute('aria-label') || '').toLowerCase();
                                        if(t.includes('akzeptieren') || t.includes('zustimmen') || t.includes('accept') || t.includes('agree') || t === 'alle') {
                                            b.click();
                                            break;
                                        }
                                    }
                                """)
                            except: pass
                            
                            # Wait a maximum of 10 seconds for the URL to return to YouTube
                            wait_start = time.time()
                            while time.time() - wait_start < 10:
                                if "consent." not in driver.current_url:
                                    rat_log.info("✅ Successfully returned from consent page!")
                                    time.sleep(2) # Wait briefly until YouTube renders layout
                                    break
                                time.sleep(0.5)
                        # ----------------------------------------------------------

                        self.bypass_cookie_banners(driver)
                        time.sleep(2)
                        return True
                    except TimeoutException:
                        # If we hit a timeout during page load, check if we got useful content
                        try:
                            content_length = len(driver.page_source) if driver.page_source else 0
                            if content_length > 500:  # If we have substantial content
                                rat_log.warning(f"Page load timed out but received {content_length} bytes of content. Processing anyway.")
                                return "partial"  # Return a special value to indicate partial success
                            return False
                        except:
                            return False
                    except Exception:
                        return False
                
                with NonBlockingExecutor(max_workers=1) as page_executor:
                    page_future = page_executor.submit(load_page)

                    try:
                        page_load_success = page_future.result(timeout=page_load_timeout)
                        # If we got "partial" success, convert it to a boolean but track it separately
                        if page_load_success == "partial":
                            error_codes += "Page load timed out but substantial content was retrieved; proceeding with partial content; "
                            page_load_success = True
                    except Exception as e:
                        error_codes += f"Page load timeout: {str(e)}; "
                        # Check if we have useful content despite the timeout
                        try:
                            content_length = len(driver.page_source) if driver.page_source else 0
                            if content_length > 500:  # If we have substantial content
                                rat_log.warning(f"Page load timed out but received {content_length} bytes of content. Processing anyway.")
                                page_load_success = True
                                error_codes += "Processing with partial content; "
                                
                                # Evaluate if this partial content is valuable while preserving status codes
                                try:
                                    # First, get the actual HTTP status code if possible
                                    try:
                                        responses = driver.execute_script("return window.performance.getEntries().map(e => { return {url: e.name, status: e.responseStatus}; });")
                                        for resp in responses:
                                            if url in resp.get('url', ''):
                                                actual_status = resp.get('status')
                                                if actual_status and actual_status > 0:
                                                    dict_request["status_code"] = actual_status
                                                    break
                                    except Exception:
                                        # If we can't get status from performance entries, default to -1
                                        if dict_request["status_code"] <= 0:
                                            dict_request["status_code"] = -1
                                    
                                    # Evaluate content quality
                                    is_valid, quality_message = self._evaluate_content_quality("error", driver.page_source, url, dict_request)
                                    
                                    # Get original status code
                                    original_status = dict_request.get('status_code', -1)
                                    
                                    if is_valid == 1:  # Content is good quality
                                        dict_request["content_type"] = "html"  # Set content type for proper handling
                                        
                                        # Handle status codes appropriately
                                        if original_status in [403, 404, 500, 502, 503]:
                                            # For important error codes, preserve them but mark content as found
                                            dict_request["content_found"] = True
                                            error_codes += f"Good quality content found despite status code {original_status} and timeout: {quality_message}; "
                                        elif original_status < 0 or original_status == 0:
                                            # No valid status code was found - this is a pure timeout with content
                                            # Set to 200 to allow progress=1 since we have good content
                                            dict_request["status_code"] = 200
                                            dict_request["recovered"] = True
                                            error_codes += f"Unknown status code but good content found despite timeout: {quality_message}; "
                                        elif original_status == 200:
                                            # Status was already 200, just record the quality finding
                                            error_codes += f"Status code 200 with good content despite timeout: {quality_message}; "
                                        else:
                                            # For non-critical status codes, we preserve them but mark content as found
                                            dict_request["content_found"] = True
                                            error_codes += f"Good quality content found despite status code {original_status} and timeout: {quality_message}; "
                                except Exception as ev:
                                    error_codes += f"Error evaluating partial content: {str(ev)}; "
                            else:
                                page_load_success = False
                        except:
                            page_load_success = False
                
                # Calculate safe wait time based on remaining time
                safe_wait_time = min(sources_cnf.get('wait_time', 3), timeout * 0.05)
                
                # Only wait if we have enough time and page loading was at least attempted
                if page_load_success and not check_timeout(0.5, "page loading") and not cancel_event.is_set():
                    time.sleep(safe_wait_time)
            except Exception as e:
                error_codes += f"URL unreachable: {e}; "
                if driver:
                    self._cleanup_driver(driver)
                    driver_instance["driver"] = None
                return {"code": "error", "bin_data": "error", "request": dict_request, "final_url": url, 
                    "meta": meta, "error_codes": error_codes, "content_dict": content_dict}

            # Forced timeout check - if we're approaching timeout, return what we have
            if check_remaining_time() or cancel_event.is_set():
                error_codes += "Timeout after page load; "
                if driver:
                    try:
                        # Try to get at least something before cleanup
                        try:
                            code = driver.page_source
                            if code and len(code) > 500:
                                # We have substantial content, encode it
                                is_valid, message = self._evaluate_content_quality(code, code, url, dict_request)
                                if is_valid:
                                    # Try to take a screenshot if we don't already have one
                                    try:
                                        if not bin_data:
                                            # short, since we're already at the timeout boundary (20 s: long pages
                                            # rarely made it in 10 s)
                                            timeout_screenshot = min(20, (timeout - (time.time() - start_time)) * 0.8)
                                            if timeout_screenshot > 3:  # Only attempt if we have at least 3 seconds
                                                def quick_screenshot():
                                                    return self.take_screenshot(driver)
                                                
                                                with NonBlockingExecutor(max_workers=1) as ss_exec:
                                                    ss_future = ss_exec.submit(quick_screenshot)
                                                    bin_data = ss_future.result(timeout=timeout_screenshot)
                                    except Exception as e:
                                        error_codes += f"Emergency screenshot failed: {str(e)}; "
                                    
                                    dict_request["content_type"] = "html"
                                    dict_request["status_code"] = 200
                                    dict_request["recovered"] = True
                                    error_codes += f"Partial content saved: {message}; "
                        except Exception as e:
                            error_codes += f"Content recovery during timeout failed: {str(e)}; "
                        
                        self._cleanup_driver(driver)
                        driver_instance["driver"] = None
                    except:
                        pass
                result_dict = {
                    "code": code if code and code != "error" else "error",
                    "bin_data": bin_data,
                    "request": dict_request,
                    "final_url": final_url,
                    "meta": meta,
                    "error_codes": error_codes + " Forced early return due to timeout; ",
                    "content_dict": content_dict
                }
                return result_dict
            
            
            # Header retrieval with timeout
            try:
                # Check timeout before proceeding with header retrieval
                if check_timeout(0.6, "before header retrieval") or cancel_event.is_set():
                    dict_request = {"content_type": "error", "status_code": -1}
                else:
                    # Use CDP-based header detection with its own timeout
                    header_start = time.time()
                    MAX_HEADER_TIME = min(60, timeout * 0.30)  # 15% of total or 20s max
                    
                    def get_headers():
                        if cancel_event.is_set():
                            return {"content_type": "error", "status_code": -1}
                        return self.get_url_header_with_cdp(url, driver)
                    
                    with NonBlockingExecutor(max_workers=1) as header_executor:
                        header_future = header_executor.submit(get_headers)
                        try:
                            dict_request = header_future.result(timeout=MAX_HEADER_TIME)
                        except Exception as e:
                            error_codes += f"Header retrieval timeout after {time.time() - header_start:.2f}s: {str(e)}; "
                            dict_request = {"content_type": "error", "status_code": -1}
                    
            except Exception as e:
                dict_request = {"content_type": "error", "status_code": -1}
                error_codes += f"Header retrieval failed: {e}; "

            # Another forced timeout check
            if check_remaining_time() or cancel_event.is_set():
                error_codes += "Timeout after header retrieval; "
                if driver:
                    self._cleanup_driver(driver)
                    driver_instance["driver"] = None
                return {"code": "error", "bin_data": "error", "request": dict_request, "final_url": url, 
                    "meta": meta, "error_codes": error_codes, "content_dict": content_dict}

            # Main content processing
            try:
                if dict_request["status_code"] == 200 and not cancel_event.is_set():
                    try:
                        code = driver.page_source
                        
                        if not code or code == '' or len(code) == 0:
                            code = "error"
                            error_codes += "Empty page source; "

                        try:
                            if "http" in driver.current_url:
                                final_url = driver.current_url
                            else:
                                final_url = url
                        except Exception:
                            final_url = url

                        try:
                            meta = self.get_result_meta(final_url)
                        except Exception as e:
                            error_codes += f"Get result meta failed: {e}; "

                    except TimeoutException:
                        try:
                            ActionChains(driver).send_keys(Keys.ESCAPE).perform()
                        except Exception as e:
                            code = "error"
                            error_codes += f"Timeout: {e}; "

                    # Final timeout check before heavy operations
                    if check_remaining_time() or cancel_event.is_set():
                        error_codes += "Timeout before content processing; "
                        if driver:
                            self._cleanup_driver(driver)
                            driver_instance["driver"] = None
                        return {"code": code if code and code != "error" else "error", 
                                "bin_data": bin_data,
                                "request": dict_request, 
                                "final_url": final_url, 
                                "meta": meta, 
                                "error_codes": error_codes, 
                                "content_dict": content_dict}

                    if code != "error" and not cancel_event.is_set():
                        # Check timeout before heavy operations
                        if check_timeout(0.7, "before processing content") or cancel_event.is_set():
                            code = "error"
                        elif "pdf" in dict_request["content_type"]:
                            try:
                                # Use a timeout for PDF download
                                MAX_PDF_TIME = min(30, timeout * 0.2)
                                pdf_start = time.time()
                                
                                def get_pdf_data():
                                    if cancel_event.is_set():
                                        return None
                                    return self.get_pdf_with_fallback(url, timeout=MAX_PDF_TIME)
                                
                                with NonBlockingExecutor(max_workers=1) as pdf_executor:
                                    pdf_future = pdf_executor.submit(get_pdf_data)
                                    try:
                                        bin_data = pdf_future.result(timeout=MAX_PDF_TIME)
                                        if bin_data:
                                            code = "pdf"
                                        else:
                                            # Even if the direct PDF download failed, we might have 
                                            # useful content in the driver already
                                            page_source = driver.page_source
                                            if page_source and len(page_source) > 1000:
                                                # Check if this might be PDF content that was rendered in the browser
                                                if "pdf" in page_source.lower()[:1000] or "adobe" in page_source.lower()[:1000]:
                                                    rat_log.error("PDF download failed but PDF might be embedded in page. Processing as HTML.")
                                                    code = page_source
                                                    dict_request["content_type"] = "html"
                                                    error_codes += "PDF download failed but processing embedded PDF as HTML; "
                                                else:
                                                    code = "error"
                                                    error_codes += "PDF download returned empty data; "
                                            else:
                                                code = "error"
                                                error_codes += "PDF download returned empty data; "
                                    except Exception as e:
                                        error_codes += f"PDF download timeout after {time.time() - pdf_start:.2f}s: {str(e)}; "
                                        
                                        # Try alternative approach - some PDFs can be viewed in the browser directly
                                        try:
                                            page_source = driver.page_source
                                            if page_source and len(page_source) > 1000:
                                                code = page_source
                                                dict_request["content_type"] = "html"
                                                error_codes += "Using browser-rendered PDF content as fallback; "
                                            else:
                                                code = "error"
                                        except:
                                            code = "error"
                                        
                            except Exception as e:
                                code = "error"
                                error_codes += f"PDF download failed: {e}; "
                        else:
                            try:
                                # Calculate safe wait time based on remaining time
                                remaining_time = timeout - (time.time() - start_time)
                                safe_wait_time = min(sources_cnf.get('wait_time', 3), remaining_time * 0.05)
                                
                                if remaining_time > 10 and not cancel_event.is_set():  # Only wait if we have enough time
                                    time.sleep(safe_wait_time)
                                
                                # Only take screenshot if we have enough time
                                if check_timeout(0.8, "before screenshot") or cancel_event.is_set():
                                    code = "error"
                                else:
                                    # Use a timeout for screenshot
                                    # long pages (e.g. en.wikipedia.org, 10,000 px) need more than 45 s
                                    MAX_SCREENSHOT_TIME = min(90, timeout * 0.25)
                                    screenshot_start = time.time()
                                    
                                    def take_screenshot_with_timeout():
                                        if cancel_event.is_set():
                                            return None
                                        return self.take_screenshot(driver)
                                    
                                    with NonBlockingExecutor(max_workers=1) as screenshot_executor:
                                        screenshot_future = screenshot_executor.submit(take_screenshot_with_timeout)
                                        try:
                                            bin_data = screenshot_future.result(timeout=MAX_SCREENSHOT_TIME)
                                            if bin_data:
                                                code = code
                                                dict_request["content_type"] = "html"
                                            else:
                                                error_codes += "Screenshot returned empty data; "
                                                # Still try to encode the code even if screenshot fails
                                                try:
                                                    code = code
                                                    dict_request["content_type"] = "html"
                                                except:
                                                    code = "error"
                                        except Exception as e:
                                            # no "timeout" in the text: the HTML is kept and the page saved as
                                            # partial (offered for recapture), not failed and tried again.
                                            # Before, every error was reported as "took too long" with the time it
                                            # ran (a page of study 29: "10 s", the limit was 75 s) and a lost
                                            # browser window was not recognised, so the page was not loaded again
                                            elapsed = time.time() - screenshot_start
                                            if isinstance(e, FutureTimeoutError):
                                                error_codes += (f"Screenshot took too long (limit {MAX_SCREENSHOT_TIME:.0f} s); "
                                                                f"HTML kept without a screenshot; ")
                                            else:
                                                error_codes += (f"Screenshot failed after {elapsed:.0f} s: "
                                                                f"{screenshot_error_text(e)}; HTML kept without a screenshot; ")
                                            # Still try to encode the code even if screenshot fails
                                            try:
                                                code = code
                                                dict_request["content_type"] = "html"
                                            except:
                                                code = "error"
                                                bin_data = "error"
                                    
                            except Exception as e:
                                code = "error"
                                error_codes += f"Screenshot / HTML failed: {e}; "
                    else:
                        code = "error"
                        error_codes += f"Invalid page content; "
                else:
                    # Even with wrong status code, check if we have valuable content
                    try:
                        page_source = driver.page_source
                        is_valid, message = self._evaluate_content_quality(code, page_source, url, dict_request)
                        
                        # Store the original status code - never modify it unless it's explicitly 200
                        original_status = dict_request.get('status_code', -1)
                        
                        if is_valid == 1:  # Content quality is good
                            # Take a screenshot here before encoding the content
                            try:
                                if not bin_data:  # Only if we don't already have a screenshot
                                    screenshot_start = time.time()
                                    MAX_SCREENSHOT_TIME = min(20, timeout * 0.15)
                                    
                                    def take_screenshot_with_timeout():
                                        if cancel_event.is_set():
                                            return None
                                        return self.take_screenshot(driver)
                                    
                                    with NonBlockingExecutor(max_workers=1) as screenshot_executor:
                                        screenshot_future = screenshot_executor.submit(take_screenshot_with_timeout)
                                        bin_data = screenshot_future.result(timeout=MAX_SCREENSHOT_TIME)
                                        if not bin_data:
                                            error_codes += "Failed to take screenshot for recovered content; "
                            except Exception as e:
                                error_codes += f"Screenshot attempt for recovered content failed: {str(e)}; "
                            
                            # Now encode the content
                            code = page_source
                            dict_request["content_type"] = "html"
                            
                            # Only preserve status_code=200 if that's what the server actually returned
                            # For all other codes, add a flag but don't modify the status code
                            if original_status == 200:
                                # Status code is already 200, no need to change
                                error_codes += f"{message}; "
                            else:
                                # For error status codes, add content_found flag but KEEP the original status
                                dict_request["content_found"] = True
                                error_codes += f"Content found despite status code {original_status}: {message}; "
                                # Do NOT set status_code to 200 here
                        else:
                            code = "error"
                            error_codes += f"Status code {dict_request['status_code']} with insufficient content: {message}; "
                    except Exception as e:
                        code = "error"
                        error_codes += f"Content evaluation failed: {str(e)}; "


            except Exception as e:
                error_codes += f"Content processing failed: {e}; "
                code = "error"
            finally:
                # Always clean up the driver at the end of processing
                if driver:
                    self._cleanup_driver(driver)
                    driver_instance["driver"] = None

        except Exception as e:
            error_codes += f"Content processing failed: {e}; "
            code = "error"
        finally:
            # Always clean up the driver at the end of processing
            if driver_instance["driver"]:
                self._cleanup_driver(driver_instance["driver"])
                driver_instance["driver"] = None
            
            # Signal watchdog to stop
            cancel_event.set()
            
            # Wait for watchdog thread to finish (with timeout)
            watchdog_thread.join(2.0)

        # Final check if we've exceeded our time limit
        elapsed_time = time.time() - start_time
        if elapsed_time > timeout:
            error_codes += f"Process exceeded the timeout limit of {timeout} seconds (took {elapsed_time:.2f}s); "
            code = "error"

        rat_log.debug(f"Status of 'code': {'content found' if code and code != 'error' else 'empty or error'}")
        rat_log.debug(f"Length of 'bin_data': {len(bin_data) if bin_data and bin_data != 'error' else 0} Bytes")
        rat_log.debug(f"Content-Type: {dict_request.get('content_type')}")

        blocked = detect_block_page(code if isinstance(code, str) else None, dict_request.get("status_code"))
        blank = False
        if blocked:
            # an anti-bot page is not the website: do not archive it
            error_codes += f"Blocked by anti-bot page ({blocked}); page not archived; "
            code, bin_data = "error", "error"
            dict_request["content_type"] = "error"
            file_path = None
        else:
            if is_blank_screenshot(bin_data if isinstance(bin_data, (bytes, bytearray)) else None):
                # the page stayed white also on the second picture: keep the HTML, drop the screenshot; the page
                # counts as partial and is offered for recapture at once (no further attempts)
                blank = True
                bin_data = b""      # no screenshot (len() still works for the result)
                error_codes += "Blank screenshot (the page was not drawn); HTML kept, screenshot dropped; "
            file_path = self.upload_to_storage(code, bin_data, dict_request.get("content_type"))

        status = "failed"
        if file_path and code != "error":
            # HTML without a screenshot (blank, or the screenshot took too long): partial, offered for recapture
            no_shot = not (isinstance(bin_data, (bytes, bytearray)) and len(bin_data) > 0)
            status = "partial" if (blank or no_shot) else "complete"
        result_dict = {
            "blocked": blocked,
            "blank_screenshot": blank,
            "capture": {"method": "browser", "status": status},
            "file_path": file_path,
            "code": len(code), 
            "bin_data": len(bin_data),
            "request": dict_request,
            "final_url": final_url,
            "meta": meta,
            "error_codes": error_codes,
            "content_dict": content_dict
        }
        return result_dict