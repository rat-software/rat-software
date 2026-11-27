# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("query_sampler")

# Processing libraries
import threading
from subprocess import call
from apscheduler.schedulers.background import BackgroundScheduler
import os
import time
from datetime import datetime
import inspect


# Job defaults configuration
job_defaults = {
    'max_instances': 2
}

def job():
    """
    Execute the Query Sampler job.

    This function determines the correct working directory and then runs
    the Query Sampler script using the system's command line interface.

    Returns:
        None
    """    
    # Determine the directory where this script is located
    currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
    parentdir = os.path.dirname(currentdir)

    # Set the working directory based on the current directory
    if "jobs" in currentdir:
        workingdir = parentdir
    else:
        workingdir = currentdir

    rat_log.debug("%s", workingdir)       # start of every run: only with debug logging

    # Construct the command to run the classifier script
    qs_job = 'python ' + os.path.join(workingdir, 'generate_keywords.py')

    # Execute the classifier script
    os.system(qs_job)

if __name__ == '__main__':
    """
    Entry point for the job Query Sampler script.

    This script sets up a background scheduler to run the `job` function at
    regular intervals. It keeps the script running and listens for 
    interrupts to shut down the scheduler gracefully.

    Returns:
        None
    """

    # Create a BackgroundScheduler instance with job defaults
    scheduler = BackgroundScheduler(job_defaults=job_defaults, timezone='Europe/Berlin')

    # Add a job to the scheduler that runs the `job` function every 20 seconds
    scheduler.add_job(job, 'interval', seconds=20, next_run_time=datetime.now())

    # Start the scheduler
    scheduler.start()

    try:
        # Keep the script running and wait for interrupts
        while True:
            time.sleep(2)
    except (KeyboardInterrupt, SystemExit):
        # Shutdown the scheduler gracefully on interrupt
        scheduler.shutdown()
