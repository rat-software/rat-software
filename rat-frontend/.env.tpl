# Database
SQLALCHEMY_DATABASE_URI=postgresql://user:password@localhost:5432/db

# Security (required). Generate each value with:
#   python -c "import secrets; print(secrets.token_urlsafe(48))"
# SECRET_KEY signs sessions and links: a new value only logs everybody out.
# SECURITY_PASSWORD_SALT is part of every stored password: never change it on an existing
# installation without SECURITY_PASSWORD_SALT_PREVIOUS (see UPGRADE.md), or nobody can log in.
SECRET_KEY=generate-a-random-string-here
SECURITY_PASSWORD_SALT=another-random-string
# Only while changing the salt: the old value(s), comma-separated
SECURITY_PASSWORD_SALT_PREVIOUS=

# Domain URL Handling
SERVER_NAME=your_server.com

# Form Verification Checks
RECAPTCHA_PUBLIC_KEY=RECAPTCHA_PUBLIC_KEY
RECAPTCHA_PRIVATE_KEY=RECAPTCHA_PRIVATE_KEY=

# Mail Settings
MAIL_SERVER=smtp.resend.com
MAIL_PORT=465
MAIL_PASSWORD=your-resend-api-key
MAIL_USERNAME=resend
RESEND_API_KEY=your-resend-api-key
SECURITY_EMAIL_SENDER=admin@yourdomain.com
# Another mail server: port 465 with MAIL_USE_SSL=True, port 587 with MAIL_USE_SSL=False and MAIL_USE_TLS=True
# MAIL_USE_SSL=True
# MAIL_USE_TLS=False
# Local tests only: send no e-mails, write them (with links) to rat-frontend/logs instead
MAIL_SIMULATE=False

# Central log: the frontend and the export worker also write their log lines into the table log_entry
# (all backend servers do the same); the log page shows them for all servers. false switches it off.
# RAT_DB_LOG=true
# Log page for super admins (/admin/logs): directories with RAT log files, comma-separated.
# Default: rat-frontend/logs and rat-backend/logs of this checkout.
# RAT_LOG_VIEW_DIRS=/var/log/rat,/opt/rat-software/rat-backend/logs

# Storage
STORAGE_BASE_URL=https://storage.yourdomain.com
API_UPLOAD_KEY=your_api_key
STORAGE_FOLDER=/var/www/rat/storage

# Public address of RAT (link in the export e-mail); default: https:// + SERVER_NAME
RAT_BASE_URL=https://your_server.com

# Who runs this RAT: footer links (privacy policy, legal notice, contact page) and the address that gets the
# contact form and the users' feedback. Empty = the RAT project's (rat-software.org): set your own.
RAT_PRIVACY_URL=
RAT_IMPRINT_URL=
RAT_CONTACT_URL=
RAT_CONTACT_EMAIL=

# Usage figures in a Google Sheet (flask sync-analytics; optional, see docker/README.md)
# GOOGLE_SERVICE_ACCOUNT_FILE=google-service-account.json
# RAT_ANALYTICS_SHEET=RAT Analytics Dashboard

# Background exports (export_worker.py); optional
# EXPORT_FOLDER=/var/www/rat/exports
# EXPORT_RETENTION_DAYS=7
# EXPORT_MIN_FREE_MB=1024

# Assessment: an assignment still open after this many hours no longer counts when items are balanced
# between participants (participants who dropped out do not block queries); default 3
# ASSESSMENT_HOLD_HOURS=3

# App Settings
DEBUG=False

# LLM SECRET_KEY
LLM_SECRET_KEY="LLM KEY"