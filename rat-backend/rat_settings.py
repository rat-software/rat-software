"""
Settings of the backend from environment variables, over config/config_db.ini and config/config_sources.ini.

Used for local tests (rat-update-kit/start-local.ps1 -Backend): the backend then works on the test copy of the
database and with the local storage service, without changing the config files. Without these variables
nothing changes.

  RAT_DB_NAME           database name     (config_db.ini "database")
  RAT_DB_HOST           database host     (config_db.ini "host")
  RAT_DB_PORT           database port     (config_db.ini "port")
  RAT_STORAGE_URL       storage service   (config_sources.ini "storage-url")
  RAT_STORAGE_API_KEY   its API key       (config_sources.ini "api-key")
  RAT_JOB_SERVER        name of this server in the queues and the log (config_sources.ini "job_server")
"""
import os

OVERRIDES = {
    'config_db.ini': {'RAT_DB_NAME': 'database', 'RAT_DB_HOST': 'host', 'RAT_DB_PORT': 'port'},
    'config_sources.ini': {'RAT_STORAGE_URL': 'storage-url', 'RAT_STORAGE_API_KEY': 'api-key',
                           'RAT_JOB_SERVER': 'job_server'},
}


def with_overrides(path, data):
    """data (read from the config file at path) with the values of the environment variables above."""
    if not isinstance(data, dict):
        return data
    for env, key in OVERRIDES.get(os.path.basename(str(path)), {}).items():
        value = os.environ.get(env)
        if value:
            data[key] = value
    return data
