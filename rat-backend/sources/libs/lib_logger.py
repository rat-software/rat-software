"""
Bridge from the source scraper to the central backend log (rat-backend/rat_logging.py).

The old ``Logger().write_to_log(...)`` API is kept so existing callers keep
working; it now writes to the shared log file instead of sources_scraper.log.
"""
import os
import sys
from datetime import datetime  # noqa: F401  (re-exported: job scripts rely on it via star import)

_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from rat_logging import get_logger, mask_secrets  # noqa: E402

log = get_logger("sources")


class Logger:
    """Compatibility wrapper around the central logger."""

    def __init__(self, component="sources"):
        self._log = get_logger(component)

    def write_to_log(self, message, level="info"):
        getattr(self._log, level, self._log.info)(message)


__all__ = ["Logger", "get_logger", "mask_secrets", "log", "datetime"]
