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


@app.template_filter('markdown')
def render_markdown(text):
    if not text:
        return ""
    return Markup(markdown.markdown(text))

app.config.from_object(Config)
csrf = CSRFProtect(app)

db.init_app(app)
migrate.init_app(app, db)
mail.init_app(app)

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
                    assessment, analysis, participant, export, query, query_sampler, url_filters)
from . import cli  # noqa: E402,F401  (flask schema-check)
from .utils import extension  # noqa: E402,F401  (extension_version in templates)
from .utils.access import block_participants_of_deleted_study  # noqa: E402
app.before_request(block_participants_of_deleted_study)