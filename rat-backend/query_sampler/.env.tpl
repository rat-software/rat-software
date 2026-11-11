# RAT Query Sampler: Google Ads API (Keyword Planner)
#
# Copy this file to .env in the same directory and replace the placeholders.
# .env is ignored by git; never commit real values.
# Environment variables set on the server take precedence over this file.

# Google Ads account that is queried for keyword ideas.
# Digits only or with dashes (123-456-7890 is accepted).
GOOGLE_ADS_CUSTOMER_ID=your_customer_id

# Optional: manager (MCC) account id, if you access the account through a manager account.
GOOGLE_ADS_LOGIN_CUSTOMER_ID=

# Developer token from the Google Ads API Center.
GOOGLE_ADS_DEVELOPER_TOKEN=your_developer_token

# OAuth client from the Google Cloud Console.
GOOGLE_ADS_CLIENT_ID=your_client_id
GOOGLE_ADS_CLIENT_SECRET=your_client_secret

# Refresh token, generated with:
#   python3 generate_user_credentials.py --client_secrets_path=your_client_secret.json
GOOGLE_ADS_REFRESH_TOKEN=your_refresh_token
