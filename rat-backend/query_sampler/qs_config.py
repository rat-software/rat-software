"""
Configuration of the query sampler (Google Ads Keyword Planner).

Settings come from rat-backend/query_sampler/.env (template: .env.tpl).
Real environment variables take precedence over the .env file.

    GOOGLE_ADS_CUSTOMER_ID        Google Ads account to query (required)
    GOOGLE_ADS_DEVELOPER_TOKEN    API developer token
    GOOGLE_ADS_CLIENT_ID          OAuth client id
    GOOGLE_ADS_CLIENT_SECRET      OAuth client secret
    GOOGLE_ADS_REFRESH_TOKEN      OAuth refresh token (generate_user_credentials.py)
    GOOGLE_ADS_LOGIN_CUSTOMER_ID  optional: manager (MCC) account id

For existing installations the API credentials may still come from
google-ads.yaml in this directory if they are not set in .env.
"""
import os

QS_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(QS_DIR, ".env")
LEGACY_YAML = os.path.join(QS_DIR, "google-ads.yaml")

CREDENTIAL_KEYS = {
    "developer_token": "GOOGLE_ADS_DEVELOPER_TOKEN",
    "client_id": "GOOGLE_ADS_CLIENT_ID",
    "client_secret": "GOOGLE_ADS_CLIENT_SECRET",
    "refresh_token": "GOOGLE_ADS_REFRESH_TOKEN",
}

_PLACEHOLDER_PREFIX = "your_"


class QuerySamplerConfigError(RuntimeError):
    """Raised when a required setting is missing; the message says what to set."""


def load_env(path=ENV_FILE):
    """Load .env into os.environ without overriding variables that are already set."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # python-dotenv missing: fall back to a minimal parser
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        key, value = line.split("=", 1)
                        os.environ.setdefault(key.strip(), value.split(" #")[0].strip().strip("'\""))
        return
    load_dotenv(path, override=False)


def _get(name):
    value = (os.environ.get(name) or "").strip()
    return "" if value.startswith(_PLACEHOLDER_PREFIX) else value


def _normalize_customer_id(value):
    """Google Ads ids are often written as 123-456-7890; the API wants digits only."""
    return value.replace("-", "").replace(" ", "")


def get_customer_id():
    customer_id = _normalize_customer_id(_get("GOOGLE_ADS_CUSTOMER_ID"))
    if not customer_id:
        raise QuerySamplerConfigError(
            "GOOGLE_ADS_CUSTOMER_ID is not set. Copy query_sampler/.env.tpl to "
            "query_sampler/.env and enter the Google Ads customer id (digits only)."
        )
    if not customer_id.isdigit():
        raise QuerySamplerConfigError(
            f"GOOGLE_ADS_CUSTOMER_ID must contain digits only (got {customer_id!r})."
        )
    return customer_id


def google_ads_config():
    """
    Return the dict for GoogleAdsClient.load_from_dict(), or None if the
    credentials are not (completely) set in the environment.
    """
    values = {key: _get(env) for key, env in CREDENTIAL_KEYS.items()}
    if not all(values.values()):
        return None
    config = dict(values, use_proto_plus=True)
    login_id = _normalize_customer_id(_get("GOOGLE_ADS_LOGIN_CUSTOMER_ID"))
    if login_id:
        config["login_customer_id"] = login_id
    return config


def create_google_ads_client(client_class=None):
    """Create a GoogleAdsClient from .env, falling back to google-ads.yaml."""
    if client_class is None:
        from google.ads.googleads.client import GoogleAdsClient as client_class
    config = google_ads_config()
    if config is not None:
        return client_class.load_from_dict(config)
    if os.path.exists(LEGACY_YAML):
        return client_class.load_from_storage(LEGACY_YAML)
    missing = [env for env in CREDENTIAL_KEYS.values() if not _get(env)]
    raise QuerySamplerConfigError(
        "Google Ads credentials are missing: " + ", ".join(missing) +
        ". Set them in query_sampler/.env (see .env.tpl)."
    )


load_env()
