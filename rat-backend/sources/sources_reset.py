"""
Class to handle the resetting of failed scraping jobs.

This class provides functionality to reset scraping jobs that have failed or been pending for too long. It updates the status of these jobs and logs the operations for tracking purposes.

Dependencies:
    - datetime: For timestamp operations.
    - json: For handling JSON data (if required in other parts of the code).
    - os: For path operations.
    - inspect: For inspecting the current file path.
    - Custom libraries: lib_db, lib_logger, lib_helper
"""

# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("sources")


# Import custom libraries
from libs.lib_db import *
from libs.lib_logger import *
from libs.lib_helper import *

# Import required libraries
from datetime import datetime
import os
import inspect

class SourcesReset:
    """
    Handles the resetting of failed scraping jobs.

    Attributes:
        db (object): Database object used for querying and updating job statuses.
        logger (object): Logger object used for logging reset operations.

    Methods:
        __init__(db: object, logger: object): Initializes the SourcesReset object.
        __del__(): Destructor for the SourcesReset object.
        reset(db: object): Resets jobs that have been pending for too long.
    """

    def __init__(self, db: object, logger: object):
        """
        Initializes the SourcesReset object.

        Args:
            db (object): Database object for querying and updating job statuses.
            logger (object): Logger object for logging operations.
        """
        self.db = db
        self.logger = logger


    def reset(self, db: object, job_server):
        """
        Resets the jobs that have been pending for too long.

        This method retrieves all pending sources from the database, checks if they have been pending for more than 15 minutes without a sign of life, and if so, resets their status.
        Finally, it also expires any stuck jobs older than 14 days to prevent them from clogging up the system.

        Args:
            db (object): Database object used to interact with the sources and update their status.
            job_server (str): Name of the job server running the scraper.
        """
        
        # Feedback: pages reserved by a running scraper (progress 2 with a recent sign of life) are not reset
        try:
            conn = db.connect_to_db()
            cur = conn.cursor()
            cur.execute("""
                SELECT SUM(cnt) FROM (
                    SELECT count(*) as cnt FROM result_image WHERE progress=2 AND created_at >= now() - interval '15 minutes'
                    UNION ALL SELECT count(*) as cnt FROM result_source WHERE progress=2 AND created_at >= now() - interval '15 minutes'
                    UNION ALL SELECT count(*) as cnt FROM result_ai_source WHERE progress=2 AND created_at >= now() - interval '15 minutes'
                ) AS t
            """)
            waiting = cur.fetchone()[0]
            conn.close()
            if waiting and waiting > 0:
                rat_log.info(f"{waiting} page(s) are reserved by a running scraper (progress 2, sign of life "
                             f"within 15 minutes); they are not reset.")
        except Exception as e:
            pass
            
        sources_pending = db.get_sources_pending(job_server)  # failed (-1) or stuck (2) items with attempts left
        rat_log.info(f"Found jobs qualifying for reset: {len(sources_pending)}")

        for s in sources_pending:
            raw_composite_id = s[0]  # e.g. 'result_ai_source:292'
            source_id = s[1] if len(s) > 1 else None
            rat_log.info(f"Reset source {source_id} ({raw_composite_id})")

            # Only this item goes back to the queue. The attempt was already counted when it was
            # claimed, so the counter stays (before, it was raised here a second time and items
            # were given up after two real attempts). Other results that share the same source
            # are not touched (before, all of them were reset, also finished ones).
            counter = db.get_source_counter_result(raw_composite_id)
            created_at = datetime.now()
            db.update_result_source_result(raw_composite_id, 0, counter, created_at)
            if source_id:
                db.delete_source_pending(source_id, 0, created_at)   # keeps a successful source

        # Reset all finally failed sources (counter >= 3)
        db.update_sources_failed(job_server) 

        # Results whose page was not saved within save_pages_days after their upload are given up
        try:
            rat_log.info("Expiring unsaved results older than %s days...", db.save_pages_days)
            db.expire_old_pending_sources()
        except Exception as e:
            rat_log.error(f"Error expiring old sources: {str(e)}")
            rat_log.error(f"Error expiring old sources: {str(e)}")
            

if __name__ == "__main__":
    """
    Main execution point for the SourcesReset script.

    Initializes the logger, database, and SourcesReset objects, and performs the reset operation for failed scraping jobs.
    """
    # Initialize the logger
    logger = Logger()
    rat_log.info("Sources: resetting pages that are stuck or due for another attempt")

    # Determine the directory containing the configuration files
    currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
    parentdir = os.path.dirname(currentdir)

    path_db_cnf = os.path.join(currentdir, "../config/config_db.ini")
    path_sources_cnf = os.path.join(currentdir, "../config/config_sources.ini")

    # Initialize Helper and Database objects
    helper = Helper()
    db_cnf = helper.file_to_dict(path_db_cnf)
    sources_cnf = helper.file_to_dict(path_sources_cnf)

    job_server = sources_cnf['job_server']
    refresh_time = sources_cnf['refresh_time']

    db = DB(db_cnf, job_server, refresh_time, sources_cnf.get('save_pages_days', 14))

    # First run after the backend started (job_reset_sources.py passes --startup <time>): items this server had
    # claimed before the start belong to scrapers that no longer run; they go back to the queue at once
    if '--startup' in _sys.argv:
        try:
            started = datetime.fromisoformat(_sys.argv[_sys.argv.index('--startup') + 1])
            released = db.reset(job_server, before=started)
            if released:
                rat_log.info(f"Backend start: {released} page(s) this server had taken before the start were given "
                             f"back to the queue")
        except Exception as e:
            rat_log.error(f"Could not give back the pages taken before the start: {e}")

    # Initialize the SourcesReset object and perform the reset operation
    sources_reset = SourcesReset(db, logger)
    sources_reset.reset(db, job_server)

    # Cleanup
    del logger
    del db
    del sources_reset