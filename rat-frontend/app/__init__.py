import os
from flask import Flask, render_template
from flask_migrate import Migrate
from config import Config
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData
from flask_security import Security, SQLAlchemyUserDatastore
from flask_mail import Mail
from app.forms import ExtendedRegisterForm, ExtendedSendConfirmationForm, ExtendedForgotPasswordForm
from flask_wtf.csrf import CSRFProtect

import markdown
import nh3
from markupsafe import Markup

db = SQLAlchemy(metadata=MetaData(naming_convention={
    'pk': 'pk_%(table_name)s', 'fk': 'fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s',
    'ix': 'ix_%(table_name)s_%(column_0_name)s', 'uq': 'uq_%(table_name)s_%(column_0_name)s',
    'ck': 'ck_%(table_name)s_%(constraint_name)s'
}))
migrate = Migrate()
security = Security()
mail = Mail()


app = Flask(__name__)


@app.url_defaults
def static_file_version(endpoint, values):
    """Every link to a static file carries the file's modification time (?v=...): after an update the browser
    loads the new CSS and JavaScript instead of its cached copy (local test 2026-12-04: a card still showed
    its old frame after the change)."""
    if endpoint == 'static' and 'filename' in values and 'v' not in values:
        try:
            values['v'] = int(os.stat(os.path.join(app.static_folder, values['filename'])).st_mtime)
        except OSError:
            pass


# HTML allowed in researcher-written texts shown to participants (welcome text, task,
# completion text): formatting, links, images and tables, nothing that runs code.
MARKDOWN_TAGS = {
    'p', 'br', 'hr', 'strong', 'b', 'em', 'i', 'u', 's', 'del', 'sub', 'sup', 'small', 'mark', 'span', 'div',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'pre', 'code', 'ul', 'ol', 'li', 'dl', 'dt', 'dd',
    'a', 'img', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'caption', 'figure', 'figcaption',
}
MARKDOWN_ATTRIBUTES = {
    '*': {'class', 'title', 'align'},
    'a': {'href', 'target'},
    'img': {'src', 'alt', 'width', 'height'},
    'th': {'colspan', 'rowspan'}, 'td': {'colspan', 'rowspan'},
}


@app.template_filter('markdown')
def render_markdown(text, line_breaks=False):
    """Markdown (and simple HTML) -> sanitized HTML: scripts, event handlers and javascript: links are removed.
    line_breaks: a single line break is kept (texts written outside Markdown, e.g. AI answers)."""
    if not text:
        return ""
    html_out = markdown.markdown(str(text), extensions=['tables'] + (['nl2br'] if line_breaks else []))
    return Markup(nh3.clean(html_out, tags=MARKDOWN_TAGS, attributes=MARKDOWN_ATTRIBUTES,
                            url_schemes={'http', 'https', 'mailto'}, link_rel='noopener noreferrer'))


@app.template_filter('safe_href')
def safe_href(url):
    """A collected URL for href/src: only http(s) links; anything else (e.g. javascript:) becomes '#'."""
    value = str(url or '').strip()
    return value if value.lower().startswith(('http://', 'https://')) else '#'

app.config.from_object(Config)

# Sessions, CSRF tokens and password-reset links are signed with these values. A missing value
# used to fall back to a fixed string from the public source code, so anyone could forge them.
_WEAK_SECRETS = {'', 'fallback-key-for-dev-only', 'fallback-salt', 'your_secret_key', 'changeme'}
for _name in ('SECRET_KEY', 'SECURITY_PASSWORD_SALT'):
    if (app.config.get(_name) or '') in _WEAK_SECRETS:
        _hint = ''
        if _name == 'SECURITY_PASSWORD_SALT':
            # every stored password depends on the salt: a new value alone locks all users out
            _hint = (" Existing installation: the passwords were stored with the old salt (without a value: "
                     "'fallback-salt'). Also set SECURITY_PASSWORD_SALT_PREVIOUS to the old value, so passwords "
                     "are moved to the new salt at the next login (see UPGRADE.md).")
        raise RuntimeError(f"{_name} is not set. Put a long random value into rat-frontend/.env, e.g. "
                           f"python -c \"import secrets; print(secrets.token_urlsafe(48))\"." + _hint)
csrf = CSRFProtect(app)

db.init_app(app)
migrate.init_app(app, db)
mail.init_app(app)

from app.utils import rat_log as _rat_log  # noqa: E402
from app.utils import i18n as _i18n  # noqa: E402
_i18n.init_app(app)
from app.utils import help_texts as _help_texts  # noqa: E402
_help_texts.init_app(app)
_rat_log.setup(app)

from app.models import User, Role
user_datastore = SQLAlchemyUserDatastore(db, User, Role)

security.init_app(
    app,
    user_datastore,
    register_form=ExtendedRegisterForm,
    confirm_register_form=ExtendedRegisterForm,
    send_confirmation_form=ExtendedSendConfirmationForm,
    forgot_password_form=ExtendedForgotPasswordForm
)

@app.context_processor
def inject_operator_links():
    """Privacy policy, legal notice and contact page of whoever runs this installation (config.py)."""
    return {'operator': {key: app.config.get(f'RAT_{key.upper()}_URL') for key in ('privacy', 'imprint', 'contact')}}


@app.errorhandler(403)
def forbidden(e):
    return render_template('errors/403.html'), 403

@app.errorhandler(404)
def page_not_found(e):
    return render_template('errors/404.html'), 404

@app.errorhandler(500)
def internal_server_error(e):
    return render_template('errors/500.html'), 500

from .views import (dashboard, study, question,
                    assessment, analysis, participant, export, query, query_sampler, url_filters,
                    recapture, logs, help, setup)
from . import cli  # noqa: E402,F401  (flask schema-check)
from .utils import extension  # noqa: E402,F401  (extension_version in templates)
from .utils import services  # noqa: E402,F401  (query_sampler_available in templates)
from .utils.access import block_participants_of_deleted_study  # noqa: E402
app.before_request(block_participants_of_deleted_study)