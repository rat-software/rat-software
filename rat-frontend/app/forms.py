from flask import current_app
from markupsafe import Markup
from flask_wtf import FlaskForm, RecaptchaField
from flask_wtf.recaptcha.validators import Recaptcha
from flask_wtf.recaptcha.widgets import RecaptchaWidget
from wtforms import (StringField, SubmitField, SelectField, TextAreaField,
                     BooleanField, SelectMultipleField, widgets, FieldList,
                     FormField, RadioField, IntegerField, DecimalField,
                     IntegerRangeField, PasswordField, EmailField,
                     HiddenField, DateField, TimeField)
from wtforms.validators import InputRequired, Optional, NumberRange, URL
from flask_wtf.file import FileField, FileAllowed, FileRequired
from flask_security.forms import RegisterForm, SendConfirmationForm, ForgotPasswordForm

def recaptcha_disabled():
    """reCAPTCHA switched off for local tests (RECAPTCHA_DISABLED, config.py)."""
    return bool(current_app.config.get('RECAPTCHA_DISABLED'))


class _RatRecaptchaWidget(RecaptchaWidget):
    def __call__(self, field, error=None, **kwargs):
        if recaptcha_disabled():
            return Markup('<p class="small text-muted mb-0">reCAPTCHA is switched off (local test).</p>')
        return super().__call__(field, error=error, **kwargs)


class _RatRecaptcha(Recaptcha):
    def __call__(self, form, field):
        if recaptcha_disabled():
            return True
        return super().__call__(form, field)


class RatRecaptchaField(RecaptchaField):
    """reCAPTCHA of the public forms (registration, password reset, confirmation, contact); off for local tests."""
    widget = _RatRecaptchaWidget()

    def __init__(self, label='', validators=None, **kwargs):
        super().__init__(label, validators or [_RatRecaptcha()], **kwargs)


class MultiCheckboxField(SelectMultipleField):
    widget = widgets.ListWidget(prefix_label=False)
    option_widget = widgets.CheckboxInput()

class ExtendedRegisterForm(RegisterForm):
    recaptcha = RatRecaptchaField()
    newsletter_opt_in = BooleanField('Newsletter')

class ExtendedSendConfirmationForm(SendConfirmationForm):
    recaptcha = RatRecaptchaField()

class ExtendedForgotPasswordForm(ForgotPasswordForm):
    recaptcha = RatRecaptchaField()

class RangeForm(FlaskForm):
    start_range = IntegerField("Start", validators=[Optional(), NumberRange(min=1)])
    end_range = IntegerField("End", validators=[Optional(), NumberRange(min=1)])

class StudyForm(FlaskForm):
    id = HiddenField("Study ID", default=0)
    name = StringField("Study name", [InputRequired("Input required.")])
    description = TextAreaField("Description [optional]")
    submit = SubmitField("Create study")

class UploadResultsForm(FlaskForm):
    results_file = FileField("Upload Scraped Data", 
                             validators=[
                                 InputRequired(), 
                                 FileAllowed(['zip', 'csv', 'xlsx'], 'Please upload the ZIP file(s) from the extension, or your own data as Excel or CSV file.')
                             ])
    submit_upload = SubmitField("Upload Data")

class ConfirmUploadForm(FlaskForm):
    filename = HiddenField("Filename")
    submit_confirm = SubmitField("Confirm Import")

class StudySettingsForm(FlaskForm):
    # Assessment Limits
    result_count = IntegerField("Top results to assess per query", default=10, validators=[Optional(), NumberRange(min=1)])

    limit_per_query = BooleanField('Limit workload per query')
    
    assessment_result_types = MultiCheckboxField('Result Types for Assessment') 
    
    show_urls = BooleanField("Show URLs in Assessment Interface")
    show_ai_sources = BooleanField("Show sources for AI overviews")
    assess_failed = BooleanField("Allow assessment of failed/missing sources (Show URL only)")
    
    live_link_mode = BooleanField("Live Link Mode", default=True)

    global_duplicate_filtering = BooleanField('Global Duplicate Filtering')
    
    # Participant Limits
    limit_per_participant = BooleanField('Limit workload per participant')
    max_results_per_participant = IntegerField('Max results per participant', validators=[Optional(), NumberRange(min=0)], default=10)
    
    # Ranges
    ranges = FieldList(FormField(RangeForm), min_entries=0, max_entries=50, label="Result Ranges")
    
    # Classifiers
    classifiers = MultiCheckboxField("Select Classifiers", coerce=int)
    
    submit_settings = SubmitField("Save Configuration")
    
    # Onboarding
    show_description_after_join = BooleanField("View the study description after joining", default=False)
    participant_description = TextAreaField("Welcome Message / Study Description")
    pre_survey_json = TextAreaField("Pre-Survey JSON")
    post_survey_json = TextAreaField("Post-Survey JSON")
    completion_text = TextAreaField("Completion Text / Goodbye Message")

class AnswerOptions(FlaskForm):
    value = StringField("Value")
    label = StringField("Label")

class RangeOptions(FlaskForm):
    start = IntegerField("Starting Value", default=0)
    stop = IntegerField("End Value", default=100)
    step = DecimalField("Steps", default=1)
    start_text = StringField("Start Text")
    stop_text = StringField("Stop Text")

class QuestionForm(FlaskForm):
    q_type = SelectField("Question type")
    text = StringField("Question")
    position = IntegerField("Position")
    options = FieldList(FormField(AnswerOptions), min_entries=2, label="Answer Options")
    ranges = FieldList(FormField(RangeOptions), min_entries=1, label="Range Options")
    submit = SubmitField("Create question")

class ImportQuestionsForm(FlaskForm):
    file = FileField('Questionnaire JSON File', validators=[
        FileRequired(),
        FileAllowed(['json'], 'JSON files only!')
    ])
    submit = SubmitField('Import Questions')

class AnswerForm(FlaskForm):
    short_text = StringField("Answer")
    long_text = TextAreaField("Answer")
    true_false = RadioField("Answer")
    likert_scale = RadioField("Answer")
    multiple_choice = SelectMultipleField("Answer")
    scale_number = IntegerRangeField("Answer")
    submit = SubmitField("Submit")

class EvaluationForm(FlaskForm):
    status = RadioField("Status", choices=[(1, "OK"), (0, "Not OK")], coerce=int)
    comment = TextAreaField("Comment")
    submit = SubmitField("Submit")

class JoinForm(FlaskForm):
    new = SubmitField("Start the study")
    returning = SubmitField("I have taken part before")

class ParticipantLogInForm(FlaskForm):
    username = StringField("Username")
    password = PasswordField("Code")
    submit = SubmitField("Log in")

class ExportForm(FlaskForm):
    tables = RadioField("Select data to export:")
    submit = SubmitField("Generate Excel")

class ContactForm(FlaskForm):
    name = StringField("Name")
    email = EmailField("E-Mail")
    message = TextAreaField("Message")
    recaptcha = RatRecaptchaField()
    submit = SubmitField("Send")

class KeywordsForm(FlaskForm):
    keywords = TextAreaField("Keywords", [InputRequired("Please enter keywords.")])
    language_criterion = SelectField("Language", coerce=int)
    region_criterion = SelectField("Region", coerce=int)
    submit = SubmitField("Save")

class QuerySamplerWizardForm(FlaskForm):
    name = StringField("Study Name", [InputRequired("A name is required.")])
    description = TextAreaField("Description (optional)")
    geotargets = SelectField("Country", coerce=int, validators=[InputRequired("Select a country.")])
    languages = SelectField("Language", coerce=int, validators=[InputRequired("Select a language.")])
    seed_keywords = TextAreaField("Seed Keywords", [InputRequired("Enter at least one seed keyword.")], render_kw={"placeholder": "One keyword per line..."})
    query_list = FileField('List of queries (csv)')
    submit = SubmitField("Create Study")
    
class EditQsStudyForm(FlaskForm):
    name = StringField("Study Name", [InputRequired("A name is required.")])
    description = TextAreaField("Description (optional)")
    new_keywords = TextAreaField("Add New Seed Keywords", render_kw={"placeholder": "One keyword per line..."})
    submit = SubmitField("Save Changes")

class MonitoringForm(FlaskForm):
    name = StringField("Monitoring name")
    description = TextAreaField("Monitoring description")
    queries = TextAreaField("Queries (use new line for each query)")
    countries = MultiCheckboxField("Select countries", coerce=int)
    result_count = IntegerField("Number of results to collect")
    result_type = SelectField("Select result types", choices=[(2, "Snippets")], coerce=int)
    interval_frequency = SelectField("Frequency", choices=[(1, "once"), (2, "twice")])
    interval_mode = SelectField("Mode", choices=[(1, "daily"), (2, "weekly"), (3, "monthly")], coerce=int)
    submit = SubmitField("Create monitoring")

class ConfirmationForm(FlaskForm):
    data = HiddenField("Data")
    submit = SubmitField("Confirm")