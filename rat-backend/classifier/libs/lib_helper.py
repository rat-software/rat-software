# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("classifier")
from rat_net import server_side_url  # 127.0.0.1 instead of localhost (Windows IPv6 delay)

import os
import requests
import zipfile
import io
import json
import time

from werkzeug.utils import secure_filename
from itsdangerous import URLSafeSerializer, BadSignature

class Helper:
    def __init__(self):
        """Initializes the helper class by loading settings from the config folder."""
        current_dir = os.path.dirname(os.path.abspath(__file__))
        config_path = os.path.join(current_dir, '../../config/config_sources.ini')
        config_path = os.path.normpath(config_path)

        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config_data = json.load(f)
            # environment variables can point a test run to the local storage (rat_settings.py); without them
            # the tickets would be signed with the key of config_sources.ini and the storage answers 403
            from rat_settings import with_overrides
            config_data = with_overrides(config_path, config_data)

            self.api_key = config_data.get("api-key", "default_key_if_missing")
            raw_url = server_side_url(config_data.get("storage-url", "default_url_if_missing"))
            self.base_url = raw_url.removesuffix('/upload').removesuffix('/upload/')
            
        except FileNotFoundError:
            rat_log.error(f"Critical Error: Configuration file not found at {config_path}")
            self.api_key = None
            self.base_url = None
        except json.JSONDecodeError:
            rat_log.error(f"Critical Error: Failed to decode JSON from {config_path}. Ensure it is formatted as JSON.")
            self.api_key = None
            self.base_url = None

        self.serializer = URLSafeSerializer(self.api_key) if self.api_key else None
        
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }

    def decode_code(self, filename_from_db):
        """
        Requests the source.html from the RAT Storage Service.
        The storage service handles the ZIP extraction natively and returns the raw HTML string.
        """
        if not filename_from_db or filename_from_db == "error" or not self.serializer:
            return ""
            
        filename = str(filename_from_db).strip()
            
        # FIX: Calculate a future Unix expiration timestamp (e.g., +300 seconds)
        expires_at = int(time.time()) + 300
        
        # FIX: Append 'expires_at' to the ticket payload
        ticket = self.serializer.dumps({'filename': filename, 'expires_at': expires_at}, salt='source-view')
        url = f"{self.base_url}/view/{filename}/html?ticket={ticket}"
        
        for attempt in range(3):
            try:
                response = requests.get(url, headers=self.headers, timeout=15)
                
                if response.status_code == 200:
                    return response.text
                        
                elif response.status_code == 403:
                    rat_log.warning(f"Warning: 403 Forbidden for ID {filename}. Attempt {attempt + 1}/3. Retrying...")
                    time.sleep(1) 
                    
                else:
                    rat_log.error(f"Error: Storage server responded with status code {response.status_code} for ID {filename}")
                    break 
                    
            except requests.exceptions.RequestException as e:
                rat_log.error(f"Connection error retrieving source code for ID {filename}: {e}")
                time.sleep(1)
                
        return ""
        
    def decode_picture(self, filename_from_db):
        """Retrieves the screenshot with automatic retry on 403."""
        if not filename_from_db or filename_from_db == "error" or not self.serializer:
            return None
            
        filename = str(filename_from_db).strip()
        
        # FIX: Calculate a future Unix expiration timestamp (e.g., +300 seconds)
        expires_at = int(time.time()) + 300
        
        # FIX: Append 'expires_at' to the ticket payload
        ticket = self.serializer.dumps({'filename': filename, 'expires_at': expires_at}, salt='source-view')
        url = f"{self.base_url}/view/{filename}/screenshot?ticket={ticket}"
        
        for attempt in range(3):
            try:
                response = requests.get(url, headers=self.headers, timeout=15)
                
                if response.status_code == 200:
                    return response.content
                elif response.status_code == 403:
                    rat_log.warning(f"Warning: 403 for screenshot {filename}. Attempt {attempt + 1}/3. Retrying...")
                    time.sleep(1)
                else:
                    rat_log.error(f"Error: Server responded with status code {response.status_code} for {filename}")
                    break
                    
            except Exception as e:
                rat_log.error(f"Connection error retrieving image: {e}")
                time.sleep(1)
                
        return None
    

    def file_to_dict(self, path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        # environment variables can point a test run to another database / storage (rat_settings.py)
        from rat_settings import with_overrides
        return with_overrides(path, data)

    def to_camel_case(self, snake_str):
        return "".join(x.capitalize() for x in snake_str.lower().split("_"))
