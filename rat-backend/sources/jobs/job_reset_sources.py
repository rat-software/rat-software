"""
Reset Sources Job

This script defines a job function to reset failed scraping jobs. The scheduler is set to run the job once an hour.

Functions:
    job(): Calls the `sources.sources_reset` function to reset sources.
"""

#import required libs
from subprocess import call
from apscheduler.schedulers.background import BackgroundScheduler
import time
import os
import sys
import inspect
from datetime import datetime

currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
parentdir = os.path.dirname(currentdir)
sys.path.insert(0, parentdir)

#import custom libs
from libs.lib_logger import *

job_defaults = {
    'max_instances': 1
}

# the first run after the start gives back what this server had claimed before (see sources_reset.py --startup)
STARTED = datetime.now()
_first_run = [True]


def job():
    """
    Declare a job function to call `sources.sources_reset`
    """
    currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
    parentdir = os.path.dirname(currentdir)

    if "jobs" in currentdir:
        workingdir = parentdir
    else:
        workingdir = currentdir

    sources_job = 'python '+workingdir+'/sources_reset.py'
    if _first_run[0]:
        _first_run[0] = False
        sources_job += ' --startup ' + STARTED.isoformat(timespec='seconds')

    os.system(sources_job)

if __name__ == '__main__':

    logger = Logger()
    logger.write_to_log("Sources: reset job started (every 5 minutes)")
    scheduler = BackgroundScheduler(job_defaults=job_defaults, timezone='Europe/Berlin')
    scheduler.add_job(job, 'interval', minutes=5, next_run_time=datetime.now())
    scheduler.start()

    del logger

    try:
        while True:
            time.sleep(2)
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()
