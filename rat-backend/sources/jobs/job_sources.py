"""
Start Sources Scraper Job

This script defines a job function to start the sources scraper. The maximum number of job instances is set to 2 by default, but can be changed based on server capacity. The job is executed every 60 seconds by default, but can also be adjusted according to server capacity.

Each run reserves a batch of pages and saves them one after another. While the maximum number of runs is still
busy, APScheduler skips the start; log_skipped_start() writes that to the central log, so the log does not look
as if the job had stopped.

Functions:
    job(): Calls the `sources.sources_scraper` function to start the sources scraper.
    log_skipped_start(event): Logs a start that was skipped because all runs are still busy.
"""

#import required libs
import threading
from subprocess import call
from apscheduler.schedulers.background import BackgroundScheduler
import time

import os
import sys
import inspect

currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
parentdir = os.path.dirname(currentdir)
sys.path.insert(0, parentdir)

#import custom libs
from libs.lib_logger import *

job_defaults = {
    'max_instances': 2
}

INTERVAL_SECONDS = 60


def skipped_start_message(max_instances, interval_seconds=INTERVAL_SECONDS):
    """Log line for a start that APScheduler skipped because all scraper runs are still busy."""
    return (f"Sources: {max_instances} scraper run(s) are still saving their reserved pages; "
            f"no new run started (next check in {interval_seconds} seconds).")


def log_skipped_start(event):
    """APScheduler listener for EVENT_JOB_MAX_INSTANCES (at most once per interval)."""
    Logger().write_to_log(skipped_start_message(job_defaults['max_instances']))


def job():
    """
    Declare a job function to call `sources.sources_scraper`
    """
    currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
    parentdir = os.path.dirname(currentdir)

    if "jobs" in currentdir:
        workingdir = parentdir
    else:
        workingdir = currentdir

    sources_job = 'python '+workingdir+'/sources_scraper.py'
    os.system(sources_job)

if __name__ == '__main__':

    logger = Logger()
    logger.write_to_log(f"Sources: scraper job started (every {INTERVAL_SECONDS} seconds)")
    scheduler = BackgroundScheduler(job_defaults=job_defaults, timezone='Europe/Berlin')
    # imported here: the unit tests load this module with a stub of apscheduler
    from apscheduler.events import EVENT_JOB_MAX_INSTANCES
    scheduler.add_listener(log_skipped_start, EVENT_JOB_MAX_INSTANCES)
    scheduler.add_job(job, 'interval', seconds=INTERVAL_SECONDS, next_run_time=datetime.now())
    scheduler.start()

    del logger

    try:
        while True:
            time.sleep(2)
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()