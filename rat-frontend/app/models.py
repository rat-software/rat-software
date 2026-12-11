"""
Database Models for the Result Assessment Tool (RAT).

This module defines the entire SQLAlchemy ORM schema for the application, 
handling complex relationships between studies, scraping configurations, 
collected search results, AI-generated content, and human participant assessments.
"""

from app import db
from flask_security import UserMixin, RoleMixin
from datetime import datetime



# ==============================================================================
# ASSOCIATION TABLES (Many-to-Many Relationships)
# ==============================================================================
# Define association tables for many-to-many relationships

# Links participants to the studies they are assigned to evaluate
participant_study = db.Table('participant_study',
                             db.Column('participant', db.ForeignKey(
                                 'participant.id'), primary_key=True),
                             db.Column('study', db.ForeignKey(
                                 'study.id'), primary_key=True), extend_existing=True,
                             )

# Links specific questions to the results they are evaluating
question_result = db.Table('question_result',
                           db.Column('question', db.ForeignKey(
                               'question.id'), primary_key=True),
                           db.Column('result', db.ForeignKey(
                               'result.id', ondelete='CASCADE'), primary_key=True), extend_existing=True,
                           )

# Links search engines (Google, Bing, etc.) to specific studies
searchengine_study = db.Table('searchengine_study',
                              db.Column('searchengine', db.ForeignKey(
                                  'searchengine.id'), primary_key=True),
                              db.Column('study', db.ForeignKey(
                                  'study.id'), primary_key=True), extend_existing=True,
                              )

# Links admin/researcher users to the studies they manage
study_user = db.Table('study_user',
                      db.Column('study', db.ForeignKey(
                          'study.id'), primary_key=True),
                      db.Column('user', db.ForeignKey(
                          'user.id'), primary_key=True), extend_existing=True,
                      )

# Links users to their authorization roles
user_role = db.Table('user_role',
                     db.Column('user', db.ForeignKey(
                         'user.id'), primary_key=True),
                     db.Column('role', db.ForeignKey(
                         'role.id'), primary_key=True), extend_existing=True,
                     )


# Links automated classifiers to studies
classifier_study = db.Table('classifier_study',
                         db.Column('classifier', db.ForeignKey('classifier.id')),
                         db.Column('study', db.ForeignKey('study.id')), extend_existing=True,
                         )

# Links Query Search (QS) studies to users
qs_study_user = db.Table('qs_study_user',
    db.Column('qs_study', db.Integer, db.ForeignKey('qs_study.id'), primary_key=True),
    db.Column('user', db.Integer, db.ForeignKey('user.id'), primary_key=True),
    extend_existing=True
)

classifier_resulttype = db.Table('classifier_resulttype',
    db.Column('classifier', db.ForeignKey('classifier.id'), primary_key=True),
    db.Column('resulttype', db.ForeignKey('resulttype.id'), primary_key=True), 
    extend_existing=True
)

ai_segment_source = db.Table('ai_segment_source',
    db.Column('segment_id', db.Integer, db.ForeignKey('result_ai_segment.id', ondelete='CASCADE'), primary_key=True),
    db.Column('source_id', db.Integer, db.ForeignKey('result_ai_source.id', ondelete='CASCADE'), primary_key=True),
    extend_existing=True
)

# ==============================================================================
# CORE ORM MODELS
# ==============================================================================


# Classes for Query Sampler
class Qs_Study(db.Model):
    __tablename__ = 'qs_study'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    created_at = db.Column(db.DateTime)
    status = db.Column(db.Integer)
    users = db.relationship('User', secondary=qs_study_user, back_populates='qs_studies', lazy='select')
    description = db.Column(db.String, nullable=True)
    visible = db.Column(db.Boolean, default=True, nullable=False)

class Qs_Geotarget(db.Model):
    __tablename__ = 'qs_geotarget'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    canonical_name = db.Column(db.String)
    country_code = db.Column(db.String)
    target_type = db.Column(db.String)
    criterion_id = db.Column(db.Integer)

class Qs_Keyword(db.Model):
    __tablename__ = 'qs_keyword'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    qs_study_id = db.Column(db.Integer)
    qs_geotarget_criterion_id = db.Column(db.Integer)
    qs_language_code_criterion_id = db.Column(db.Integer)
    keyword = db.Column(db.String)
    created_at = db.Column(db.DateTime)
    status = db.Column(db.Integer)
    updated_at = db.Column(db.DateTime)

class Qs_Keyword_Idea(db.Model):
    __tablename__ = 'qs_keyword_idea'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    qs_study_id = db.Column(db.Integer)
    qs_keyword_id = db.Column(db.Integer)
    keyword_idea = db.Column(db.String)
    avg_monthly_searches = db.Column(db.Integer)
    competition = db.Column(db.String)
    created_at = db.Column(db.DateTime)

class Qs_Language_Code(db.Model):
    __tablename__ = 'qs_language_code'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    criterion_id = db.Column(db.Integer)



class Answer(db.Model):
    """Model for storing answers given by participants to questions."""
    __tablename__ = 'answer'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    value = db.Column(db.String)
    status = db.Column(db.Integer)
    created_at = db.Column(db.DateTime)
    source_status_code = db.Column(db.Integer)
    # what the participant saw of a web page: saved copy desktop / mobile, or 'live' (the live website);
    # None: no web page (AI answer, chatbot ...) or answered before RAT recorded it
    shown_device = db.Column(db.String(10))
    resulttype = db.Column(db.Integer)

    participant_id = db.Column('participant', db.Integer, db.ForeignKey('participant.id'))
    participant = db.relationship('Participant', back_populates='answers', lazy='select')

    question_id = db.Column('question', db.Integer, db.ForeignKey('question.id'))
    question = db.relationship('Question', back_populates='answers', lazy='select')

    result_id = db.Column('result', db.Integer, db.ForeignKey('result.id', ondelete='CASCADE'), nullable=True)
    result = db.relationship('Result', back_populates='answers', lazy='select')

    result_ai_id = db.Column('result_ai', db.Integer, db.ForeignKey('result_ai.id'), nullable=True)
    result_ai = db.relationship('ResultAi', back_populates='answers', lazy='select')

    result_chatbot_id = db.Column('result_chatbot', db.Integer, db.ForeignKey('result_chatbot.id'), nullable=True)
    result_chatbot = db.relationship('ResultChatbot', back_populates='answers', lazy='select')
    
    result_serp_id = db.Column('result_serp', db.Integer, db.ForeignKey('serp.id'), nullable=True)
    result_serp = db.relationship('Serp', back_populates='answers', lazy='select')
    
    result_ai_source_id = db.Column('result_ai_source', db.Integer, db.ForeignKey('result_ai_source.id'), nullable=True)
    result_ai_source = db.relationship('ResultAiSource', back_populates='answers', lazy='select')

    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', back_populates='answers', lazy='select')

    result_type_text = db.Column(db.String(50), nullable=True)

    result_image_id = db.Column('result_image', db.Integer, db.ForeignKey('result_image.id'), nullable=True)
    result_image = db.relationship('ResultImage', back_populates='answers', lazy='select')

    __table_args__ = (
        db.Index('idx_answer_lookup', 'participant', 'study', 'status'),
        {'extend_existing': True}
    )


class Classifier(db.Model):
    __tablename__ = 'classifier'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column('name', db.String)
    display_name = db.Column('display_name', db.String)
    description = db.Column('description', db.String, nullable=True)
    description_url = db.Column('description_url', db.String, nullable=True)
    display = db.Column(db.Boolean)
    # how the analysis dashboard shows its values: the "dashboard" block of classifier.json as JSON text
    # (app/utils/classifier_dashboard.py); empty: the dashboard infers it from the values
    dashboard = db.Column('dashboard', db.Text, nullable=True)
    indicators = db.relationship('ClassifierIndicator', back_populates='classifier', uselist=False, lazy='select')
    results = db.relationship('ClassifierResult', back_populates='classifier', lazy='select')
    studies = db.relationship('Study', secondary=classifier_study, back_populates='classifier', lazy='select')
    resulttypes = db.relationship('ResultType', secondary=classifier_resulttype, backref=db.backref('classifiers', lazy='select'), lazy='select')

class ClassifierResult(db.Model):
    __tablename__ = 'classifier_result'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    classifier_id = db.Column("classifier", db.Integer, db.ForeignKey('classifier.id'))
    result_id = db.Column("result", db.Integer, db.ForeignKey('result.id', ondelete='CASCADE'))
    value = db.Column('value', db.String)
    job_server = db.Column('job_server', db.String)
    created_at = db.Column(db.DateTime)
    # version of the scoring rules the value was computed with (classifier module SCORE_VERSION)
    version = db.Column(db.String(20), nullable=True)
    retry_count = db.Column(db.Integer, default=0, nullable=True) 
    classifier = db.relationship("Classifier", back_populates="results")
    
    result_ai_id = db.Column("result_ai", db.Integer, db.ForeignKey('result_ai.id'), nullable=True)
    result_chatbot_id = db.Column("result_chatbot", db.Integer, db.ForeignKey('result_chatbot.id'), nullable=True)
    result_ai_source_id = db.Column("result_ai_source", db.Integer, db.ForeignKey('result_ai_source.id'), nullable=True)

    result_image_id = db.Column("result_image", db.Integer, db.ForeignKey('result_image.id'), nullable=True)
    
    result = db.relationship("Result", back_populates="classifier")
    
    result_ai = db.relationship("ResultAi", backref="classifier_results")
    result_chatbot = db.relationship("ResultChatbot", backref="classifier_results")
    result_ai_source = db.relationship("ResultAiSource", backref="classifier_results")
    result_image = db.relationship('ResultImage', backref="classifier_results")
    
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', back_populates='classifier_results', lazy='select')

class ClassifierIndicator(db.Model):
    __tablename__ = 'classifier_indicator'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    indicator = db.Column('indicator', db.String)
    value = db.Column('value', db.String)
    retry_count = db.Column(db.Integer, default=0)   # attempts of an LLM task (failed ones are retried)
    cut_off_at = db.Column(db.Integer)               # LLM task: answer length limit the answer ran into (NULL: never)
    job_server = db.Column('job_server', db.String)
    created_at = db.Column(db.DateTime)
    result_id = db.Column('result', db.Integer, db.ForeignKey('result.id', ondelete='CASCADE'), index=True)
    
    result_ai_id = db.Column("result_ai", db.Integer, db.ForeignKey('result_ai.id'), nullable=True)
    result_chatbot_id = db.Column("result_chatbot", db.Integer, db.ForeignKey('result_chatbot.id'), nullable=True)
    result_ai_source_id = db.Column("result_ai_source", db.Integer, db.ForeignKey('result_ai_source.id'), nullable=True)
    result_image_id = db.Column("result_image", db.Integer, db.ForeignKey('result_image.id'), nullable=True)

    result = db.relationship('Result', back_populates='indicators', lazy='select')
    
    result_ai = db.relationship("ResultAi", backref="classifier_indicators")
    result_chatbot = db.relationship("ResultChatbot", backref="classifier_indicators")
    result_ai_source = db.relationship("ResultAiSource", backref="classifier_indicators")
    result_image = db.relationship("ResultImage", backref="classifier_indicators")
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', back_populates='classifier_indicators', lazy='select')
    classifier_id = db.Column('classifier', db.Integer, db.ForeignKey('classifier.id'))
    classifier = db.relationship('Classifier', back_populates='indicators', lazy='select')

class Country(db.Model):
    __tablename__ = 'country'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    code = db.Column(db.String)

class StudyURLFilter(db.Model):
    __tablename__ = 'study_url_filter'
    __table_args__ = {'extend_existing': True}
    id = db.Column(db.Integer, primary_key=True)
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', back_populates='study_url_filters', lazy='select')
    url = db.Column(db.String)
    include = db.Column(db.Boolean)
    exclude = db.Column(db.Boolean)


class Option(db.Model):
    __tablename__ = 'option'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    value = db.Column(db.String)
    label = db.Column(db.String)
    position = db.Column(db.Integer)
    question_id = db.Column('question', db.Integer, db.ForeignKey('question.id'))
    question = db.relationship('Question', back_populates='options', lazy='select')


class Participant(db.Model):
    __tablename__ = 'participant'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    password = db.Column(db.Integer)
    created_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime)
    answers = db.relationship('Answer', back_populates='participant', lazy='select')
    studies = db.relationship('Study', secondary=participant_study, back_populates='participants', lazy='select')
    pre_survey_answers = db.Column(db.Text, nullable=True)  
    post_survey_answers = db.Column(db.Text, nullable=True)
    # panel id from the invitation link (e.g. ?PROLIFIC_PID=...), all link parameters as JSON (migration 0011)
    external_id = db.Column(db.String(255), index=True)
    external_source = db.Column(db.String(50))
    url_params = db.Column(db.Text)
    # excluded by the researcher (quality checks): answers are kept but marked and not counted
    excluded = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    exclusion_reason = db.Column(db.String(255))
    consent_at = db.Column(db.DateTime)                # agreed to the study's consent text
    screen_width = db.Column(db.Integer)                # width of the browser window (CSS px) at the first answer


class Query(db.Model):
    __tablename__ = 'query'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    query = db.Column(db.String)
    description = db.Column(db.String)
    limit = db.Column(db.Integer)
    created_at = db.Column(db.DateTime)
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', back_populates='queries', lazy='select')
    source_type = db.Column(db.String(50), default='manual')
    scrapers = db.relationship('Scraper', back_populates='query_', lazy='select')
    results = db.relationship('Result', back_populates='query_', lazy='select')
    assignment_count = db.Column(db.Integer, default=0)    


class Question(db.Model):
    __tablename__ = 'question'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String)
    description = db.Column(db.String)
    position = db.Column(db.Integer)
    interval = db.Column(db.Integer)
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', back_populates='questions', lazy='select')
    questiontype_id = db.Column('question_type', db.Integer, db.ForeignKey('questiontype.id'))
    questiontype = db.relationship('QuestionType', back_populates='questions', lazy='select')
    answers = db.relationship('Answer', back_populates='question', lazy='select')
    options = db.relationship('Option', back_populates='question', lazy='select')
    results = db.relationship('Result', secondary=question_result, back_populates='questions', lazy='select')


class QuestionType(db.Model):
    __tablename__ = 'questiontype'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    display = db.Column(db.String)
    questions = db.relationship('Question', back_populates='questiontype', lazy='select')

class RangeStudy(db.Model):
    __tablename__ = 'range_study'
    __table_args__ = {'extend_existing': True}
    id = db.Column(db.Integer, primary_key=True)
    study = db.Column(db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    range_start = db.Column(db.Integer)
    range_end = db.Column(db.Integer)


class Result(db.Model):
    __tablename__ = 'result'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String)
    description = db.Column(db.String)
    url = db.Column(db.String)
    final_url = db.Column(db.String)
    position = db.Column(db.Integer)
    created_at = db.Column(db.DateTime)
    main = db.Column(db.String)
    ip = db.Column(db.String)
    origin = db.Column(db.String)
    imported = db.Column(db.Boolean)
    normalized_url = db.Column(db.String, index=True, nullable=True)

    result_type_text = db.Column(db.String(50), nullable=True)
    engine_text = db.Column(db.String(100), nullable=True)
    # device of the search this comes from: desktop / mobile (extension column "device", engine "... (mobile)")
    device = db.Column(db.String(10), nullable=False, default='desktop', server_default='desktop')
    # wave of a repeated data collection (study_wave): every collection of the same search queries is a wave
    wave = db.Column(db.Integer, nullable=False, default=1, server_default='1')

    assignment_count = db.Column(db.Integer, default=0, nullable=True)

    indicators = db.relationship('ClassifierIndicator', back_populates='result', lazy='select', cascade="all, delete-orphan")
    classifier = db.relationship('ClassifierResult', back_populates='result', lazy='select')
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', back_populates='results', lazy='select')  
    country_id = db.Column('country', db.Integer, db.ForeignKey('country.id'), nullable=True)
    country = db.relationship('Country', backref=db.backref('results', lazy=True))
    scraper_id = db.Column('scraper', db.Integer, db.ForeignKey('scraper.id'), nullable=True)
    scraper = db.relationship('Scraper', back_populates='results', lazy='select')
    serp_id = db.Column('serp', db.Integer, db.ForeignKey('serp.id'))
    serp = db.relationship('Serp', back_populates='results', lazy='select')
    query_id = db.Column('query', db.Integer, db.ForeignKey('query.id'))
    query_ = db.relationship('Query', back_populates='results', lazy='select')
    answers = db.relationship('Answer', back_populates='result', lazy='select')
    questions = db.relationship('Question', secondary=question_result, back_populates='results', lazy='select')

    from sqlalchemy.ext.associationproxy import association_proxy
    source_associations = db.relationship("ResultSource", backref="result", cascade="all, delete-orphan")
    sources = association_proxy('source_associations', 'source')


class ResultSource(db.Model):
    """
    Association model mapping a parsed Result to its physical Source (HTML/screenshot),
    including processing metadata like progress and counters.
    """
    __tablename__ = 'result_source'
    __table_args__ = {'extend_existing': True}
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    result_id = db.Column('result', db.Integer, db.ForeignKey('result.id', ondelete='CASCADE'), primary_key=False)
    source_id = db.Column('source', db.Integer, db.ForeignKey('source.id'), nullable=True)
    created_at = db.Column(db.DateTime)
    error_code = db.Column(db.String)
    job_server = db.Column(db.String)
    
    progress = db.Column(db.Integer, default=0, nullable=False)
    counter = db.Column(db.Integer, default=0, nullable=False)

    source = db.relationship("Source", foreign_keys=[source_id])

class ResultType(db.Model):
    __tablename__ = 'resulttype'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    display = db.Column(db.String)
    filter = db.Column(db.Boolean)
    selection = db.Column(db.Boolean)
    
class StudyResulttype(db.Model):
    __tablename__ = 'study_resulttype'
    __table_args__ = {'extend_existing': True}    

    id = db.Column(db.Integer, primary_key=True)
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id'))
    resulttype_id = db.Column('resulttype', db.Integer, db.ForeignKey('resulttype.id'))


class Role(db.Model, RoleMixin):
    __tablename__ = 'role'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    description = db.Column(db.String)
    update_datetime = db.Column(db.DateTime)
    permissions = db.Column(db.String)
    users = db.relationship('User', secondary=user_role, back_populates='roles', lazy='select')


class Scraper(db.Model):
    __tablename__ = 'scraper'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    progress = db.Column(db.Integer)
    counter = db.Column(db.Integer)
    created_at = db.Column(db.DateTime)
    type = db.Column(db.Integer)
    query_id = db.Column('query', db.Integer, db.ForeignKey('query.id'))
    query_ = db.relationship('Query', back_populates='scrapers', lazy='select')
    searchengine_id = db.Column('searchengine', db.Integer, db.ForeignKey('searchengine.id'))
    searchengine = db.relationship('SearchEngine', back_populates='scrapers', lazy='select')
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', back_populates='scrapers', lazy='select')
    results = db.relationship('Result', back_populates='scraper', lazy='select')
    serps = db.relationship('Serp', back_populates='scraper', lazy='select')

    
class SearchEngine(db.Model):
    __tablename__ = 'searchengine'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    scrapers = db.relationship('Scraper', back_populates='searchengine', lazy='select')
    studies = db.relationship('Study', secondary=searchengine_study, back_populates='searchengines', lazy='select')


class Serp(db.Model):
    __tablename__ = 'serp'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    page = db.Column(db.Integer)
    file_path = db.Column(db.String(255), nullable=True)
    progress = db.Column(db.Integer)
    created_at = db.Column(db.DateTime)
    scraper_id = db.Column('scraper', db.Integer, db.ForeignKey('scraper.id'))
    scraper = db.relationship('Scraper', back_populates='serps', lazy='select')
    query_id = db.Column('query', db.Integer, db.ForeignKey('query.id', ondelete='CASCADE'), index=True)
    query_ = db.relationship('Query', backref=db.backref('serps', lazy=True))
    results = db.relationship('Result', back_populates='serp', lazy='select')
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', backref=db.backref('serps', lazy=True, cascade="all, delete-orphan"))
    assignment_count = db.Column(db.Integer, default=0, nullable=True)
    answers = db.relationship('Answer', back_populates='result_serp', lazy='select')
    result_type_text = db.Column(db.String(50), nullable=True)
    engine_text = db.Column(db.String(100), nullable=True)
    # device the extension emulated for this page: desktop / mobile (engine "Google (mobile)")
    device = db.Column(db.String(10), nullable=False, default='desktop', server_default='desktop')
    # wave of a repeated data collection (study_wave): every collection of the same search queries is a wave
    wave = db.Column(db.Integer, nullable=False, default=1, server_default='1')


class Source(db.Model):
    __tablename__ = 'source'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    url = db.Column(db.String)
    file_path = db.Column(db.String(255), nullable=True)
    progress = db.Column(db.Integer)
    content_type = db.Column(db.String)
    error_code = db.Column(db.String)
    country = db.Column(db.String)
    job_server = db.Column(db.String)
    content_dict = db.Column(db.String)
    # how the page was captured: method browser | http | extension,
    # status complete (HTML + screenshot) | partial (HTML only) | blocked (anti-bot page) | failed
    capture_method = db.Column(db.String(30))
    capture_status = db.Column(db.String(20))
    device = db.Column(db.String(10), nullable=False, default='desktop', server_default='desktop')  # emulated device
    status_code = db.Column(db.Integer)
    created_at = db.Column(db.DateTime)


class Study(db.Model):
    __tablename__ = 'study'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    description = db.Column(db.String)
    study_mode = db.Column(db.String(50), default='unselected', nullable=True)
    created_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime)
    result_count = db.Column(db.Integer)
    status = db.Column(db.Integer)
    show_urls = db.Column(db.Boolean)
    show_ai_sources = db.Column(db.Boolean)
    task = db.Column(db.String)
    
    live_link_mode = db.Column(db.Boolean, default=True, nullable=False)

    limit_per_participant = db.Column(db.Boolean, default=False, nullable=False)
    max_results_per_participant = db.Column(db.Integer, nullable=True)
    skippable = db.Column(db.Boolean, default=True, nullable=False)
    assess_failed = db.Column(db.Boolean, default=False, nullable=True)
    completion_text = db.Column(db.Text, nullable=True)
    assessable_result_types_text = db.Column(db.String, nullable=True)
    visible = db.Column(db.Boolean, default=True, nullable=False)
    group_by_query = db.Column(db.Boolean, default=True)

    # server_default lets migrations add this NOT NULL column to tables that already have rows
    global_duplicate_filtering = db.Column(db.Boolean, default=False, server_default=db.false(), nullable=False)

    # Background deletion of very large studies (see app/utils/study_deletion.py)
    deletion_started_at = db.Column(db.DateTime, nullable=True)
    deletion_heartbeat_at = db.Column(db.DateTime, nullable=True)
    deletion_total = db.Column(db.BigInteger, nullable=True)
    deletion_error = db.Column(db.Text, nullable=True)

    
    
    limit_by_query = db.Column(db.Boolean, default=True) 
    
    max_queries_per_participant = db.Column(db.Integer)
    
    llm_classifiers_json = db.Column(db.Text, nullable=True)

    assessment_result_types = db.relationship('ResultType', secondary='study_resulttype', lazy='subquery', backref=db.backref('studies', lazy=True))
    answers = db.relationship('Answer', back_populates='study', lazy='select', cascade="all, delete-orphan")
    queries = db.relationship('Query', back_populates='study', lazy='select', cascade="all, delete-orphan")
    questions = db.relationship('Question', back_populates='study', lazy='select', cascade="all, delete-orphan")
    results = db.relationship('Result', back_populates='study', lazy='select', cascade="all, delete-orphan")
    scrapers = db.relationship('Scraper', back_populates='study', lazy='select', cascade="all, delete-orphan")
    study_url_filters = db.relationship('StudyURLFilter', back_populates='study', lazy='select', cascade="all, delete-orphan")
    searchengines = db.relationship('SearchEngine', secondary=searchengine_study, back_populates='studies', lazy='select')
    users = db.relationship('User', secondary=study_user, back_populates='studies', lazy='select')
    participants = db.relationship('Participant', secondary=participant_study, back_populates='studies', lazy='select')
    classifier = db.relationship('Classifier', secondary=classifier_study, back_populates='studies', lazy='select')
    classifier_results = db.relationship('ClassifierResult', back_populates='study', cascade="all, delete-orphan")
    classifier_indicators = db.relationship('ClassifierIndicator', back_populates='study', cascade="all, delete-orphan")
    
    participant_description = db.Column(db.Text, nullable=True)

    show_description_after_join = db.Column(db.Boolean, default=False, nullable=False)
    panel_completion_url = db.Column(db.Text)          # participants are sent here at the end (e.g. Prolific)
    ratings_per_item = db.Column(db.Integer)           # stop assigning an item after this many ratings
    # e-mail to the researchers when collection / classification is done (app/utils/study_notifications.py)
    collection_notified_at = db.Column(db.DateTime)
    # language of the participant pages: en / de (app/utils/i18n.py)
    participant_language = db.Column(db.String(5), nullable=False, default='en', server_default='en')
    consent_text = db.Column(db.Text)                  # participants must agree to it before answering
    participant_texts = db.Column(db.Text)             # own wording of the participant pages (JSON), see i18n.py
    participant_title = db.Column(db.String(255))      # title participants see instead of the study name
    max_items_per_query = db.Column(db.Integer)        # whole queries: at most this many results per query and person
    collection_settings = db.Column(db.Text)           # JSON: how the uploaded results were collected (extension)
    classification_notified_at = db.Column(db.DateTime)
    pre_survey_json = db.Column(db.Text, nullable=True)
    post_survey_json = db.Column(db.Text, nullable=True)
    is_example = db.Column(db.Boolean, default=False)        # the example study of a new account (not counted in statistics)
    # retention of the saved result pages (app/utils/page_retention.py, migration 0029)
    pages_keep_until = db.Column(db.DateTime)                # extended by the researchers until this date
    pages_extended = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    pages_warned_at = db.Column(db.DateTime)                 # 30-day notice mailed
    pages_reminded_at = db.Column(db.DateTime)               # 7-day reminder mailed
    pages_deleted_at = db.Column(db.DateTime)                # saved pages removed after the retention period
    



class User(db.Model, UserMixin):
    __tablename__ = 'user'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String)
    password = db.Column(db.String)
    active = db.Column(db.Boolean)
    fs_uniquifier = db.Column(db.String)
    confirmed_at = db.Column(db.DateTime)
    last_login_at = db.Column(db.DateTime)
    current_login_at = db.Column(db.DateTime)
    last_login_ip = db.Column(db.String)
    current_login_ip = db.Column(db.String)
    login_count = db.Column(db.Integer)
    tf_totp_secret = db.Column(db.String)
    tf_primary_method = db.Column(db.String)
    tf_phone_number = db.Column(db.String)
    # Registration timestamp. Must be set by the model, because the DB column has no
    # default and Flask-Security does not fill it -> without it, analytics fell back
    # to confirmed_at / last_login_at (or no date at all for unconfirmed users).
    create_datetime = db.Column(db.DateTime, default=datetime.utcnow)
    update_datetime = db.Column(db.DateTime)
    username = db.Column(db.String)
    us_totp_secrets = db.Column(db.String)
    fs_webauthn_user_handle = db.Column(db.String)
    mf_recovery_codes = db.Column(db.String)
    us_phone_number = db.Column(db.String)
    newsletter_opt_in = db.Column(db.Boolean, default=False)
    super_admin = db.Column(db.Boolean, default=False)
    force_password_change = db.Column(db.Boolean, default=False, nullable=False)
    # getting-started help (assistant, page tour, tips); researchers who know RAT switch it off
    show_guidance = db.Column(db.Boolean, default=True, nullable=False)
    tour_done = db.Column(db.Boolean, default=False, nullable=False)          # page tour seen or skipped
    prefers_blank_setup = db.Column(db.Boolean, default=False, nullable=False)  # new studies without the assistant
    example_study_created = db.Column(db.Boolean, default=False, nullable=False)  # once; not again after deleting it

    roles = db.relationship('Role', secondary=user_role, back_populates='users', lazy='select')
    studies = db.relationship('Study', secondary=study_user, back_populates='users', lazy='select')
    qs_studies = db.relationship('Qs_Study', secondary=qs_study_user, back_populates='users', lazy='select')

    def verify_and_update_password(self, password):
        # also accepts passwords stored with an old SECURITY_PASSWORD_SALT (and renews them),
        # see app/utils/password_salt.py
        if super().verify_and_update_password(password):
            return True
        from app.utils.password_salt import verify_with_previous_salt
        return verify_with_previous_salt(self, password)

# ==============================================================================
# AI & CHATBOT RESULT MODELS
# ==============================================================================

class StudyWave(db.Model):
    """
    A wave of a repeated data collection: the same search queries collected again (every week, every day ...)
    and uploaded into the same study. Results, AI answers and SERPs carry their wave number (column wave); the
    import recognises results that are already there only within the same wave.
    """
    __tablename__ = 'study_wave'
    __table_args__ = (db.UniqueConstraint('study', 'number', name='uq_study_wave_number'), {'extend_existing': True})

    id = db.Column(db.Integer, primary_key=True)
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True, nullable=False)
    number = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime)                 # first upload into this wave
    collected_at = db.Column(db.DateTime, nullable=True)  # start of the collection, if the extension reports it


class ResultAi(db.Model):
    __tablename__ = 'result_ai'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    answer = db.Column(db.Text)
    answer_html = db.Column(db.Text)
    created_at = db.Column(db.DateTime)
    assignment_count = db.Column(db.Integer)
    scraper_id = db.Column('scraper', db.Integer, db.ForeignKey('scraper.id'))
    scraper = db.relationship('Scraper', backref=db.backref('result_ais', lazy=True))
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', backref=db.backref('result_ais', lazy=True, cascade="all, delete-orphan"))
    query_id = db.Column('query', db.Integer, db.ForeignKey('query.id'))
    query_ = db.relationship('Query', backref=db.backref('result_ais', lazy=True))
    sources = db.relationship('ResultAiSource', back_populates='result_ai', lazy='select')
    result_type_text = db.Column(db.String(50), nullable=True)
    engine_text = db.Column(db.String(100), nullable=True)
    # device of the search this comes from: desktop / mobile (extension column "device", engine "... (mobile)")
    device = db.Column(db.String(10), nullable=False, default='desktop', server_default='desktop')
    # wave of a repeated data collection (study_wave): every collection of the same search queries is a wave
    wave = db.Column(db.Integer, nullable=False, default=1, server_default='1')
    answers = db.relationship('Answer', back_populates='result_ai', lazy='select')


class ResultAiSource(db.Model):
    __tablename__ = 'result_ai_source'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    url = db.Column(db.Text)
    created_at = db.Column(db.DateTime)
    error_code = db.Column(db.String)
    job_server = db.Column(db.String)
    title = db.Column(db.Text)
    description = db.Column(db.Text)
    position = db.Column(db.Integer)
    main = db.Column(db.Text)
    final_url = db.Column(db.Text)
    ip = db.Column(db.String)
    normalized_url = db.Column(db.Text)
    progress = db.Column(db.Integer)
    counter = db.Column(db.Integer)
    result_ai_id = db.Column('result_ai', db.Integer, db.ForeignKey('result_ai.id'))
    result_ai = db.relationship('ResultAi', back_populates='sources')
    source_id = db.Column('source', db.Integer, db.ForeignKey('source.id'))
    source = db.relationship('Source', foreign_keys=[source_id], backref=db.backref('result_ai_sources', lazy=True))
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', backref=db.backref('result_ai_sources', lazy=True, cascade="all, delete-orphan"))
    scraper_id = db.Column('scraper', db.Integer, db.ForeignKey('scraper.id'))
    scraper = db.relationship('Scraper', backref=db.backref('result_ai_sources', lazy=True))
    query_id = db.Column('query', db.Integer, db.ForeignKey('query.id'))
    query_ = db.relationship('Query', backref=db.backref('result_ai_sources', lazy='select'))
    country_id = db.Column('country', db.Integer, db.ForeignKey('country.id'))
    country = db.relationship('Country', backref=db.backref('result_ai_sources', lazy=True))
    result_type_text = db.Column(db.String(50), nullable=True)
    engine_text = db.Column(db.String(100), nullable=True)
    source_type = db.Column(db.String(50), nullable=True, default='carousel')
    # device of the search this comes from: desktop / mobile (extension column "device", engine "... (mobile)")
    device = db.Column(db.String(10), nullable=False, default='desktop', server_default='desktop')
    # wave of a repeated data collection (study_wave): every collection of the same search queries is a wave
    wave = db.Column(db.Integer, nullable=False, default=1, server_default='1')
    answers = db.relationship('Answer', back_populates='result_ai_source', lazy='select')


class ResultChatbot(db.Model):
    __tablename__ = 'result_chatbot'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    answer = db.Column(db.Text)
    answer_html = db.Column(db.Text)
    created_at = db.Column(db.DateTime)
    assignment_count = db.Column(db.Integer)
    scraper_id = db.Column('scraper', db.Integer, db.ForeignKey('scraper.id'))
    scraper = db.relationship('Scraper', backref=db.backref('result_chatbots', lazy=True))
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    study = db.relationship('Study', backref=db.backref('result_chatbots', lazy=True, cascade="all, delete-orphan"))
    query_id = db.Column('query', db.Integer, db.ForeignKey('query.id'))
    query_ = db.relationship('Query', backref=db.backref('result_chatbots', lazy=True))
    answers = db.relationship('Answer', back_populates='result_chatbot', lazy='select')
    result_type_text = db.Column(db.String(50), nullable=True)
    engine_text = db.Column(db.String(100), nullable=True)
    # wave of a repeated data collection (study_wave): every collection of the same search queries is a wave
    wave = db.Column(db.Integer, nullable=False, default=1, server_default='1')
    
class ResultAiSegment(db.Model):
    __tablename__ = 'result_ai_segment'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.Text)          # Der Text des Segments
    position = db.Column(db.Integer)   # Die Reihenfolge im Gesamttext

    # link to the main AI result (one-to-many)
    result_ai_id = db.Column('result_ai', db.Integer, db.ForeignKey('result_ai.id', ondelete='CASCADE'))
    
    # many-to-many link to the existing AI sources
    sources = db.relationship('ResultAiSource', secondary=ai_segment_source, lazy='subquery',
        backref=db.backref('segments', lazy=True))

class ResultImage(db.Model):
    __tablename__ = 'result_image'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.Text)
    source_url = db.Column(db.Text)
    image_url = db.Column(db.Text)
    source_name = db.Column(db.Text)
    position = db.Column(db.Integer)
    created_at = db.Column(db.DateTime)
    
    file_path = db.Column(db.String(255))
    progress = db.Column(db.Integer, default=0)
    counter = db.Column(db.Integer, default=0)
    job_server = db.Column(db.String)
    
    result_type_text = db.Column(db.String(50), default='image')
    engine_text = db.Column(db.String(100))
    # wave of a repeated data collection (study_wave): every collection of the same search queries is a wave
    wave = db.Column(db.Integer, nullable=False, default=1, server_default='1')
    
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True)
    query_id = db.Column('query', db.Integer, db.ForeignKey('query.id'))
    source_id = db.Column('source', db.Integer, db.ForeignKey('source.id'))
    country_id = db.Column('country', db.Integer, db.ForeignKey('country.id'))
    
    study = db.relationship('Study', backref=db.backref('result_images', lazy=True, cascade="all, delete-orphan"))
    query_ = db.relationship('Query', backref=db.backref('result_images', lazy=True))
    source = db.relationship('Source', backref=db.backref('result_images', lazy=True))
    answers = db.relationship('Answer', back_populates='result_image', lazy='select')
    
from datetime import datetime

class AnalyticsEvent(db.Model):
    """
    Model for tracking system-wide metrics and user behaviors over time.
    Used for Super Admin statistics and Google Sheets export.
    """
    __tablename__ = 'analytics_event'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    event_type = db.Column(db.String(50), index=True, nullable=False) 
    # Examples: 'extension_download', 'study_export', 'data_upload', 'login', 'study_milestone'
    
    user_id = db.Column('user', db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'), nullable=True)
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='SET NULL'), nullable=True)
    
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    # Optional: store JSON context (e.g., which milestone, which classifiers were active during export)
    event_metadata = db.Column(db.Text, nullable=True) 

    user = db.relationship('User', backref=db.backref('analytics_events', lazy='dynamic'))
    study = db.relationship('Study', backref=db.backref('analytics_events', lazy='dynamic'))

class ExportJob(db.Model):
    """
    A report export that runs in the background (export_worker.py) and is offered for
    download when it is done. Files are deleted when the job expires (EXPORT_RETENTION_DAYS).
    status: queued -> running -> done | failed
    """
    __tablename__ = 'export_job'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    study_id = db.Column('study', db.Integer, db.ForeignKey('study.id', ondelete='CASCADE'), index=True, nullable=False)
    user_id = db.Column('user', db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'), nullable=True)
    sheets = db.Column(db.Text)                       # JSON list of sheet keys
    include_archive = db.Column(db.Boolean, default=False, nullable=False)   # screenshots + source code
    status = db.Column(db.String(20), nullable=False, default='queued', index=True)
    progress = db.Column(db.String(200))              # e.g. "Classifier Indicators (12/19)"
    file_name = db.Column(db.String(255))             # inside EXPORT_FOLDER
    file_size = db.Column(db.BigInteger)
    error = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    started_at = db.Column(db.DateTime)
    heartbeat_at = db.Column(db.DateTime)             # updated while running; old = worker died
    finished_at = db.Column(db.DateTime)
    expires_at = db.Column(db.DateTime)
    notified = db.Column(db.Boolean, default=False, nullable=False)   # in-app notice shown

    study = db.relationship('Study', backref=db.backref('export_jobs', lazy='dynamic', passive_deletes=True))
    user = db.relationship('User')


class ServiceStatus(db.Model):
    """
    State of a backend service per server, written by the backend (migration 0030), e.g. whether the query
    sampler is set up. updated_at is UTC; app/utils/services.py reads it.
    """
    __tablename__ = 'service_status'
    __table_args__ = {'extend_existing': True}

    service = db.Column(db.String(50), primary_key=True)
    server = db.Column(db.String(120), primary_key=True)
    ok = db.Column(db.Boolean, nullable=False, default=False)
    detail = db.Column(db.Text)
    updated_at = db.Column(db.DateTime, nullable=False)


class LogEntry(db.Model):
    """
    One line of the central log of all RAT processes on all servers (rat-backend/rat_logging.py,
    DatabaseLogHandler; migration 0010). logged_at is UTC. Shown on /admin/logs.
    """
    __tablename__ = 'log_entry'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.BigInteger().with_variant(db.Integer, 'sqlite'), primary_key=True)
    logged_at = db.Column(db.DateTime, nullable=False, index=True)
    level = db.Column(db.String(10), nullable=False)
    component = db.Column(db.String(60), nullable=False)
    server = db.Column(db.String(120), nullable=False, default='')
    pid = db.Column(db.Integer)
    source = db.Column(db.String(30), nullable=False)          # rat-backend / rat-frontend
    message = db.Column(db.Text, nullable=False)
    details = db.Column(db.Text)                               # further lines, e.g. a traceback


class ParticipantLoginFailure(db.Model):
    """
    A wrong participant code (name + 4-digit code login or resume link). Used to lock a user name
    after too many wrong codes and to slow down guessing from one IP address.
    Rows older than a day are removed on the next failure.
    """
    __tablename__ = 'participant_login_failure'
    __table_args__ = {'extend_existing': True}

    id = db.Column(db.Integer, primary_key=True)
    participant_id = db.Column('participant', db.Integer, db.ForeignKey('participant.id', ondelete='CASCADE'),
                               nullable=True, index=True)
    ip = db.Column(db.String(64), index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
