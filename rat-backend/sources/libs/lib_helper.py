# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("sources")

import json
import base64
from bs4 import BeautifulSoup

class Helper:
    """
    A utility class providing various helper functions for file handling and code decoding.
    """

    def __init__(self):
        """
        Initializes a Helper instance.
        """
        # Initialization logic can be added here if needed
        pass


    def file_to_dict(self, path):
        """
        Reads a JSON file and converts its contents into a dictionary.

        Args:
            path (str): The file path to the JSON file.

        Returns:
            dict: The dictionary representation of the JSON file's contents.
        """
        # Open the JSON file for reading with UTF-8 encoding
        with open(path, encoding="utf-8") as f:
            # Load the JSON content into a dictionary
            data = json.load(f)
        # environment variables can point a test run to another database / storage (rat_settings.py)
        from rat_settings import with_overrides
        data = with_overrides(path, data)
        
        return data

