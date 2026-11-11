"""
Class to handle the resetting of failed or hanging Query Sampler (QS) jobs.

This script resets QS keywords and studies that are stuck in the processing 
state (status 2) back to pending (status 0).
"""

# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("query_sampler")


# Import required modules
import os
import inspect

# Import db library from the flask app
from db import reset_hanging_qs_jobs, get_keywords_bg

class QSReset:
    """
    Handles the resetting of hanging Query Sampler jobs.
    """

    def __init__(self):
        """
        Initializes the QSReset object.
        """
        pass

    def reset(self):
        """
        Resets the hanging QS jobs and checks for pending ones.
        """
        rat_log.info("Checking for hanging Query Sampler jobs (status 2)...")
        
        # Reset stuck jobs back to 0
        reset_hanging_qs_jobs()
        rat_log.info("Successfully reset hanging QS jobs to status 0.")

        # Check if there are still pending jobs (status 0) waiting to be processed
        pending_keywords = get_keywords_bg()
        if pending_keywords:
            rat_log.info(f"INFO: There are currently {len(pending_keywords)} QS keywords pending (status 0).")
            rat_log.info("If this number does not decrease, check the Google Ads settings in query_sampler/.env.")
        else:
            rat_log.info("No pending QS keywords found. Everything is up to date.")

if __name__ == "__main__":
    """
    Main execution point for the QSReset script.
    """
    qs_reset = QSReset()
    qs_reset.reset()