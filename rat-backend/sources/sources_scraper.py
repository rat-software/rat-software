"""
Main application for scraping sources using the results table in the database.

This script acts as a standalone worker that queries the database for URLs pending 
scraping, utilizes proxies based on country configurations, fetches the raw HTML and 
screenshots via the storage server, and updates the database with the results.
"""

# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("sources")
from rat_net import server_side_url, mask_credentials  # 127.0.0.1 instead of localhost (Windows IPv6 delay)


# Load custom internal libraries
from libs.lib_logger import *
from libs.lib_db import *
from libs.lib_sources import *
from libs.lib_helper import *
from libs.lib_proxy_checker import check_proxy, get_working_proxy, get_proxy_for_scraping
from libs import lib_redirects

# Load standard Python libraries
from datetime import datetime
import json
import time
import threading
import logging
import concurrent.futures
import os
import inspect
import random
import csv
import sys

def run_with_timeout(fn, timeout, *args, **kwargs):
    """
    Run ``fn`` in a daemon thread and wait at most ``timeout`` seconds. Raises TimeoutError.
    Unlike ``with ThreadPoolExecutor()`` + ``future.result(timeout)``, a hanging call does not
    keep the caller waiting (leaving the ``with`` block joined the hanging thread) and does not
    keep the process alive at exit.
    """
    box = {}

    def target():
        try:
            box['result'] = fn(*args, **kwargs)
        except BaseException as e:  # noqa: BLE001 - handed to the caller
            box['error'] = e

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError(f"timed out after {timeout}s")
    if 'error' in box:
        raise box['error']
    return box.get('result')


def capture_failed(result):
    """Same rule the scraper uses to mark a source as failed (an anti-bot page counts as failed)."""
    request = result.get('request') or {}
    return (request.get('status_code') != 200 or request.get('content_type') == 'error'
            or not result.get('file_path') or bool(result.get('blocked')))


def capture_ok(result):
    """True if a capture can be shown to participants (same rules as the main capture)."""
    error_code = str(result.get('error_codes') or '').lower()
    browser_trouble = (any(i in error_code for i in ("timeout", "timed out", "partial content")) or
                       any(i in error_code for i in ("invalid session id", "content processing failed", "webdriverexception",
                                                     "sessionnotcreated", "chrome not reachable")))
    if (result.get('capture') or {}).get('method') == 'http':
        browser_trouble = False
    request = result.get('request') or {}
    return (request.get('status_code', -1) == 200 and request.get('content_type', 'error') != 'error'
            and result.get('file_path') is not None and not result.get('blocked') and not browser_trouble)


def error_result(url, message):
    """Result of a failed scrape, same structure as a successful one."""
    return {
        "file_path": None,
        "request": {"content_type": "error", "status_code": -1},
        "final_url": url,
        "meta": {"ip": "-1", "main": url},
        "error_codes": mask_credentials(message),
        "content_dict": {"": ""},
    }


class SourcesScraper:
    """
    A class to scrape and process source URLs from a database.

    Attributes:
        get_sources (list): List of sources to be scraped, including their IDs, URLs, and country codes.
        job_server (str): The identifier of the server executing this job.
        db (object): Database manager object for querying and updating source information.
        logger (object): Logger object for tracking operations, errors, and progress.
        sources (object): Sources object for handling source-related network and scraping operations.
        country (str): The default country origin configured for this scraping job.
    """    

    def __init__(self, get_sources: list, job_server: str, db: object, logger: object, sources: object, country: str):
        """
        Initializes the SourcesScraper object with the provided configuration and database context.

        Args:
            get_sources (list): List of tuples containing source data to process.
            job_server (str): Identifier of the current job server.
            db (object): Instantiated database connection object.
            logger (object): Instantiated logger object.
            sources (object): Instantiated sources processing object.
            country (str): Default proxy country configuration.

        Returns:
            None
        """
        self.get_sources = get_sources
        self.job_server = job_server
        self.db = db
        self.logger = logger
        self.sources = sources
        self.country = country



    def scrape_url(self, url, proxy, country_code, timeout=450, is_image_task=False, device='desktop'):
        """
        Scrape one URL within ``timeout`` seconds and return the result dict (each call gets its
        own result; before, a global variable was shared, so a scrape that finished late could
        overwrite the result of the next URL).
        """
        start_time = time.time()
        rat_log.info(f"Starting download: {url[:80]}... (Is image: {is_image_task})")
        try:
            if is_image_task:
                result = run_with_timeout(self.sources.save_image_robust, 35, url, proxy, timeout=30)
            else:
                result = run_with_timeout(self.sources.save_code, timeout, url, proxy, country_code, device=device)
            rat_log.info(f"Download finished ({time.time() - start_time:.2f}s): {url[:80]}...")
        except TimeoutError:
            rat_log.error(f"TIMEOUT: {url[:80]}...")
            result = error_result(url, f"Scraping timed out after {timeout}s for URL: {url}")
        except Exception as e:
            rat_log.error(f"ERROR: Error during scraping: {mask_credentials(str(e))}")
            result = error_result(url, f"Error during scraping: {str(e)}")
        if result is None:
            rat_log.error(f"No result returned for {url} - creating default error result")
            result = error_result(url, "Critical worker error")
        if not is_image_task and capture_failed(result):
            # Fallback: a simple HTTP request often still gives the HTML (no screenshot)
            try:
                fallback = run_with_timeout(self.sources.fetch_http_fallback, 40, url, proxy, device=device)
            except Exception as e:
                rat_log.info(f"HTTP fallback not possible for {url[:80]}: {mask_credentials(str(e))}")
                fallback = None
            if fallback:
                rat_log.info(f"Partial capture by HTTP request for {url[:80]}")
                fallback["error_codes"] += f"browser: {result.get('error_codes', '')}"[:500]
                fallback["blocked_in_browser"] = result.get("blocked")
                return fallback
        return result

    def capture_mobile_copy(self, result_id, url, proxy, country_proxy, country_code, device='mobile'):
        """
        Studies that save both versions (study.page_device 'both'): after the main capture (the version of the
        device the result was found with), save the page once more for the other device and link it to the result
        (column source_mobile, the second capture). A failed second capture does not change the result:
        participants then see the main capture.
        """
        existing = self.db.get_source_check(url, country_proxy, device)
        if existing:
            self.db.set_source_mobile(result_id, existing)
            return True
        created_at = datetime.now()
        source_id = self.db.insert_source(url, 2, created_at, self.job_server, country_proxy, device)[0]
        result = self.scrape_url(url, proxy, country_code, 300, False, device=device)
        ok = capture_ok(result)
        request = result.get('request') or {}
        try:
            content_dict = str(result.get('content_dict', {"": ""}))
        except Exception:
            content_dict = "{'': ''}"
        self.db.update_source(source_id, result.get('file_path'), 1 if ok else -1, request.get('content_type', 'error'),
                              result.get('error_codes', ''), request.get('status_code', -1), datetime.now(), content_dict)
        capture = result.get('capture') or {}
        status = capture.get('status', 'complete') if ok else ('blocked' if result.get('blocked') else 'failed')
        self.db.update_source_capture(source_id, capture.get('method', 'browser'), status)
        self.db.set_source_mobile(result_id, source_id)
        rat_log.info(f"{'Phone' if device == 'mobile' else 'Desktop'} copy {'saved' if ok else 'failed'} for {result_id}: {url[:80]}")
        return ok

    def scrape(self):
        """
        Main execution loop that scrapes URLs and updates the database with source code and metadata.

        This method iterates through the assigned list of sources, deduplicates matching targets, 
        assigns appropriate proxies, and spawns managed threads to fetch the web contents. 
        It strictly enforces timeouts and updates the central database with success/failure states.

        Args:
            None

        Returns:
            None
        """

        # Iterate over all sources assigned to this scraper instance
        claimed_at = getattr(self.db, 'claimed_at', None)
        for source_to_scrape in self.get_sources:
            # Unpack database row
            result_id = source_to_scrape[0] 
            url = source_to_scrape[1] 
            country_proxy = source_to_scrape[2] 
            country_code = source_to_scrape[3]
            # which version(s) to save, from the study setting and the device of the search (lib_db.get_sources):
            # desktop / mobile / mixed (desktop, then a phone copy) / mixed-mobile (phone, then a desktop copy)
            study_device = source_to_scrape[4] if len(source_to_scrape) > 4 else 'desktop'
            device = 'mobile' if study_device in ('mobile', 'mixed-mobile') else 'desktop'
            primary_ok = False

            is_image_task = isinstance(result_id, str) and result_id.startswith('result_image:') 
            
            # --- NEW: FAST FAIL FOR INVALID URLS ---
            # If the URL doesn't even start with http or https, it's impossible to scrape.
            safe_url = str(url).strip() if url else ""
            # a web address needs a host with a dot: "https://null/" (a missing link written as text) is none
            from urllib.parse import urlparse as _urlparse
            try:
                _host = _urlparse(safe_url).hostname or ''
            except ValueError:
                _host = ''
            if not safe_url.startswith(('http://', 'https://')) or '.' not in _host:
                msg = f"FAST FAIL: Invalid URL format (no web address): {safe_url[:80]}..."
                rat_log.warning(f"🛑 {msg}")
                
                # Instantly mark as permanently dead (progress = -1, counter = 3)
                created_at = datetime.now()
                self.db.update_result_source_result(result_id, -1, 3, created_at, self.job_server)
                continue  # Skip all the heavy scraping logic and jump to the next URL!
            # ---------------------------------------

            # The item may have been given back to the queue (and taken by another scraper) while
            # this batch was waiting: then it is not ours any more. This also refreshes its
            # timestamp, the sign of life the reset job looks at.
            if claimed_at is not None and not self.db.start_item(result_id, claimed_at):
                rat_log.warning(f"Skipping {result_id}: no longer assigned to this scraper")
                continue

            # Older uploads may hold Google redirect links (/goto?url=...): save the target page instead of
            # whatever Google shows for the link (consent page, "Redirect notice"); see libs/lib_redirects.py
            if not is_image_task and lib_redirects.is_redirect_link(url):
                target = lib_redirects.resolve(url)
                if target != url:
                    rat_log.info(f"Redirect link resolved: {url[:60]}... -> {target[:100]}")
                    url = target
                else:
                    rat_log.info(f"Redirect link could not be resolved, the browser follows it: {url[:80]}...")

            base_main = url
            base_ip = "-1"
            try:
                # Attempt to extract base metadata (IP, base domain) before scraping
                base_meta = self.sources.get_result_meta(url)
                base_main = base_meta.get("main", url)
                base_ip = base_meta.get("ip", "-1")
                
                self.db.update_result(result_id, base_ip, base_main, url)
            except Exception as e:
                rat_log.error(f"Error during initial URL parsing for {url}: {e}")

            try:
                # Retrieve an appropriate proxy based on target country
                proxy, proxy_error = get_proxy_for_scraping(country_proxy, self.country)
            except Exception as e:
                proxy = None
                proxy_error = f"Proxy selection failed: {str(e)}"
                rat_log.error(f"Critical proxy error: {proxy_error}")
            
            if proxy_error:
                log = f"Proxy error for {country_proxy}: {proxy_error}"
                rat_log.info(log)
                         
            progress = 2 
            created_at = datetime.now() 
            content_dict = {"":""}
            counter = 1  
            source_id = None  
            
            # Prevent race conditions by checking if another job server picked this up
            if self.db.check_progress(url, result_id):
                msg = f"Skipping {url} (ID: {result_id}) - already in progress"
                rat_log.warning(f"⚠️ {msg}")
                continue
            else:
                try:
                    # Deduplication check: Has this exact URL already been scraped with this proxy setup?
                    source_id_check = self.db.get_source_check(url, country_proxy, device) 

                    if source_id_check:
                        rat_log.info(f"♻️ Deduplication: URL already scraped -> Mapping Source ID {source_id_check}")
                        log = str(source_id_check)+"_"+str(result_id)+"\t"+url+"\tupdate result"
                        rat_log.info(log)
                        
                        try:
                            counter = self.db.get_source_counter_result(result_id)
                        except Exception as e:
                            rat_log.error(f"Error getting counter for result {result_id}: {str(e)}")
                            counter = 1

                        # Link the existing scraped source data to the current search result ID
                        self.db.update_result_source(result_id, source_id_check, 1, counter, created_at, self.job_server)
                        primary_ok = True

                        try:
                            if self.db.get_result_content(source_id_check):
                                rc = self.db.get_result_content(source_id_check)
                                ip = rc[0]
                                main = rc[1]
                                final_url = rc[2]

                                if not(final_url) or len(final_url) == 0:
                                    final_url = url

                                self.db.update_result(result_id, ip, main, final_url)
                        except Exception as e:
                            rat_log.error(f"Error updating duplicate content for {result_id}: {str(e)}")

                    else:
                        # Handle new source insertion
                        if self.db.get_source_check_by_result_id(result_id):
                            if self.db.get_result_source_source(result_id):
                                source_id = self.db.get_result_source_source(result_id)
                                counter = self.db.get_source_counter_result(result_id)
                            else:
                                source_id = self.db.insert_source(url, progress, created_at, self.job_server, country_proxy, device)
                                source_id = source_id[0]
                                counter = 1
                            created_at = datetime.now()
                            rat_log.info(f"New Source ID: {source_id}")
                            self.db.update_result_source(result_id, source_id, 2, counter, created_at, self.job_server)
                        else:
                            source_id = False

                        if source_id: 
                            try:
                                try:
                                    counter = self.db.get_source_counter_result(result_id)
                                except Exception as e:
                                    rat_log.error(f"Error getting counter for result {result_id}: {str(e)}")
                                    counter = 1
                                
                                # Abort early if the proxy is strictly required but missing
                                if country_proxy != self.country and country_proxy is not None and proxy is None:
                                    error_code = f"No working proxies available for {country_proxy}: {proxy_error}"
                                    progress = -1
                                    status_code = -1
                                    error = "error"
                                    log = f"{source_id}_{result_id}\t{url}\t{progress}\t{error_code}"
                                    rat_log.info(log)
                                    created_at = datetime.now()
                                    self.db.update_source(source_id, None, progress, error, error_code, status_code, created_at, content_dict)                                    
                                    self.db.update_result_source(result_id, source_id, progress, counter, created_at, self.job_server)
                                    continue

                                max_scrape_time = 450
                                result_dict = self.scrape_url(url, proxy, country_code, max_scrape_time, is_image_task, device=device)

                                file_path = result_dict.get('file_path')
                                content_type = result_dict.get('request', {}).get('content_type', "error") 
                                status_code = result_dict.get('request', {}).get('status_code', -1) 
                                final_url = result_dict.get('final_url', url) 
                                ip = result_dict.get('meta', {}).get('ip', "-1") 
                                main = result_dict.get('meta', {}).get('main', url) 
                                error_code = result_dict.get('error_codes', "") 
                                
                                # NEW: If the scraper crashes due to a timeout, it often simply returns 
                                # the raw URL as "main". We intercept this and use our clean base_main domain instead!
                                if main == url or main == final_url:
                                    main = base_main
                                if ip == "-1":
                                    ip = base_ip

                                if proxy_error:
                                    if error_code:
                                        error_code += "; " + proxy_error
                                    else:
                                        error_code = proxy_error
                                        
                                try:
                                    content_dict = str(result_dict.get('content_dict', {"":""}))
                                except:
                                    content_dict = {"":""}
                                    
                                timeout_indicators = ["timeout", "timed out", "partial content"]
                                has_timeout = any(indicator in error_code.lower() for indicator in timeout_indicators)

                                critical_errors = ["invalid session id", "content processing failed", "webdriverexception", "sessionnotcreated", "chrome not reachable"]
                                has_critical_error = any(indicator in error_code.lower() for indicator in critical_errors)
                                if (result_dict.get('capture') or {}).get('method') == 'http':
                                    # the browser failed (its error is kept in error_code), the HTTP fallback got the page
                                    has_timeout = has_critical_error = False

                                # Determine success or failure progress state based on payload integrity
                                if (status_code != 200 or 
                                    content_type == 'error' or 
                                    file_path is None or  
                                    bool(result_dict.get('blocked')) or
                                    has_timeout or
                                    has_critical_error): # NEW: Fails if Selenium crashed
                                    progress = -1
                                else:
                                    progress = 1

                                log_msg = f"Progress set to {progress} for {url}: status={status_code}, content_type={content_type}"
                                if progress == -1:
                                    reasons = []
                                    if status_code != 200:
                                        reasons.append(f"status_code is {status_code} (not 200)")
                                    if content_type == 'error':
                                        reasons.append("content_type is error")
                                    if has_timeout:
                                        reasons.append(f"timeout detected: '{error_code}'")
                                    if has_critical_error:
                                        reasons.append(f"critical selenium error detected") 
                                    
                                    log_msg += ", reasons: " + ", ".join(reasons)

                                if len(final_url) == 0:
                                    final_url = url

                                try:
                                    self.db.update_source(
                                            source_id, 
                                            file_path, 
                                            progress, 
                                            content_type, 
                                            error_code, 
                                            status_code, 
                                            created_at, 
                                            content_dict
                                        ) 
                                    created_at = datetime.now()
                                    if progress == -1 and result_dict.get('blocked'):
                                        # an anti-bot page: further attempts from this server rarely get through,
                                        # so the page is given up at once and offered for recapture (no 2 more tries)
                                        counter = 3
                                    self.db.update_result_source(result_id, source_id, progress, counter, created_at, self.job_server)
                                    capture = result_dict.get('capture') or {}
                                    if progress == 1:
                                        capture_status = capture.get('status', 'complete')
                                    else:
                                        capture_status = 'blocked' if result_dict.get('blocked') else 'failed'
                                    self.db.update_source_capture(source_id, capture.get('method', 'browser'), capture_status)
                                    primary_ok = progress == 1
                                    
                                    # The second update to the Result table, in case the URL/domain changed due to a website redirect
                                    self.db.update_result(result_id, ip, main, final_url)

                                except Exception as e:
                                    rat_log.error("Updating source table failed \t \t \t"+str(e))
                                    log = str(source_id)+"_"+str(result_id)+"\t"+url+"\t"+str(progress)+"\t"+error_code
                                    rat_log.info(log)

                                    proxy_info = f" (Proxy: {mask_credentials(proxy)})" if proxy else ""
                                    if proxy_error:
                                        proxy_info += f" Proxy issues: {proxy_error}"
                                    
                                    error_code = f"Source Controller scraping failed: {str(e)}{proxy_info}" 
                                    error = "error"
                                    progress = -1
                                    status_code = -1
                                    content_dict = "error"
                                    log = str(source_id)+"_"+str(result_id)+"\t"+url+"\t"+str(progress)+"\t"+error_code
                                    created_at = datetime.now()
                                    rat_log.info(log)
                                    self.db.update_source(source_id, None, progress, error, error_code, status_code, created_at, content_dict)
                                    self.db.update_result_source(result_id, source_id, progress, counter, created_at, self.job_server) 

                            except Exception as e:
                                try:
                                    counter = self.db.get_source_counter_result(result_id)
                                except:
                                    counter = 1
                                
                                proxy_info = f" (Proxy: {mask_credentials(proxy)})" if proxy else ""
                                if proxy_error:
                                    proxy_info += f" Proxy issues: {proxy_error}"
                                    
                                error_code = f"Final Source Controller scraping failed: {str(e)}{proxy_info}"
                                rat_log.error(f"❌ ERROR: {error_code}")
                                error = "error"
                                progress = -1
                                status_code = -1
                                log = str(source_id)+"_"+str(result_id)+"\t"+url+"\t"+str(progress)+"\t"+error_code
                                created_at = datetime.now() 
                                rat_log.info(log)
                                self.db.update_source(source_id, None, progress, error, error_code, status_code, created_at, content_dict)                                
                                self.db.update_result_source(result_id, source_id, progress, counter, created_at, self.job_server) 

                except Exception as e:
                    proxy_info = f" (Proxy: {mask_credentials(proxy)})" if proxy else ""
                    if proxy_error:
                        proxy_info += f" Proxy issues: {proxy_error}"
                        
                    error_code = f"Process failed Source Controller scraping failed: {str(e)}{proxy_info}" 
                    rat_log.error(f"❌ FATAL EXCEPTION: {error_code}")
                    error = "error"
                    progress = -1
                    status_code = -1
                    content_dict = "error"  
                    log = "Skipped Result:"+str(result_id)+"\t"+str(e)+"\t \t \t "
                    rat_log.info(log)
                    created_at = datetime.now() 
                    if source_id:  
                        self.db.update_source(source_id, None, progress, error, error_code, status_code, created_at, content_dict) 
                        self.db.update_result_source(result_id, source_id, progress, counter, created_at, self.job_server) 
                    else:
                        # BUGFIX for missing DB entry if generation crashes earlier
                        self.db.update_result_source_result(result_id, -1, counter, created_at)

            if primary_ok and study_device in ('mixed', 'mixed-mobile') and not is_image_task:
                other = 'desktop' if device == 'mobile' else 'mobile'
                try:
                    self.capture_mobile_copy(result_id, url, proxy, country_proxy, country_code, device=other)
                except Exception as e:
                    rat_log.error(f"{other.capitalize()} copy failed for {result_id}: {mask_credentials(str(e))}")

if __name__ == "__main__":
    """
    Main entry point for the source scraping script.
    
    This block performs environment setup, configuration loading, pre-flight server checks, 
    and instantiates the main application loops via ThreadPoolExecutors. It imposes a maximum 
    run time on the scraper execution to guarantee proper teardown.
    """
    import requests # Required for the Pre-Flight Check against the storage server

    # Ascertain absolute paths for configurations to avoid execution context issues
    currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
    parentdir = os.path.dirname(currentdir)

    path_db_cnf = currentdir+"/../config/config_db.ini"
    path_sources_cnf = currentdir+"/../config/config_sources.ini"
    rat_log.debug("%s", path_db_cnf)      # every run: only with debug logging

    helper = Helper()

    # Load parameters into dicts
    db_cnf = helper.file_to_dict(path_db_cnf)
    sources_cnf = helper.file_to_dict(path_sources_cnf)

    job_server = sources_cnf.get('job_server', 'unknown_server')
    refresh_time = sources_cnf.get('refresh_time', 48)
    country = sources_cnf.get('country', 'Germany')

    # Initialize logger early so we can log application aborts immediately
    logger = Logger()

    # =========================================================
    # PRE-FLIGHT CHECK: STORAGE SERVER
    # Verify the remote file storage server is actively responding
    # =========================================================
    storage_url = server_side_url(sources_cnf.get('storage-url'))
    
    if not storage_url:
        msg = "CRITICAL ERROR: 'storage-url' missing in config_sources.ini! Production scraping aborted."
        rat_log.info("%s", msg)
        sys.exit(1)
        
    try:
        # Extract the base URL (in case '/upload' was accidentally included in the config)
        base_url = storage_url.replace('/upload', '').rstrip('/')
        rat_log.debug(f"Pinging Storage Server at {base_url}...")
        
        # Short test call to the root route of the Flask server ("RAT Storage Service is running!")
        response = requests.get(base_url, timeout=10)
        if response.status_code != 200:
            raise Exception(f"Server returned status {response.status_code}")
        rat_log.debug("✅ Storage Server is online and ready.")
    except Exception as e:
        msg = f"CRITICAL ERROR: Storage Server at {base_url} is unreachable. Scraping aborted! ({e})"
        rat_log.warning("%s", msg)
        sys.exit(1)
    # =========================================================

    # Initialize the database connection wrapper
    try:
        db = DB(db_cnf, job_server, refresh_time, sources_cnf.get('save_pages_days', 14))
        if not db.check_db_connection():
            rat_log.warning("Could not establish database connection. Exiting...")
            sys.exit(1)
    except Exception as e:
        rat_log.error(f"Error initializing database connection: {str(e)}")
        sys.exit(1)

    sources = Sources()

    # Retrieve the batch of targets waiting in the queue
    try:
        get_sources = db.get_sources(job_server) 
        if not get_sources:
            rat_log.info("No sources to scrape found.")
            del logger
            del helper
            del db
            del sources
            sys.exit(0)
    except Exception as e:
        rat_log.error(f"Error getting sources: {str(e)}")
        del logger
        del helper
        del db
        del sources
        sys.exit(1)

    rat_log.info(f"Found URLs to scrape: {len(get_sources)}")

    # Establish an overarching runtime limit to ensure cron jobs do not overlap infinitely
    MAX_TOTAL_RUNTIME = 7200  
    start_time = time.time()

    # Pass the database, logger, and source target instances down to the controller class
    sources_scraper = SourcesScraper(get_sources, job_server, db, logger, sources, country) 
    
    timed_out = False
    try:
        # Overall runtime limit. The scraper runs in a daemon thread: when the limit is hit, this
        # process ends; unfinished items go back to the queue through the reset job.
        run_with_timeout(sources_scraper.scrape, MAX_TOTAL_RUNTIME)
    except TimeoutError:
        timed_out = True
        rat_log.info(f"Scraper exceeded maximum runtime of {MAX_TOTAL_RUNTIME}s")
    except Exception as e:
        rat_log.error(f"Scraper error: {str(e)}")

    # Log metrics
    runtime = time.time() - start_time
    rat_log.info(f"Total runtime: {runtime:.2f}s for {len(get_sources)} sources")

    # Orderly garbage collection
    del logger
    del helper
    del db
    try:
        del sources_scraper
    except:
        pass
    del sources

    # A worker thread may still hang in a browser call (after a timeout); it would keep the
    # process alive at exit and block the scheduler's slot. End the process explicitly.
    if timed_out:
        rat_log.warning("Ending the scraper process after the runtime limit")
    logging.shutdown()
    os._exit(0)
