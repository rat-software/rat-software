"""
DB

This class provides database operations for the application.

Attributes:
    db_cnf (dict): Dictionary for the database connection.
    job_server (str): Name of the job server.
    refresh_time (int): Hours for refreshing scraped sources.
"""

# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("sources")
from rat_net import mask_credentials  # no proxy passwords in error codes

# load required libs
import psycopg2
from psycopg2.extras import execute_values
from datetime import datetime

# Claiming work is serialized across all scraper processes and servers with this PostgreSQL
# advisory lock: two scrapers never take the same result.
CLAIM_LOCK_ID = 72417001
# A claimed item (progress 2) counts as stuck after this time without a sign of life. One item
# takes at most ~11 minutes (450 s scraping + safety margin), and the scraper refreshes the
# timestamp when it starts an item.
STUCK_AFTER_MINUTES = 15


class DB:
    """Database class"""
    db_cnf: dict
    """Dictionary for the database connection"""
    job_server: str
    """Name of the job server"""
    refresh_time: int
    """Hours to refresh scraped sources"""
    save_pages_days: int = 14
    """Pages of a result are saved only within this many days after the result was uploaded (setting
    "save_pages_days" in config_sources.ini). Later, the page may no longer show what the search showed;
    such results are marked as not saved ("expired") and can be recaptured with the extension."""

    def __init__(self, db_cnf: dict, job_server: str, refresh_time: int, save_pages_days: int = 14):
        self.db_cnf = db_cnf
        self.job_server = job_server
        self.refresh_time = refresh_time
        self.save_pages_days = max(1, int(save_pages_days or 14))


    def connect_to_db(self):
        """
        Connect to the database using psycopg2
        """
        conn = psycopg2.connect(**self.db_cnf)
        return conn
        
    def _parse_id(self, composite_id):
        """
        Splits Composite-IDs (e.g., 'result_ai_source:42' or 'result_image:15').
        """
        if isinstance(composite_id, str) and ':' in composite_id:
            fk_column, real_id = composite_id.split(':')
            return fk_column, int(real_id)
        # Fallback for old numeric IDs
        return 'result', int(composite_id)        

    def insert_result_source(self, result_id, progress, created_at, job_server):
        fk_column, real_id = self._parse_id(result_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if fk_column == 'result':
            cur.execute("INSERT INTO result_source (result, progress, created_at, job_server) VALUES (%s, %s, %s, %s);", (real_id, progress, created_at, job_server))
        elif fk_column == 'result_ai_source':
            cur.execute("UPDATE result_ai_source SET progress = %s, job_server = %s WHERE id = %s", (progress, job_server, real_id))
        elif fk_column == 'result_image':
            cur.execute("UPDATE result_image SET progress = %s, created_at = %s, job_server = %s WHERE id = %s", (progress, created_at, job_server, real_id))
            
        conn.commit()
        conn.close()

    def get_sources_pending(self, job_server):
        """
        Get all pending sources from ALL tables (progress = 2 or progress = -1)
        'progress = -1' is retried at once, 'progress = 2' only after STUCK_AFTER_MINUTES without a sign of life.
        CRITICAL FIX 1: Uses 'result' instead of 'id' for result_source to match composite ID logic!
        CRITICAL FIX 2: Removed job_server restriction so ANY active server can clean up dead jobs globally.
        """
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("""
            SELECT 'result:' || result AS composite_rs_id, source 
            FROM result_source 
            WHERE (
                (progress = 2 AND created_at < now() - make_interval(mins => %(stuck)s)) 
                OR progress = -1
            ) AND counter < 3
            
            UNION ALL
            
            SELECT 'result_ai_source:' || id AS composite_rs_id, source 
            FROM result_ai_source 
            WHERE (
                (progress = 2 AND created_at < now() - make_interval(mins => %(stuck)s)) 
                OR progress = -1
            ) AND counter < 3
            
            UNION ALL
            
            SELECT 'result_image:' || id AS composite_rs_id, source 
            FROM result_image 
            WHERE (
                (progress = 2 AND created_at < now() - make_interval(mins => %(stuck)s)) 
                OR progress = -1
            ) AND counter < 3
        """, {'stuck': STUCK_AFTER_MINUTES})
        
        sources_pending = cur.fetchall()
        conn.commit()
        conn.close()
        return sources_pending

    def update_sources_failed(self, job_server):
        """
        Get all finally failed sources (Counter >= 3) across ALL tables.
        CRITICAL FIX 1: Only touches progress 0 or 2. Protects progress 1 (Success) from being overwritten!
        CRITICAL FIX 2: Removed job_server restriction to allow global cleanup of dead servers.
        """
        from datetime import datetime, timedelta
        
        conn = self.connect_to_db()
        cur = conn.cursor()
        
        # same grace as for stuck items: an item in its last attempt may still be running
        threshold_time = datetime.now() - timedelta(minutes=STUCK_AFTER_MINUTES)
        
        try:
            cur.execute("SET lock_timeout = '10s';")
            
            cur.execute("""
                UPDATE result_source
                SET progress = -1
                WHERE counter >= 3 
                  AND progress IN (0, 2) 
                  AND created_at < %s;
            """, (threshold_time,))
            
            cur.execute("""
                UPDATE result_ai_source
                SET progress = -1
                WHERE counter >= 3 
                  AND progress IN (0, 2) 
                  AND created_at < %s;
            """, (threshold_time,))
            
            cur.execute("""
                UPDATE result_image
                SET progress = -1
                WHERE counter >= 3 
                  AND progress IN (0, 2) 
                  AND created_at < %s;
            """, (threshold_time,))
            
            conn.commit()
        except Exception as e:
            rat_log.error(f"Notice: Could not bulk-update failed sources. Details: {e}")
            conn.rollback()
        finally:
            conn.close()

    def expire_old_pending_sources(self):
        """
        Mark results whose page was not saved within save_pages_days after their upload as permanently
        failed (progress = -1, counter = 3, job_server 'expired_14_days' kept as the marker for "too old").
        The age counts from the upload of the result (result / result_ai / result_image .created_at),
        not from the creation of the study, so later uploads to an older study are still saved.
        Finished pages (progress = 1) are never touched.
        """
        days = self.save_pages_days
        conn = self.connect_to_db()
        cur = conn.cursor()
        
        try:
            cur.execute("SET lock_timeout = '10s';")
            
            # 1. Update AI Sources
            rat_log.info("Expiring unsaved AI sources older than %s days...", days)
            cur.execute("""
                UPDATE result_ai_source
                SET progress = -1, counter = 3, job_server = 'expired_14_days'
                FROM study s
                WHERE result_ai_source.study = s.id
                AND COALESCE((SELECT ra.created_at FROM result_ai ra WHERE ra.id = result_ai_source.result_ai),
                             s.created_at) < now() - %s * interval '1 day'
                AND (result_ai_source.progress IS NULL OR result_ai_source.progress IN (0, 2));
            """, (days,))
            
            # 2. Update Image Sources
            rat_log.info("Expiring unsaved images older than %s days...", days)
            cur.execute("""
                UPDATE result_image
                SET progress = -1, counter = 3, job_server = 'expired_14_days'
                FROM study s
                WHERE result_image.study = s.id
                AND COALESCE(result_image.created_at, s.created_at) < now() - %s * interval '1 day'
                AND (result_image.progress IS NULL OR result_image.progress IN (0, 2));
            """, (days,))
            
            # 3. Update Organic Sources
            rat_log.info("Expiring unsaved organic results older than %s days...", days)
            cur.execute("""
                UPDATE result_source
                SET progress = -1, counter = 3, job_server = 'expired_14_days'
                FROM result r
                JOIN study s ON r.study = s.id
                WHERE result_source.result = r.id
                AND s.live_link_mode = FALSE
                AND COALESCE(r.created_at, s.created_at) < now() - %s * interval '1 day'
                AND (result_source.progress IS NULL OR result_source.progress IN (0, 2));
            """, (days,))
            
            # 4. Insert dummy records for untouched Organic Sources
            rat_log.info("Marking never attempted organic results older than %s days...", days)
            cur.execute("""
                INSERT INTO result_source (result, progress, counter, created_at, job_server)
                SELECT r.id, -1, 3, now(), 'expired_14_days'
                FROM result r
                JOIN study s ON r.study = s.id
                LEFT JOIN result_source rs ON rs.result = r.id
                WHERE s.live_link_mode = FALSE
                AND COALESCE(r.created_at, s.created_at) < now() - %s * interval '1 day'
                AND rs.id IS NULL;
            """, (days,))
            
            conn.commit()
            rat_log.info("Expiration of unsaved results older than %s days complete.", days)
        except Exception as e:
            rat_log.error(f"❌ Error expiring old sources. Details: {e}")
            conn.rollback()
        finally:
            conn.close()

    def get_source_check(self, url, country, device='desktop', not_before=None, screenshot=False):
        """
        Read a scraped source by URL (same country and the same emulated device: desktop / mobile) that can be
        used for another result instead of saving the page again: saved less than refresh_time hours ago and,
        with ``not_before`` (when the result was uploaded, get_upload_time), not before that. So the same page
        in one upload (Google and Bing, several queries) is saved once, but a study repeated the next day gets
        pages of its own day instead of yesterday's (every saved page is younger than the upload of its result).
        With ``screenshot`` (the page is assessed by people) a page saved as HTML only is not used.
        """
        conn = DB.connect_to_db(self)
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        # IS NOT DISTINCT FROM: two empty countries count as the same (with "country = %s" a page without a
        # country never matched and the same URL was saved again and again, 4 times in a local test)
        # a page people assess needs a screenshot: a copy saved as HTML only is not used for it
        no_html_only = "and capture_status IS DISTINCT FROM 'partial' " if screenshot else ""
        cur.execute("SELECT id, created_at from source where progress = 1 and url=%s and country IS NOT DISTINCT FROM %s "
                    "and COALESCE(device, 'desktop') = %s " + no_html_only + "ORDER by created_at DESC", (url, country, device))
        conn.commit()
        sc = cur.fetchone()
        conn.close()

        if sc:
            timestamp = datetime.now()
            source_id = sc[0]
            created_at = sc[1]
            diff = timestamp - created_at
            diff_in_hours = diff.total_seconds() / 3600

            if diff_in_hours >= self.refresh_time:
                return False
            if not_before is not None and created_at < not_before:
                return False          # saved before this result was uploaded: a page of an earlier collection
            return source_id
        else:
            return False

    def get_upload_time(self, composite_id):
        """
        When a result was uploaded to its study, or None: organic results keep it in result.created_at, AI
        sources in the AI answer they belong to (their own created_at is the scraper's claim time). Images:
        None (their created_at is overwritten when the scraper takes them), so they keep the refresh_time rule.
        """
        fk_column, real_id = self._parse_id(composite_id)
        queries = {
            'result': "SELECT created_at FROM result WHERE id = %s",
            'result_ai_source': "SELECT ra.created_at FROM result_ai_source ras JOIN result_ai ra ON ra.id = ras.result_ai "
                                "WHERE ras.id = %s",
        }
        if fk_column not in queries:
            return None
        conn = self.connect_to_db()
        try:
            cur = conn.cursor()
            cur.execute(queries[fk_column], (real_id,))
            row = cur.fetchone()
            conn.commit()
            return row[0] if row else None
        finally:
            conn.close()

    def get_source_check_by_result_id(self, result_id):
        fk_column, real_id = self._parse_id(result_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if fk_column == 'result':
            cur.execute("SELECT id from result_source where result = %s AND progress = 2", (real_id,))
        elif fk_column == 'result_ai_source':
            cur.execute("SELECT id from result_ai_source where id = %s AND progress = 2", (real_id,))
        elif fk_column == 'result_image':
            cur.execute("SELECT id from result_image where id = %s AND progress = 2", (real_id,))
            
        scr = cur.fetchone()
        conn.commit()
        conn.close()
        return scr

    def get_result_content(self, source_id):
        """
        Get content from an existing result to copy its content to a source with the same URL
        """
        conn = DB.connect_to_db(self)
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("SELECT result.ip, result.main, result.final_url from result, result_source where result.id = result_source.result and result_source.source =%s",(source_id,))
        conn.commit()
        rc = cur.fetchone()
        conn.close()
        return rc

    def insert_source(self, url, progress, created_at, job_server, country, device='desktop'):
        """
        Insert a new source to the database (device: the emulated device, desktop / mobile)
        """
        conn = DB.connect_to_db(self)
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("INSERT INTO source (url, progress, created_at, job_server, country, device) "
                    "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id;", (url, progress, created_at, job_server, country, device))
        lastrowid = cur.fetchone()
        conn.commit()
        conn.close()
        return lastrowid

    def check_progress(self, url, result_id):
        fk_column, real_id = self._parse_id(result_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if fk_column == 'result':
            cur.execute("SELECT result_source.id FROM result_source, source WHERE result_source.source = source.id AND source.url = %s AND source.progress = 2 AND result_source.result = %s", (url, real_id))
        elif fk_column == 'result_ai_source':
            cur.execute("SELECT result_ai_source.id FROM result_ai_source, source WHERE result_ai_source.source = source.id AND source.url = %s AND source.progress = 2 AND result_ai_source.id = %s", (url, real_id))
        elif fk_column == 'result_image':
            cur.execute("SELECT result_image.id FROM result_image, source WHERE result_image.source = source.id AND source.url = %s AND source.progress = 2 AND result_image.id = %s", (url, real_id))
            
        check_progress = cur.fetchall()
        conn.commit()
        conn.close()
        return bool(check_progress)

    def update_source(self, source_id, file_path, progress, content_type, error_code, status_code, created_at, content_dict):
        error_code = mask_credentials(error_code)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        sql = """
            UPDATE source 
            SET file_path=%s, progress=%s, content_type=%s, 
                error_code=%s, status_code=%s, created_at=%s, 
                content_dict=%s 
            WHERE id = %s
        """
        cur.execute(sql, (file_path, progress, content_type, error_code, status_code, created_at, content_dict, source_id))
        conn.commit()
        conn.close()

    def update_source_capture(self, source_id, method, status):
        """
        How a source was captured: method 'browser' | 'http' | 'extension', status 'complete'
        (HTML + screenshot) | 'partial' (HTML only) | 'blocked' (anti-bot page) | 'failed'.
        """
        conn = self.connect_to_db()
        cur = conn.cursor()
        try:
            cur.execute("UPDATE source SET capture_method = %s, capture_status = %s WHERE id = %s",
                        (method, status, source_id))
            conn.commit()
        except psycopg2.Error as e:
            # e.g. database not migrated yet (frontend migration 0008): never fail the scrape for this
            conn.rollback()
            rat_log.warning(f"Could not record the capture of source {source_id}: {e}")
        finally:
            conn.close()


    def replace_source_bin(self, source_id, bin):
        """
        Update source content when scraping job is done
        """
        conn = DB.connect_to_db(self)
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("Update source SET bin=%s WHERE id = %s", (bin, source_id))
        conn.commit()
        conn.close()

    def update_result(self, result_id, ip, main, final_url):
        fk_column, real_id = self._parse_id(result_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if fk_column == 'result':
            cur.execute("UPDATE result SET ip=%s, main=%s, final_url=%s WHERE id=%s", (ip, main, final_url, real_id))
        elif fk_column == 'result_ai_source':
            cur.execute("UPDATE result_ai_source SET ip=%s, main=%s, final_url=%s WHERE id=%s", (ip, main, final_url, real_id))
        elif fk_column == 'result_image':
            pass # Image results have no redirect/IP/main
            
        conn.commit()
        conn.close()

    def get_source_counter_result(self, result_id):
        fk_column, real_id = self._parse_id(result_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if fk_column == 'result':
            cur.execute("SELECT counter FROM result_source WHERE result = %s", (real_id,))
        elif fk_column == 'result_ai_source':
            cur.execute("SELECT counter FROM result_ai_source WHERE id = %s", (real_id,))
        elif fk_column == 'result_image':
            cur.execute("SELECT counter FROM result_image WHERE id = %s", (real_id,))
            
        counter = cur.fetchall()
        conn.commit()
        conn.close()
        return counter[0][0] if counter else 0

    def update_result_source(self, result_id, source_id, progress, counter, created_at, job_server):
        fk_column, real_id = self._parse_id(result_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if fk_column == 'result':
            cur.execute("UPDATE result_source SET source=%s, progress=%s, counter=%s, created_at=%s, job_server=%s WHERE result=%s", (source_id, progress, counter, created_at, job_server, real_id))
        elif fk_column == 'result_ai_source':
            cur.execute("UPDATE result_ai_source SET source=%s, progress=%s, counter=%s, created_at=%s, job_server=%s WHERE id=%s", (source_id, progress, counter, created_at, job_server, real_id))
        elif fk_column == 'result_image':
            cur.execute("UPDATE result_image SET source=%s, progress=%s, counter=%s, created_at=%s, job_server=%s WHERE id=%s", (source_id, progress, counter, created_at, job_server, real_id))
            
        conn.commit()
        conn.close()

    def update_result_source_result(self, result_id, progress, counter, created_at, job_server=None):
        """
        Accepts optional 'job_server' to save the server name when locking!
        """
        fk_column, real_id = self._parse_id(result_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if job_server is not None:
            if fk_column == 'result':
                cur.execute("UPDATE result_source SET progress = %s, counter = %s, created_at = %s, job_server = %s WHERE result = %s", (progress, counter, created_at, job_server, real_id))
            elif fk_column == 'result_ai_source':
                cur.execute("UPDATE result_ai_source SET progress = %s, counter = %s, created_at = %s, job_server = %s WHERE id = %s", (progress, counter, created_at, job_server, real_id))
            elif fk_column == 'result_image':
                cur.execute("UPDATE result_image SET progress = %s, counter = %s, created_at = %s, job_server = %s WHERE id = %s", (progress, counter, created_at, job_server, real_id))
        else:
            if fk_column == 'result':
                cur.execute("UPDATE result_source SET progress = %s, counter = %s, created_at = %s WHERE result = %s", (progress, counter, created_at, real_id))
            elif fk_column == 'result_ai_source':
                cur.execute("UPDATE result_ai_source SET progress = %s, counter = %s, created_at = %s WHERE id = %s", (progress, counter, created_at, real_id))
            elif fk_column == 'result_image':
                cur.execute("UPDATE result_image SET progress = %s, counter = %s, created_at = %s WHERE id = %s", (progress, counter, created_at, real_id))
            
        conn.commit()
        conn.close()

    def delete_source_pending(self, source_id, progress, created_at):
        """
        Delete pending sources
        """
        conn = DB.connect_to_db(self)
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        # a source that was scraped successfully (progress 1) may be shared by other results: keep it
        cur.execute("UPDATE source SET progress = %s, created_at = %s WHERE id = %s AND progress IS DISTINCT FROM 1",
                    (progress, created_at, source_id))
        conn.commit()
        conn.close()

    def reset_result_source(self, progress, counter, created_at, source_id):
        """
        Reset a source in all result tables.
        """
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        created_at = datetime.now()
        
        cur.execute("UPDATE result_source SET progress = %s, counter = %s, created_at = %s WHERE source = %s", 
                    (progress, counter, created_at, source_id))
        cur.execute("UPDATE result_ai_source SET progress = %s, counter = %s, created_at = %s WHERE source = %s", 
                    (progress, counter, created_at, source_id))
        cur.execute("UPDATE result_image SET progress = %s, counter = %s, created_at = %s WHERE source = %s", 
                    (progress, counter, created_at, source_id))
                    
        conn.commit()
        conn.close()

    def delete_result_source_pending(self, composite_id):
        """
        Delete pending sources from the correct table based on composite_id.
        """
        fk_column, real_id = self._parse_id(composite_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if fk_column == 'result':
            cur.execute("DELETE FROM result_source WHERE id = %s", (real_id,))
        elif fk_column == 'result_ai_source':
            cur.execute("DELETE FROM result_ai_source WHERE id = %s", (real_id,))
        elif fk_column == 'result_image':
            cur.execute("DELETE FROM result_image WHERE id = %s", (real_id,))
            
        conn.commit()
        conn.close()

    def reset(self, job_server, before=None):
        """
        Give the items this server had claimed and not finished back to the queue (other servers' running items
        are left alone). Called when the sources controller stops, and when the backend starts with
        before = its start time: a scraper that was ended without stopping (window closed, restart) leaves its
        items claimed, and they would wait STUCK_AFTER_MINUTES; items claimed after the start are not touched.
        Returns the number of items given back.
        """
        conn = self.connect_to_db()
        cur = conn.cursor()
        now = datetime.now()
        older = " AND created_at < %s" if before else ""
        extra = (before,) if before else ()
        released = 0
        try:
            for table in ('result_source', 'result_ai_source', 'result_image'):
                cur.execute(f"""
                    UPDATE source SET progress = 0, created_at = %s
                    WHERE progress = 2 AND id IN (SELECT source FROM {table}
                                                  WHERE progress = 2 AND job_server = %s{older})""",
                            (now, job_server) + extra)
                cur.execute(f"UPDATE {table} SET progress = 0, created_at = %s WHERE progress = 2 AND job_server = %s{older}",
                            (now, job_server) + extra)
                released += max(cur.rowcount, 0)
            conn.commit()
            return released
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_result_source(self, result_id):
        fk_column, real_id = self._parse_id(result_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if fk_column == 'result':
            cur.execute("SELECT id from result_source where result = %s", (real_id,))
        elif fk_column == 'result_ai_source':
            cur.execute("SELECT id from result_ai_source where id = %s", (real_id,))
        elif fk_column == 'result_image':
            cur.execute("SELECT id from result_image where id = %s", (real_id,))
            
        scr = cur.fetchone()
        conn.commit()
        conn.close()
        return scr

    def get_result_source_source(self, result_id):
        fk_column, real_id = self._parse_id(result_id)
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        if fk_column == 'result':
            cur.execute("SELECT source from result_source where result = %s", (real_id,))
        elif fk_column == 'result_ai_source':
            cur.execute("SELECT source from result_ai_source where id = %s", (real_id,))
        elif fk_column == 'result_image':
            cur.execute("SELECT source from result_image where id = %s", (real_id,))
            
        scr = cur.fetchone()
        conn.commit()
        conn.close()
        return scr[0] if scr else None

    def get_sources(self, job_server):
        conn = self.connect_to_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        sql = """
            WITH RankedSources AS (
                -- 1. Organic results
                SELECT 
                    'result:' || r.id AS composite_id, r.url, c.name AS country_name, c.code,
                    COALESCE(r.device, 'desktop') AS device, s.created_at as study_date,
                    ROW_NUMBER() OVER(PARTITION BY r.study ORDER BY r.id ASC) as rank_within_study,
                    -- people assess the page: it needs a screenshot (a copy without one is not reused)
                    (',' || lower(replace(COALESCE(s.assessable_result_types_text, ''), ' ', '')) || ',' LIKE '%%,organic,%%') AS screenshot
                FROM result r 
                JOIN study s ON r.study = s.id 
                LEFT JOIN country c ON r.country = c.id 
                LEFT JOIN result_source rs ON rs.result = r.id
                WHERE (rs.id IS NULL OR (rs.progress = 0 AND rs.counter < 3))
                AND s.live_link_mode = FALSE
                AND (',' || lower(replace(COALESCE(s.assessable_result_types_text, ''), ' ', '')) || ',' LIKE '%%,organic,%%'
                     OR EXISTS (SELECT 1 FROM classifier_study cs JOIN classifier_resulttype cr ON cr.classifier = cs.classifier
                                JOIN resulttype rt ON rt.id = cr.resulttype
                                WHERE cs.study = s.id AND lower(rt.name) = 'organic'))
                AND COALESCE(r.created_at, s.created_at) >= now() - %(days)s * INTERVAL '1 day'
                
                UNION ALL
                
                -- 2. AI Sources
                SELECT 
                    'result_ai_source:' || ras.id AS composite_id, ras.url, c.name AS country_name, c.code,
                    COALESCE(ras.device, 'desktop') AS device, s.created_at as study_date,
                    ROW_NUMBER() OVER(PARTITION BY ras.study ORDER BY ras.id ASC) as rank_within_study,
                    (',' || lower(replace(COALESCE(s.assessable_result_types_text, ''), ' ', '')) || ',' LIKE '%%,ai_source,%%') AS screenshot
                FROM result_ai_source ras
                JOIN study s ON ras.study = s.id
                LEFT JOIN result_ai ra ON ra.id = ras.result_ai
                LEFT JOIN country c ON ras.country = c.id
                WHERE (ras.progress IS NULL OR (ras.progress = 0 AND ras.counter < 3))
                AND s.live_link_mode = FALSE
                AND (',' || lower(replace(COALESCE(s.assessable_result_types_text, ''), ' ', '')) || ',' LIKE '%%,ai_source,%%'
                     OR EXISTS (SELECT 1 FROM classifier_study cs JOIN classifier_resulttype cr ON cr.classifier = cs.classifier
                                JOIN resulttype rt ON rt.id = cr.resulttype
                                WHERE cs.study = s.id AND lower(rt.name) = 'ai sources'))
                AND COALESCE(ra.created_at, s.created_at) >= now() - %(days)s * INTERVAL '1 day'
                
                UNION ALL
                
                -- 3. Image results (Direct download)
                SELECT 
                    'result_image:' || ri.id AS composite_id, ri.image_url as url, c.name AS country_name, c.code, 'desktop' AS device, s.created_at as study_date,
                    ROW_NUMBER() OVER(PARTITION BY ri.study ORDER BY ri.id ASC) as rank_within_study,
                    TRUE AS screenshot
                FROM result_image ri
                JOIN study s ON ri.study = s.id
                LEFT JOIN country c ON ri.country = c.id
                WHERE (ri.progress IS NULL OR (ri.progress = 0 AND ri.counter < 3))
                AND s.live_link_mode = FALSE
                AND (',' || lower(replace(COALESCE(s.assessable_result_types_text, ''), ' ', '')) || ',' SIMILAR TO '%%,(image|imageresult),%%'
                     OR EXISTS (SELECT 1 FROM classifier_study cs JOIN classifier_resulttype cr ON cr.classifier = cs.classifier
                                JOIN resulttype rt ON rt.id = cr.resulttype
                                WHERE cs.study = s.id AND lower(rt.name) = 'image'))
                AND COALESCE(ri.created_at, s.created_at) >= now() - %(days)s * INTERVAL '1 day'
            )
            SELECT composite_id, url, country_name, code, device, screenshot
            FROM RankedSources
            ORDER BY rank_within_study ASC, study_date DESC
            LIMIT 20;
        """
        claimed_at = datetime.now()
        claimed = []
        try:
            # one claimer at a time (all processes, all servers); released at commit
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (CLAIM_LOCK_ID,))
            cur.execute(sql, {'days': self.save_pages_days})
            for row in cur.fetchall():
                composite_id, url, country_name, code = row[:4]
                # the version to save: the device of the search the result was found with (desktop / mobile)
                device = (row[4] if len(row) > 4 else None) or 'desktop'
                # False: only classifiers use the page (its screenshot may be removed later)
                screenshot = bool(row[5]) if len(row) > 5 and row[5] is not None else True
                if self._claim(cur, composite_id, claimed_at, job_server):
                    claimed.append([composite_id, url, country_name, code, device, screenshot])
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        # the claim time identifies this batch: see start_item()
        self.claimed_at = claimed_at
        return claimed

    def _claim(self, cur, composite_id, claimed_at, job_server):
        """Mark one item as taken (progress 2, one more attempt) if it is still open. True if claimed."""
        fk_column, real_id = self._parse_id(composite_id)
        if fk_column == 'result':
            cur.execute("""
                UPDATE result_source SET progress = 2, counter = counter + 1, created_at = %s, job_server = %s
                WHERE result = %s AND progress = 0 AND counter < 3 RETURNING id""",
                        (claimed_at, job_server, real_id))
            if cur.fetchone():
                return True
            cur.execute("""
                INSERT INTO result_source (result, progress, counter, created_at, job_server)
                SELECT %s, 2, 1, %s, %s
                WHERE NOT EXISTS (SELECT 1 FROM result_source WHERE result = %s) RETURNING id""",
                        (real_id, claimed_at, job_server, real_id))
            return cur.fetchone() is not None
        table = {'result_ai_source': 'result_ai_source', 'result_image': 'result_image'}.get(fk_column)
        if table is None:
            return False
        cur.execute(f"""
            UPDATE {table} SET progress = 2, counter = COALESCE(counter, 0) + 1, created_at = %s, job_server = %s
            WHERE id = %s AND (progress IS NULL OR (progress = 0 AND COALESCE(counter, 0) < 3)) RETURNING id""",
                    (claimed_at, job_server, real_id))
        return cur.fetchone() is not None

    def start_item(self, composite_id, claimed_at):
        """
        Right before scraping a claimed item: refresh its timestamp (sign of life for the reset job)
        and check that it is still ours. False if it was reset and possibly taken by another
        scraper in the meantime: then this process must skip it.
        """
        fk_column, real_id = self._parse_id(composite_id)
        table, key = {'result': ('result_source', 'result'), 'result_ai_source': ('result_ai_source', 'id'),
                      'result_image': ('result_image', 'id')}[fk_column]
        conn = self.connect_to_db()
        cur = conn.cursor()
        try:
            cur.execute(f"UPDATE {table} SET created_at = %s WHERE {key} = %s AND progress = 2 AND created_at = %s RETURNING id",
                        (datetime.now(), real_id, claimed_at))
            ok = cur.fetchone() is not None
            conn.commit()
            return ok
        finally:
            conn.close()

    def check_db_connection(self):
        """
        Test the database connection
        """
        try:
            conn = self.connect_to_db()
            conn.close()
            return True
        except:
            return False